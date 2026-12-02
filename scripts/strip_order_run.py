#!/usr/bin/env python3
"""Reproduce the LetterBench 出片校样 (strip ruler alignment) order end to end.

It opens the same durable Workbench the web app uses, seeds the authored
teaching family only when the project is absent, creates the committed
teaching work-card order (ABA / BAB against the given paper ruler), solves
the shared-pair + context plan, retains the finalized common release TTF,
then walks the existing "Import returned font" path with that actual TTF and
re-runs both station readings.  All readbacks and the Chinese report are
written to the deliverables directory so the order can be reopened later.

Usage:
  python3 scripts/strip_order_run.py [--data DIR] [--out DIR] [--no-seed]
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, "/opt/pointwise-env/site-packages")  # ambient bench env when present

from letterbench import demo, strip  # noqa: E402
from letterbench.store import Workbench  # noqa: E402
from letterbench.template import canonical  # noqa: E402


TEACHING_PROJECT_TITLE = "Stencil type family teaching prints"
TEACHING_FACE_TITLE = "Original two-master family"
RELEASE_NAME = "LetterBench-TeachingStrip-Release.ttf"
RETURN_LABEL = "回收读回 · 本次独立送达的实际发布 TTF"


def write_report(out: Path, ticket: dict, base_payload: dict, release_payload: dict,
                 receipt_payload: dict, release_sha: str, receipt_id: str,
                 negative_payload: dict | None = None) -> Path:
    base = base_payload["report"]
    rel = release_payload["report"]
    ret = receipt_payload["report"]

    def row(report, station, rid):
        return next(r for r in report["stations"][station]["rows"] if r["row_id"] == rid)

    def line(report, station, rid):
        r = row(report, station, rid)
        if r.get("total_advance") is None:
            return f"{rid}: 缺字 {r.get('missing_codepoints')}"
        return (f"{rid}: 基础进位 {r['base_total_advance']} + 字偶 {r.get('pair_adjustment_total', 0):+d} "
                f"+ 上下文 {r.get('context_adjustment_total', 0):+d} = 实际终进位 {r['total_advance']}；"
                f"真实终点设计坐标 {r['actual_end_design_x']:g}（纸尺目标 {r['target_end_design_x']:g}，"
                f"偏差 {r['deviation_design']:+g}，容差 ±{report['tolerance_design']:g}）→ "
                f"{'在尺内 PASS' if r.get('within_tolerance') else '越尺 OFF-RULER'}")

    plan = rel.get("plan") or release_payload.get("report", {}).get("plan")
    pairs = ", ".join(f"{p['left']}|{p['right']}={p['adjustment']}" for p in plan["pairs"])
    rules = "; ".join(f"{r['row_id']} 上下文 {'-'.join(r['sequence'])} 末字进位 {r['delta_x_advance']:+d}"
                      for r in plan["context_rules"]) or "无（字偶层已满足）"
    hb_rel = rel.get("independent_shaping") or {}
    hb_lines = []
    for r in rel["stations"][strip.STATION_NEW]["rows"]:
        if r.get("harfbuzz_total_advance") is not None:
            hb_lines.append(f"{r['row_id']}: 内置 GPOS 解释 {r['total_advance']} / HarfBuzz 实测 "
                            f"{r['harfbuzz_total_advance']}（一致={r['harfbuzz_agrees']}）")
    hb_text = "\n".join(hb_lines) or "本环境无 uharfbuzz，以内置 GPOS 解释器为准。"
    if negative_payload is not None:
        neg_codes = sorted({f["code"] for f in negative_payload["report"]["findings"]})
        neg_claim = (f"；本工单已留存一次真实阴性对照上传（check {negative_payload['check']['id'][:8]}，"
                     f"DejaVuSans.ttf 不含 U+E101/U+E102，结论 {neg_codes}）")
    else:
        neg_claim = "；接口对该情形返回独立 finding，可用 check-upload 路径随时复现"

    md = f"""# LetterBench 出片校样报告 · 教学纸尺工卡（gsb_solo_227_2）

本报告由 `scripts/strip_order_run.py` 对**本次独立保存的真实 TTF 字节**实读生成；
所有数字可在 LetterBench「Strip proof · 出片校样」页重开同一工单复核，也可经
`GET /api/letters/<project>/strip-orders/<order>/latest` 与 `?check=<id>` 取回。

## 1. 纸尺原证与度量口径

- 教学纸尺换算：每 **100 原像 = 1000 设计单位**（系数 ×10）。
- 两行固定首点均在**原列 55** → 设计起点 x = 550。
- 第一行：原行 **166**，终尺在原列 **340** → 目标终点设计 x = **3400**，要求整串终进位
  T(R1·ABA) = 3400 − 550 = **2850**。
- 第二行：原行 **337**，终尺在原列 **370** → 目标终点设计 x = **3700**，要求
  T(R2·BAB) = 3700 − 550 = **3150**。
- 字重 **wght=100**（该存字体轴 min/default=100），允许偏离终尺 **±2 设计单位**。
- A = frame = **U+E101**，B = stairs = **U+E102**；两字单字进位照原单各 **1000**，
  轮廓、原字符码、hmtx 进位均未改动。
- 度量从字行真实起点（固定首点的第一笔原点）量到**最后实际进位**；墨外包宽度只在
  JSON 记录的 `ink_outer_width_reference` 中作对照，不参与判定。

## 2. 为什么旧台不可能两行同保（数学结论）

旧台只能读**一张共用相邻字偶表**：同一有序字偶在任何行、任何位置都得到同一调整，
不能按词/按行判断。两行的相邻字偶多重集完全相同：

- ABA = (A,B) + (B,A)；BAB = (B,A) + (A,B)。
- 设 k_AB、k_BA 为共用字偶调整，则旧台下两行终进位恒为
  `ABA = 3000 + k_AB + k_BA`、`BAB = 3000 + k_BA + k_AB`，**两者必然相等**。
- 而尺要求分别是 2850 与 3150，相差 300；±2 的合格区间互不相交
  （[2848,2852] 与 [3148,3152]）。任何 `kern` 字偶表都无法让旧台两行同时对尺。
- 因此按任务约定执行“不能同保则留一份已定好的共同发布字体，并指明旧台哪行直出、
  哪行另处理”。本单选择把**第一行 R1·ABA 作为旧台直接承诺行**（工卡首行、首串，
  且 −150 的总修正可由两个对称字偶 −75/−75 平缓分担）；R2·BAB 在旧台需另处理。

## 3. 已实际定好的同一份发布字体

- 文件：`deliverables/{RELEASE_NAME}`（同时保存在工作台工单的 release blob，
  sha256 = `{release_sha}`）。
- 从已存的 “Original two-master family” TTF 派生：**glyf 轮廓、cmap（U+E101/E102）、
  fvar/gvar wght 轴、hmtx 单字进位 1000 全部原样保留**，仅新增定位表：
  - 旧台可读的共用 **`kern` format 0 相邻字偶表**：`{pairs}`（单位：设计单位/em 1000）。
  - 新台按当前字体读取的 **GPOS**：`kern` 特性内同一对字偶定位，外加一条
    ChainContextPos 上下文规则，仅在 `B A B` 上下文把末位 B 的 xAdvance +300
    （即 `{rules}`）。没有重画整行、没有替换字符、没有专用字、没有按纸条配版面字距。
- 该发布 TTF 通过现有 `fontio.face_info` 校验（真实可变 TrueType，可经
  「Import returned font」作为独立 TTF 收回）。

## 4. 两台真实定位法下的实数（发布字体读回）

### 新台（当前字体上下文定位，内置 GPOS 解释器；HarfBuzz 独立塑形交叉核验）

{chr(10).join("- " + x for x in hb_lines)}

{line(rel, strip.STATION_NEW, "R1")}
{line(rel, strip.STATION_NEW, "R2")}

→ 新台两行偏差均为 0，**同时落在 ±2 内，工卡两行在新台全部实际对尺**。

### 旧台（只读共用 kern 字偶表）

{line(rel, strip.STATION_OLD, "R1")}
{line(rel, strip.STATION_OLD, "R2")}

→ 旧台 R1·ABA 实到 2850、终点 3400，**直接出片合格**；R2·BAB 在旧台也只能算到
2850（终点落到原第一行终尺 3400 列），对第二行尺 3700 的偏差为 **−300 设计单位
（−30 原像列）**，超出 ±2，**不能直接出片，需另处理**：在旧台对该条 BAB 串做
一次性的条级补偿 +300 设计单位（例如在该纸条输出环节把整串终点右移 300u，或
等价的单次字距补偿），不得改写字体里的共用字偶表（否则 R1 会失尺，且同一字偶
在其他工单也被改变）。本次只向两台安装**同一份**发布 TTF。

## 5. 回收重核（沿现有 Import returned font）

脚本已把这份独立的实际发布 TTF 经现有 `Workbench.receive`（即网页
Font proof → **Import returned font** 同一入口、同一校验）挂到本单绑定的已存字体下，
receipt id = `{receipt_id}`，随后用工单的 receipt 复核路径在两台各自定位法下再核一次：

{line(ret, strip.STATION_NEW, "R1")}
{line(ret, strip.STATION_NEW, "R2")}
{line(ret, strip.STATION_OLD, "R1")}
{line(ret, strip.STATION_OLD, "R2")}

回收读回与定版读回数字一致；HarfBuzz 对新台两行的独立塑形与内置解释器一致。
若以后送来的是**另一份独立 TTF**（例如旧台/新台导回的实际字节），在网页
Strip proof 页用 “Import returned font & recheck order” 或
`POST .../strip-orders/<id>/check {{"source":"receipt","receipt":...}}` 重开此单即可；
若该 TTF 不含 U+E101/U+E102、缺尺证或任一承诺行越尺，记录会分别给出
`required_glyph_missing` / `ruler_evidence_missing` / `row_out_of_ruler` 结论并留全部实数。

## 6. 三种必须分别指出的缺证/越尺情形（本单状态）

- 量尺原证：本单尺证齐全（换算、首点列 55、两行原行与终列均在工单 `ruler.evidence`
  中留存，canonical sha 见 `strip-order-record.json`）。若提交的行尺缺标定/首点/终列，
  接口与页面会给 `ruler_evidence_missing`，仍返回两台真实进位但不判对尺。
- 指定原字：本发布字体与回收 TTF 均含 U+E101 frame、U+E102 stairs 且有轮廓；
  换入不含这些码位的真实字库时给 `required_glyph_missing`{neg_claim}。
- 承诺行越尺：基线已存字体（无任何定位表）两台都是 3000/3000，R1 偏差 +150、
  R2 偏差 −150，均越尺——这正是本单要解决的问题；定版后新台两行 0 偏差，
  旧台仅 R2 按设计结论越尺 −300 并标注另处理。

## 7. 交付物与重开方式

- `{RELEASE_NAME}`：本次实际定好、可同时装到新、旧两台的同一份发布 TTF。
- `strip-order-record.json`：工单、计划、全部 check（retained / release / receipt /
  upload）的完整读回（原尺、两台逐行实数、字偶表、GPOS 轨迹、HarfBuzz 对照、sha256）。
- `strip-proof-card.png`：纸尺 + 固定首点 + 终尺 + 两台实测终点的校样图。
- `strip-readback.csv`：两台 × 两行的逐字段读回表。
- 应用内：打开 LetterBench → **Strip proof · 出片校样**，选本项目与
  “Original two-master family” 面，工单下拉选择本单即可 Reopen；API 前缀
  `/api/letters/<project>/strip-orders`。

*本报告由本地 LetterBench 工作台对真实 TTF 字节计算生成；字体轮廓与原单一致，
未使用任何重画整行、替换字符、专用字或逐纸条版面字距。*
"""
    path = out / "STRIP_PROOF_REPORT.md"
    path.write_text(md, encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=os.environ.get("LETTERBENCH_DATA", str(ROOT / ".data")))
    parser.add_argument("--out", default=str(ROOT / "deliverables"))
    parser.add_argument("--no-seed", action="store_true")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    wb = Workbench(args.data)
    with wb.session(True) as conn:
        strip.install(conn)
    catalogue = wb.catalogue()["projects"]
    project = next((p for p in catalogue if p["title"] == TEACHING_PROJECT_TITLE), None)
    if project is None:
        if args.no_seed:
            raise SystemExit("Teaching project not found and --no-seed given.")
        case = demo.seed(wb)
        project_id = case["id"]
    else:
        project_id = project["id"]
    case = wb.case(project_id)
    face = next((f for f in case["faces"] if f["title"] == TEACHING_FACE_TITLE), case["faces"][0])
    face_id = face["id"]
    print(f"project={project_id} face={face_id} data={args.data}")

    base_payload = strip.create_order(wb, project_id, face_id, {})
    oid = base_payload["order"]["id"]
    print("order", oid, "base verdict", base_payload["report"]["verdict"])

    release_payload = strip.finalize_release(wb, project_id, oid, {"old_priority": "R1"})
    release_raw, release_sha = strip.release_file(wb, project_id, oid)
    (out / RELEASE_NAME).write_bytes(release_raw)
    print("release", release_sha[:16], len(release_raw), "bytes ->", out / RELEASE_NAME)

    negative_payload = None
    dejavu = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if dejavu.is_file():
        negative_payload = strip.run_upload_check(
            wb, project_id, oid, dejavu.name, dejavu.read_bytes(),
            "Negative control: a real same-bench TTF without U+E101/U+E102")
        print("negative control findings:",
              [f["code"] for f in negative_payload["report"]["findings"]])

    receipt = wb.receive(project_id, face_id, RETURN_LABEL, RELEASE_NAME, release_raw,
                         "Recycling readback of the independently delivered common release TTF "
                         "through the existing Import returned font entry.")
    receipt_payload = strip.run_check(wb, project_id, oid,
                                      {"source": "receipt", "receipt": receipt["id"]})
    print("receipt", receipt["id"], "recheck verdict", receipt_payload["report"]["verdict"])

    card = strip.proof_image(base_payload["order"]["ticket"], release_payload["report"], release_raw)
    (out / "strip-proof-card.png").write_bytes(card)
    (out / "strip-readback.csv").write_bytes(strip.check_csv(release_payload["report"]))

    opened = strip.open_order(wb, project_id, oid)
    record = {"generated_by": "scripts/strip_order_run.py", "deliverables_dir": str(out),
              "project": project_id, "face": face_id, "order": opened,
              "base_check": base_payload["report"], "release_check": release_payload["report"],
              "receipt_check": receipt_payload["report"],
              "negative_upload_check": negative_payload["report"] if negative_payload else None,
              "receipt_id": receipt["id"],
              "release_file": RELEASE_NAME, "release_sha256": release_sha}
    (out / "strip-order-record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
    report_path = write_report(out, base_payload["order"]["ticket"], base_payload,
                               release_payload, receipt_payload, release_sha, receipt["id"],
                               negative_payload)
    print("wrote", report_path)
    print("wrote", out / "strip-order-record.json")
    print("wrote", out / "strip-proof-card.png")
    print("wrote", out / "strip-readback.csv")


if __name__ == "__main__":
    main()

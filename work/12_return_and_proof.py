"""Register the deliverable as an independent returned font and run the
workbench's own Font proof commitments at the card weight (wght=100):
  - face-info accepted by the strict reader
  - proof raster at 100
  - compare against the retained baseline
  - retain a proof trial (the record the user reopens)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
import urllib.request

BASE = "http://127.0.0.1:8080"
STATE = json.loads(Path("/workspace/work/state.json").read_text())
pid, face = STATE["project"], STATE["face"]
FONT = Path("/workspace/work/press227-duo-colr-final.ttf")


def post_json(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.loads(r.read())


def multipart(path, fields, files):
    boundary = "----letterbench-boundary-0123456789"
    chunks = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, content, ctype) in files.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode())
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        BASE + path, data=b"".join(chunks),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


if "receipt" not in STATE:
    rec = multipart(
        f"/api/letters/{pid}/faces/{face}/returned",
        {"title": "回样：COLR 合印成品（含槽0/槽1单开调色板）",
         "note": "press-card 227 deliverable; COLRv0 CPAL x3; weight 100"},
        {"font": (FONT.name, FONT.read_bytes(), "font/ttf")})
    STATE["receipt"] = rec["id"]
    Path("/workspace/work/state.json").write_text(
        json.dumps(STATE, ensure_ascii=False, indent=2))
receipt = STATE["receipt"]
print("receipt:", receipt)

# strict reader info through the workbench
info = get(f"/api/letters/{pid}/faces/{face}/returned")
print("received list:", [(r["id"][:8], r["title"], r["info"]["sha256"][:12])
                         for r in info["received"]])

# proof of the returned font at weight 100 for both codepoints
for cp in (0xE101, 0xE102):
    proof = post_json(
        f"/api/letters/{pid}/faces/{face}/proof",
        {"codepoint": cp, "weight": 100, "pixels": 150, "receipt": receipt})
    print(f"proof U+{cp:04X}: ink_pixels={proof['ink_pixels']} "
          f"components={proof['components']} bbox={proof['render_bbox']} "
          f"advance={proof['design']['advance']}")

# workbench's own raster comparison vs the retained baseline at 100
cmp = post_json(
    f"/api/letters/{pid}/faces/{face}/compare",
    {"codepoint": 0xE101, "weight": 100, "pixels": 150, "receipt": receipt})
print("compare checks:", json.dumps(cmp["checks"]))
cmp2 = post_json(
    f"/api/letters/{pid}/faces/{face}/compare",
    {"codepoint": 0xE102, "weight": 100, "pixels": 150, "receipt": receipt})
print("compare stairs checks:", json.dumps(cmp2["checks"]))

# retain proof trials (the immutable records the user reopens)
for cp in (0xE101, 0xE102):
    trial = post_json(
        f"/api/letters/{pid}/faces/{face}/proofs",
        {"title": f"承诺验证 U+{cp:04X} wght100 2026-12-02",
         "codepoint": cp, "weight": 100, "pixels": 150, "receipt": receipt})
    STATE[f"trial_{cp:04X}"] = trial["id"]
    print("retained trial", hex(cp), trial["id"],
          "checks:", trial["doc"].get("checks"))
Path("/workspace/work/state.json").write_text(
    json.dumps(STATE, ensure_ascii=False, indent=2))

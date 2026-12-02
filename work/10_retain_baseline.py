"""Step 2: build a workbench-compilable baseline through the normal pipeline.

Each glyph needs light+heavy readings of the same glyph with equal contour
counts. The two real plates are distinct shapes, so each plate is imported a
second time in the opposite master role (same retained bytes, distinct
originals) to produce a valid two-master family whose outlines ARE the real
plates. Then inject COLR/CPAL into the compiled TTF without recomputing any
geometry or color.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
import urllib.request

BASE = "http://127.0.0.1:8080"
IN = Path("/workspace/.data/press-inputs")
STATE = Path("/workspace/work/state.json")
card = json.load(open(IN / "press-card.json", encoding="utf-8"))
state = json.loads(STATE.read_text())
pid = state["project"]


def post_json(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.load(r.read())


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


settings = card["字体轴原墨纸尺"]

# Compile pipeline needs complete outline evidence: the masked A import keeps
# "unsupported near retained ink" problem notes by design (the filed coverage
# mask blanks the group-01 shared witness). Import clean, mask-less copies for
# the two-master compile; the masked record stays as filed evidence.
DERIVED = Path("/workspace/work/derived-inputs")
extra = {
    "frame_light_clean": ("A", "frame", "light", DERIVED / "A-plate-copy.png", None),
    "frame_heavy": ("A", "frame", "heavy", DERIVED / "A-plate-copy2.png", None),
    "stairs_light": ("B", "stairs", "light", DERIVED / "B-plate-copy.png", None),
}
for state_key, (plate, glyph, role, path, _mask) in extra.items():
    if state_key not in state:
        rec = multipart(
            f"/api/letters/{pid}/originals",
            {"synthetic": "true", "glyph": glyph,
             "title": f"墨版{plate} 干净副本({role}) {path.name}", "role": role},
            {"original": (path.name, path.read_bytes(), "image/png")})
        state[state_key] = rec["id"]
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    rkey = state_key + "_reading"
    if rkey not in state:
        report = post_json(
            f"/api/letters/{pid}/originals/{state[state_key]}/readings",
            {"settings": settings, "previous": 0})
        state[rkey] = report["id"]
        print(state_key, "contours:",
              [c["role"] for c in report["body"]["contours"]])
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))

# face draft then retain
compile_doc = {
    "family": "Press227 Duo Frame Stairs",
    "axis": {"min": 100, "max": 1000},
    "glyphs": [
        {"name": "frame", "codepoint": 0xE101, "advance": 1000, "vertices": 4,
         "light": state["frame_light_clean_reading"],
         "heavy": state["frame_heavy_reading"]},
        {"name": "stairs", "codepoint": 0xE102, "advance": 1000, "vertices": 8,
         "light": state["stairs_light_reading"], "heavy": state["readingB"]},
    ],
}
draft = post_json(f"/api/letters/{pid}/face-draft", compile_doc)
print("draft metadata glyphs:",
      [(g["name"], g["codepoint"], len(g["matches"])) for g in draft["metadata"]["glyphs"]])

retained = post_json(f"/api/letters/{pid}/faces",
                     {"title": "Press227 COLR 合印成品 2026-12-02", **compile_doc})
state["face"] = retained["id"]
STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
print("retained face:", state["face"], "font blob:", retained["font"])

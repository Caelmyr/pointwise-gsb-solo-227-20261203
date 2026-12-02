"""End-to-end workbench workflow via the local HTTP API.

1. Create a synthetic project.
2. Import A-plate and B-plate originals (with the group-01 light coverage mask
   attached to A as an independent acquisition mask, as filed).
3. Read contours on both, using the exact press-card ruler settings.
4. Store the project id for later steps.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
import urllib.request

BASE = "http://127.0.0.1:8080"
IN = Path("/workspace/.data/press-inputs")
card = json.load(open(IN / "press-card.json", encoding="utf-8"))
STATE = Path("/workspace/work/state.json")


def post_json(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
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
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for name, (filename, content, ctype) in files.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode()
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    req = urllib.request.Request(
        BASE + path, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


state = json.loads(STATE.read_text()) if STATE.exists() else {}

if "project" not in state:
    project = post_json("/api/projects",
                        {"title": "双色合印 Frame+Stairs COLR 工卡227", "synthetic": True})
    state["project"] = project["id"]
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
pid = state["project"]
print("project:", pid)

# 2. Import originals
def import_plate(plate_key, glyph, role, mask=None):
    info = card["原墨版"][plate_key]
    files = {"original": (info["file"], (IN / info["file"]).read_bytes(), "image/png")}
    if mask is not None:
        files["support"] = (mask, (IN / mask).read_bytes(), "image/png")
    return multipart(f"/api/letters/{pid}/originals",
                     {"synthetic": "true", "glyph": glyph,
                      "title": f"墨版{plate_key} {info['file']}", "role": role},
                     files)


if "sourceA" not in state:
    state["sourceA"] = import_plate("A", "frame", "light",
                                    card["可选独立缺证罩"][0])["id"]
if "sourceB" not in state:
    state["sourceB"] = import_plate("B", "stairs", "heavy")["id"]
STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
print("sources:", state["sourceA"], state["sourceB"])

# 3. Read contours with exact card settings
settings = card["字体轴原墨纸尺"]
for key, label in [("sourceA", "A"), ("sourceB", "B")]:
    reading_key = f"reading{label}"
    if reading_key not in state:
        report = post_json(
            f"/api/letters/{pid}/originals/{state[key]}/readings",
            {"settings": settings, "previous": 0},
        )
        print(f"plate {label} reading: contours={len(report['body']['contours'])} "
              f"problems={report['body']['problems']} "
              f"ink_pixels={report['body']['ink_pixels']}")
        state[reading_key] = report["id"]
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))

case = get(f"/api/letters/{pid}")
print(json.dumps({"project": case["id"], "title": case["title"],
                  "originals": [{"id": o["id"], "glyph": o["glyph"], "role": o["kind"],
                                 "readings": o["readings"]} for o in case["originals"]]},
                 ensure_ascii=False, indent=2))

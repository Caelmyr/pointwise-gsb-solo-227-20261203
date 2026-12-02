"""Render the layered display proof for each palette on both paper grounds,
plus solo-slot displays, using the same integer compositing rule as the card.

Renders the actual font layer glyph outlines at the native 740x540 grid.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
import numpy as np
from PIL import Image
from fontTools.ttLib import TTFont

BASE = Path("/workspace/.data/press-inputs")
WORK = Path("/workspace/work")
card = json.load(open(BASE / "press-card.json", encoding="utf-8"))
r = card["字体轴原墨纸尺"]
SCALE = 1000 / r["pixels_per_em"]
W, H = card["原图宽高_像素"]

font = TTFont(WORK / "press227-duo-colr-final.ttf")
glyf = font["glyf"]
layers = [(l.name, l.colorID) for l in font["COLR"].ColorLayers["frame"]]
pals = [[(c.red, c.green, c.blue, c.alpha) for c in p]
        for p in font["CPAL"].palettes]


def point_in(name, x, y):
    g = glyf[name]
    if g.numberOfContours <= 0:
        return False
    coords, ends, _ = g.getCoordinates(glyf)
    start, inside = 0, False
    for end in ends:
        n = end - start + 1
        j = n - 1
        for i in range(n):
            xi, yi = coords[start + i]
            xj, yj = coords[start + j]
            if (yi > y) != (yj > y) and \
               x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
                inside = not inside
            j = i
        start = end + 1
    return inside


# coverage masks at full native resolution
covers = {}
yy, xx = np.mgrid[0:H, 0:W]
fx = r["font_anchor"][0] + (xx - r["native_anchor"][0]) * SCALE
fy = r["font_anchor"][1] + (r["native_anchor"][1] - yy) * SCALE
for gname, _ in layers:
    vec = np.vectorize(lambda x, y: point_in(gname, x, y), otypes=[bool])
    covers[gname] = vec(fx, fy)


def render(pal_idx, bg):
    img = np.zeros((H, W, 3), dtype=np.uint8)
    img[:, :] = bg
    for gname, cid in layers:
        rr, gg, bb, aa = pals[pal_idx][cid]
        if aa == 0:
            continue
        m = covers[gname]
        t = aa / 255
        for ch, src in enumerate((rr, gg, bb)):
            img[m, ch] = np.rint(t * src + (1 - t) * img[m, ch]).astype(np.uint8)
    return img


papers = [("dark", (0, 0, 0)), ("light", (240, 240, 240))]
pal_names = ["0-combined", "1-slot0-A-only", "2-slot1-B-only"]
tiles = []
for pname, bg in papers:
    row = []
    for pi in range(3):
        row.append(render(pi, bg))
    tiles.append(np.hstack(row))
sheet = np.vstack(tiles)
Image.fromarray(sheet).save(WORK / "proof-layered-palettes.png")
print("wrote proof-layered-palettes.png", sheet.shape)

# check-point value table written into a JSON record
record = {}
for pname, bg in papers:
    for pi, plabel in enumerate(pal_names):
        img = render(pi, bg)
        for region, box in card["原图检查框"].items():
            x, y = box["原中心"]
            record[f"{pname}/{plabel}/{region}"] = [int(v) for v in img[y, x]]
json.dump(record, open(WORK / "proof-pixel-values.json", "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(record, ensure_ascii=False, indent=1))

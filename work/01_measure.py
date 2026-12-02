"""Read the press-card inputs and measure every check-box region.

All inputs are untrusted local files; this script is kept outside the input
directory and Python is run with -I. Library path is added explicitly.
"""
import json
import sys

sys.path.insert(0, "/workspace/.pylibs")
import numpy as np
from PIL import Image

BASE = "/workspace/.data/press-inputs"
card = json.load(open(BASE + "/press-card.json", encoding="utf-8"))


def sample(name, center, size):
    im = np.asarray(Image.open(f"{BASE}/{name}").convert("RGB"))
    x, y = center
    w, h = size
    patch = im[y - h // 2:y - h // 2 + h, x - w // 2:x - w // 2 + w]
    cols, counts = np.unique(patch.reshape(-1, 3), axis=0,
                             return_counts=True)
    return [([int(v) for v in c], int(n)) for c, n in zip(cols, counts)], im.shape


for grp in card["合印组"]:
    print("== group", grp["名称"])
    for paper_key, fn in [("深", grp["深"]), ("浅", grp["浅"])]:
        for region, box in card["原图检查框"].items():
            uniq, shape = sample(fn, box["原中心"], box["原像大小"])
            print(f"  {fn:28s} {paper_key}-paper {region:7s}: {uniq} shape={shape}")
        print("  card 观察值:", grp["观察值"][paper_key])

cov = np.asarray(Image.open(BASE + "/" + card["可选独立缺证罩"][0]).convert("L"))
print("\ncoverage size", cov.shape, "levels:", np.unique(cov)[:10],
      "black px:", int((cov == 0).sum()))
ys, xs = np.where(cov == 0)
print("black bbox x", int(xs.min()), int(xs.max()), "y", int(ys.min()), int(ys.max()))
for region, box in card["原图检查框"].items():
    x, y = box["原中心"]
    print("mask level at", region, int(cov[y, x]))

# also check the source plates' ink color
for plate in ["A", "B"]:
    fn = card["原墨版"][plate]["file"]
    im = np.asarray(Image.open(f"{BASE}/{fn}").convert("RGB"))
    # darkest ink pixels
    flat = im.reshape(-1, 3)
    lum = flat.sum(axis=1)
    dark = flat[lum < np.percentile(lum, 5)]
    cols, counts = np.unique(dark, axis=0, return_counts=True)
    order = np.argsort(-counts)[:5]
    print(plate, "ink candidate colors:",
          [([int(v) for v in cols[i]], int(counts[i])) for i in order])

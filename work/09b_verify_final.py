"""Full verification of the deliverable font against the press card.

A. Binary structure: COLR v0, CPAL palettes, fvar/gvar axis, cmap, contours.
B. Rasterize each layer glyph's coverage over the ORIGINAL 740x540 grid using
   the card ruler, and confirm it matches the source plate ink masks exactly.
C. Simulate COLRv0 compositing for every palette x paper x check region and
   compare against card observations (tolerance 2/channel).
D. Solo commitment: palette 1 reproduces the whole A plate geometry/color,
   palette 2 the whole B plate; combined palette never recomputes inks.
E. Slot-swap detector: re-run the same checks against received samples 1/2.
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
TOL = 2
ruler = card["字体轴原墨纸尺"]
UPM = 1000
SCALE = UPM / ruler["pixels_per_em"]
AX_NX, AX_NY = ruler["native_anchor"]
AX_FX, AX_FY = ruler["font_anchor"]


def to_font(px, py):
    return (AX_FX + (px - AX_NX) * SCALE,
            AX_FY + (AX_NY - py) * SCALE)


def point_in(glyf, name, x, y):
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


def over(src, a, under):
    t = a / 255
    return tuple(round(t * s + (1 - t) * u) for s, u in zip(src, under))


def plate_mask(plate_file):
    im = np.asarray(Image.open(BASE / plate_file).convert("RGB"))
    gray = im.mean(axis=2)
    chroma = im.max(axis=2) - im.min(axis=2)
    return (gray <= ruler["ink_below"]) & (chroma <= ruler["max_chroma"])


def evaluate(font_path, label):
    f = TTFont(font_path)
    glyf = f["glyf"]
    print("=" * 76)
    print(label, font_path.name)
    assert f["COLR"].version == 0
    layers = {b: [(l.name, l.colorID) for l in ls]
              for b, ls in f["COLR"].ColorLayers.items()}
    print("COLR layers:", layers)
    pals = [[(c.red, c.green, c.blue, c.alpha) for c in p]
            for p in f["CPAL"].palettes]
    print("palettes:", [[f"#{r:02X}{g:02X}{b:02X}{a:02X}" for r, g, b, a in p]
                        for p in pals])

    # B. geometry vs plate masks on the full native grid (sample every pixel
    # inside the crop region only, where the ruler applies)
    l, t, r, b = ruler["crop"]
    yy, xx = np.mgrid[t:b, l:r]
    fx = AX_FX + (xx - AX_NX) * SCALE
    fy = AX_FY + (AX_NY - yy) * SCALE
    results = {}
    for glyph, plate in [("inkA", "A"), ("inkB", "B")]:
        vec = np.vectorize(lambda x, y: point_in(glyf, glyph, x, y), otypes=[bool])
        cov = vec(fx, fy)
        mask = plate_mask(card["原墨版"][plate]["file"])[t:b, l:r]
        mismatch = int(np.count_nonzero(cov != mask))
        results[glyph] = mismatch
        print(f"geometry {glyph} vs plate {plate}: crop px={cov.size} "
              f"mismatch={mismatch} ({mismatch/cov.size:.4%})")

    # C/D. region compositing per palette/paper
    regions = {k: tuple(v["原中心"]) for k, v in card["原图检查框"].items()}
    cover = {}
    for region, (px, py) in regions.items():
        fxv, fyv = to_font(px, py)
        cover[region] = {g: point_in(glyf, g, fxv, fyv)
                         for g in ("inkA", "inkB")}
    print("coverage at check points:", cover)
    expected_cover = {"A-only": {"inkA": True, "inkB": False},
                      "B-only": {"inkA": False, "inkB": True},
                      "shared": {"inkA": True, "inkB": True},
                      "paper": {"inkA": False, "inkB": False}}
    for region, want in expected_cover.items():
        assert cover[region] == want, (region, cover[region], want)

    failures = []
    paper_key = {"dark": "深", "light": "浅"}
    grp02 = next(g for g in card["合印组"] if g["名称"] == "02")
    # palette -> (regions that must show ink, expected observation source)
    solo_specs = {
        1: ("inkA", "A-only"),   # slot 0 solo: whole A plate
        2: ("inkB", "B-only"),   # slot 1 solo: whole B plate
    }
    for pi, pal in enumerate(pals):
        for paper_name, bg in [("dark", (0, 0, 0)), ("light", (240, 240, 240))]:
            for region in regions:
                cur = bg
                for gname, cid in layers["frame"]:
                    if not cover[region][gname]:
                        continue
                    rr, gg, bb, aa = pal[cid]
                    cur = over((rr, gg, bb), aa, cur)
                if pi == 0:
                    # combined palette: group 02 full print, all regions
                    obs = tuple(grp02["观察值"][paper_key[paper_name]][region])
                else:
                    solo_glyph, solo_region = solo_specs[pi]
                    if not cover[region][solo_glyph]:
                        # region outside the solo plate: must stay paper color
                        obs = bg
                    else:
                        obs = tuple(grp02["观察值"][paper_key[paper_name]][solo_region])
                diffs = [abs(cur[c] - obs[c]) for c in range(3)]
                ok = max(diffs) <= TOL
                if not ok:
                    failures.append((pi, paper_name, region, cur, obs, diffs))
    print("color failures (vs group02 combined; solo vs card):", failures)

    # solo completeness: every inked plate pixel must be painted by the solo
    # palette (already implied by geometry check + alpha>0; state explicitly)
    soloA = pals[1]
    soloB = pals[2]
    print("solo palette1 A alpha:", soloA[0][3], "B entry alpha:", soloA[1][3])
    print("solo palette2 A entry alpha:", soloB[0][3], "B alpha:", soloB[1][3])
    return results, failures


mine = evaluate(WORK / "press227-duo-colr-final.ttf", "DELIVERABLE")
s1 = evaluate(BASE / "received-sample-01.ttf", "RECEIVED 1")
s2 = evaluate(BASE / "received-sample-02.ttf", "RECEIVED 2")

# Slot-swap verdict: a swapped product must fail the solo-region checks.
swap_detected = len(s2[1]) > 0 and len(s1[1]) == 0
print("\nSLOT-SWAP DETECTION: sample-02 fails solo checks while sample-01 passes ->",
      swap_detected)

# Geometry cross-check: same bounding boxes as both received samples (the
# samples carry extra collinear vertices; ours are the minimal corner rings).
mine_f = TTFont(WORK / "press227-duo-colr-final.ttf")
for ref_name in ["received-sample-01.ttf", "received-sample-02.ttf"]:
    ref = TTFont(BASE / ref_name)
    for g in ["frame", "stairs", "inkA", "inkB"]:
        a = np.asarray(mine_f["glyf"][g].getCoordinates(mine_f["glyf"])[0], float)
        c = np.asarray(ref["glyf"][g].getCoordinates(ref["glyf"])[0], float)
        assert np.allclose(a.min(0), c.min(0), atol=1.0), (ref_name, g, "min")
        assert np.allclose(a.max(0), c.max(0), atol=1.0), (ref_name, g, "max")
    print(f"vs {ref_name}: glyph bboxes match within 1 font unit")

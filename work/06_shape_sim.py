"""Shape-aware COLRv0 simulation at the press-card check boxes.

Maps original-image px coordinates to font units with the card's
anchor/pixels_per_em, tests coverage of each layer glyph, then composites
each CPAL palette per region on dark and light paper.
"""
import json
import sys

sys.path.insert(0, "/workspace/.pylibs")
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import GlyphCoordinates

BASE = "/workspace/.data/press-inputs"
card = json.load(open(BASE + "/press-card.json", encoding="utf-8"))
ruler = card["字体轴原墨纸尺"]
UPM = 1000
SCALE = UPM / ruler["pixels_per_em"]
AX_NX, AX_NY = ruler["native_anchor"]
AX_FX, AX_FY = ruler["font_anchor"]


def to_font(px, py):
    fx = AX_FX + (px - AX_NX) * SCALE
    fy = AX_FY + (AX_NY - py) * SCALE
    return fx, fy


def point_in_glyph(glyf_table, name, x, y):
    g = glyf_table[name]
    if g.numberOfContours <= 0:
        return False
    coords, end_pts, flags = g.getCoordinates(glyf_table)
    start = 0
    inside = False
    for end in end_pts:
        n = end - start + 1
        poly = [(coords[i][0], coords[i][1]) for i in range(start, end + 1)]
        # ray casting
        hit = False
        j = n - 1
        for i in range(n):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > y) != (yj > y)) and \
               (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
                hit = not hit
            j = i
        inside = inside or hit
        start = end + 1
    return inside


obs_regions = {k: tuple(v["原中心"]) for k, v in card["原图检查框"].items()}

for fn in ["received-sample-01.ttf", "received-sample-02.ttf"]:
    f = TTFont(f"{BASE}/{fn}")
    glyf = f["glyf"]
    layers = f["COLR"].ColorLayers["frame"]
    print("=" * 72)
    print(fn, "layer order:", [(l.name, l.colorID) for l in layers])
    for region, (px, py) in obs_regions.items():
        fx, fy = to_font(px, py)
        cover = {l.name: point_in_glyph(glyf, l.name, fx, fy) for l in layers}
        print(f"  {region:7s} native=({px},{py}) font=({fx:.1f},{fy:.1f}) cover={cover}")

    # composite per palette and region, shape-aware
    for pi, pal in enumerate(f["CPAL"].palettes):
        rgba = [(c.red, c.green, c.blue, c.alpha) for c in pal]
        print(f"  palette {pi}: {[str(c) for c in pal]}")
        for region, (px, py) in obs_regions.items():
            fx, fy = to_font(px, py)
            for paper_name, bg in [("dark", (0, 0, 0)), ("light", (240, 240, 240))]:
                cur = bg
                for l in layers:
                    if not point_in_glyph(glyf, l.name, fx, fy):
                        continue
                    r, g, b, a = rgba[l.colorID]
                    t = a / 255
                    cur = tuple(round(t * s + (1 - t) * u)
                                for s, u in zip((r, g, b), cur))
                print(f"      {region:7s} {paper_name} -> {cur}")

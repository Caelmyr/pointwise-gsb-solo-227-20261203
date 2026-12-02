"""Compare the two received samples' binaries, glyph outlines and gvar.

Also simulate COLRv0 compositing for every palette on dark and light paper.
"""
import hashlib
import sys

sys.path.insert(0, "/workspace/.pylibs")
from fontTools.ttLib import TTFont

BASE = "/workspace/.data/press-inputs"
paths = [f"{BASE}/received-sample-01.ttf", f"{BASE}/received-sample-02.ttf"]
fonts = [TTFont(p) for p in paths]
for p in paths:
    print(p.split("/")[-1], hashlib.sha256(open(p, "rb").read()).hexdigest()[:16])

# glyf outline equality
g0, g1 = fonts[0]["glyf"], fonts[1]["glyf"]
for name in fonts[0].getGlyphOrder():
    a, b = g0[name], g1[name]
    a.compile(g0) if hasattr(a, "compile") else None
    da = a.getCoordinates(g0)[0] if hasattr(a, "getCoordinates") else None
    db = b.getCoordinates(g1)[0] if hasattr(b, "getCoordinates") else None
    same = list(da) == list(db) if da is not None and db is not None else da is db
    print(f"glyph {name:8s} coords equal: {same} n={len(da) if da is not None else 0}")

# gvar equality
v0 = fonts[0]["gvar"].variations
v1 = fonts[1]["gvar"].variations
print("gvar keys equal:", list(v0.keys()) == list(v1.keys()))
for k in v0:
    b0 = fonts[0]["gvar"].compile(fonts[0]) if False else None
print("gvar table bytes equal:",
      hashlib.sha256(bytes(fonts[0]["gvar"].compile(fonts[0]))).hexdigest()[:12]
      == hashlib.sha256(bytes(fonts[1]["gvar"].compile(fonts[1]))).hexdigest()[:12])


def over(src_rgba, under_rgb):
    r, g, b, a = src_rgba
    t = a / 255
    return tuple(round(t * src_rgb + (1 - t) * u)
                 for src_rgb, u in zip((r, g, b), under_rgb))


for idx, f in enumerate(fonts):
    print(f"\n--- sample {idx+1} compositing simulation ---")
    colr = f["COLR"].ColorLayers["frame"]
    for pi, pal in enumerate(f["CPAL"].palettes):
        rgba = [(c.red, c.green, c.blue, c.alpha) for c in pal]
        for paper_name, bg in [("dark", (0, 0, 0)), ("light", (240, 240, 240))]:
            cur = bg
            for lyr in colr:
                cur = over(rgba[lyr.colorID], cur)
            print(f" palette{pi} {paper_name}: {cur}")

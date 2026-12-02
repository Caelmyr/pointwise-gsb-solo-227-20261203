"""Build the deliverable installable COLRv0 + CPAL variable TTF.

Structure (mirrors the press-card slot contract):
  glyphs: frame (plate A), stairs (plate B), inkA = A outlines, inkB = B outlines
  COLR v0 base glyphs: frame -> [inkA@colorID0, inkB@colorID1]
                       stairs -> [inkB@colorID1]
  CPAL palette 0: both inks (combined press)
       palette 1: A ink + transparent (slot 0 solo -> whole plate A)
       palette 2: transparent + B ink (slot 1 solo -> whole plate B)
Ink codes/alpha are the exact midpoint solutions reproduced by both received
samples: A=(80,60,40)/128, B=(170,140,70)/128.
A wght 100..1000 axis with zero deltas is included so the workbench proof
reader (which requires a real fvar/gvar axis) can load and instance the file.
"""
import json
import sys
from io import BytesIO
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.colorLib import builder as color_builder

EM = 1000
AXIS = "wght"


def norm(rgba):
    return tuple(v / 255 for v in rgba)


INK_A = norm((80, 60, 40, 128))     # #503C2880
INK_B = norm((170, 140, 70, 128))   # #AA8C4680
CLEAR = norm((0, 0, 0, 0))

traced = json.load(open("/workspace/work/traced-contours.json", encoding="utf-8"))


def polygon_glyph(contours):
    pen = TTGlyphPen(None)
    for ring in contours:
        pts = [tuple(round(v) for v in p) for p in ring]
        pen.moveTo(pts[0])
        for p in pts[1:]:
            pen.lineTo(p)
        pen.closePath()
    return pen.glyph()


paths_a = [c["font"] for c in traced["A"]["contours"]]
paths_b = [c["font"] for c in traced["B"]["contours"]]

glyphs = {
    ".notdef": TTGlyphPen(None).glyph(),
    "frame": polygon_glyph(paths_a),
    "stairs": polygon_glyph(paths_b),
    "inkA": polygon_glyph(paths_a),
    "inkB": polygon_glyph(paths_b),
}
order = [".notdef", "frame", "stairs", "inkA", "inkB"]
cmap = {0xE101: "frame", 0xE102: "stairs"}
metrics = {
    ".notdef": (EM, 0),
    "frame": (1000, 170),
    "stairs": (1000, 190),
    "inkA": (1000, 170),
    "inkB": (1000, 190),
}

fb = FontBuilder(EM, isTTF=True)
fb.setupGlyphOrder(order)
fb.setupCharacterMap(cmap)
fb.setupGlyf(glyphs)
fb.setupHorizontalMetrics(metrics)
fb.setupHorizontalHeader(ascent=1050, descent=-300)
fb.setupNameTable({
    "familyName": "Press227 Duo Frame Stairs",
    "styleName": "Regular",
    "uniqueFontIdentifier": "LetterBench press227 duo 2026-12-02",
    "fullName": "Press227 Duo Frame Stairs Regular",
    "psName": "Press227DuoFrameStairs-Regular",
})
fb.setupOS2(sTypoAscender=1050, sTypoDescender=-300, usWinAscent=1080, usWinDescent=310)
fb.setupPost()
fb.setupFvar([(AXIS, 100.0, 100.0, 1000.0, "Weight")], [])
# zero deltas: outlines do not change with weight; axis exists for the reader
neutral = {}
for name in order:
    g = glyphs[name]
    n = len(g.coordinates) if hasattr(g, "coordinates") else 0
    neutral[name] = [TupleVariation(
        {AXIS: (0.0, 1.0, 1.0)},
        [(0, 0)] * n + [(0, 0)] * 4,
    )]
fb.setupGvar(neutral)

# COLR v0 + CPAL
palettes = [
    [INK_A, INK_B],     # 0 combined
    [INK_A, CLEAR],     # 1 slot 0 solo (plate A only)
    [CLEAR, INK_B],     # 2 slot 1 solo (plate B only)
]
cpal = color_builder.buildCPAL(palettes, None)
colr = color_builder.buildCOLR({
    "frame": [("inkA", 0), ("inkB", 1)],
    "stairs": [("inkB", 1)],
}, version=0)

font = fb.font
font["CPAL"] = cpal
font["COLR"] = colr

out = Path("/workspace/work/press227-duo-colr.ttf")
buf = BytesIO()
font.save(buf)
raw = buf.getvalue()
out.write_bytes(raw)
print("wrote", out, len(raw), "bytes")

# round-trip verify
check = TTFont(BytesIO(raw))
check.save(BytesIO())
print("round-trip ok; tables:", sorted(check.keys()))
print("COLR version:", check["COLR"].version)
for base, layers in check["COLR"].ColorLayers.items():
    print(" base", base, [(l.name, l.colorID) for l in layers])
for i, pal in enumerate(check["CPAL"].palettes):
    print(" palette", i, [str(c) for c in pal])
print("fvar:", [(a.axisTag, a.minValue, a.defaultValue, a.maxValue)
                for a in check["fvar"].axes])
print("gvar glyphs:", list(check["gvar"].variations.keys()))

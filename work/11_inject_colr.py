"""Inject COLRv0 + CPAL into the workbench-retained baseline TTF.

The baseline (built and retained through the normal Originals -> Read
contours -> Compile font pipeline) keeps every required table unchanged.
We only append:
  - two layer glyphs inkA/inkB, deep copies of frame/stairs default outlines
  - COLR v0: frame -> [inkA@0, inkB@1]; stairs -> [inkB@1]
  - CPAL: 3 palettes (combined, slot0 solo, slot1 solo)
No geometry or color is recomputed from the press observations; ink codes and
alpha are fixed values shared by every palette.
"""
import copy
import sys
from io import BytesIO
from pathlib import Path

sys.path.insert(0, "/workspace/.pylibs")
from fontTools.ttLib import TTFont
from fontTools.colorLib import builder as color_builder

WORK = Path("/workspace/work")
font = TTFont(WORK / "baseline.ttf")
glyf_table = font["glyf"]

# force gvar decompilation before changing the glyph count
gvar = font["gvar"]
_ = gvar.variations

# deep-copy default outlines into named layer glyphs
for layer, source in [("inkA", "frame"), ("inkB", "stairs")]:
    glyf_table.glyphs[layer] = copy.deepcopy(glyf_table.glyphs[source])
    glyf_table.glyphOrder.append(layer)
    font["hmtx"][layer] = font["hmtx"][source]
    gvar.variations[layer] = copy.deepcopy(gvar.variations[source])
font["maxp"].numGlyphs = len(glyf_table.glyphOrder)

norm = lambda rgba: tuple(v / 255 for v in rgba)
palettes = [
    [norm((80, 60, 40, 128)), norm((170, 140, 70, 128))],
    [norm((80, 60, 40, 128)), norm((0, 0, 0, 0))],
    [norm((0, 0, 0, 0)), norm((170, 140, 70, 128))],
]
font["CPAL"] = color_builder.buildCPAL(palettes, None)
font["COLR"] = color_builder.buildCOLR({
    "frame": [("inkA", 0), ("inkB", 1)],
    "stairs": [("inkB", 1)],
}, version=0)

out = WORK / "press227-duo-colr-final.ttf"
font.save(out)
raw = out.read_bytes()
print("wrote", out, len(raw), "bytes")

check = TTFont(BytesIO(raw))
check.save(BytesIO())  # compile round trip
print("glyph order:", check.getGlyphOrder())
for b, layers in check["COLR"].ColorLayers.items():
    print("COLR", b, [(l.name, l.colorID) for l in layers])
for i, p in enumerate(check["CPAL"].palettes):
    print("CPAL", i, [str(c) for c in p])
print("gvar:", list(check["gvar"].variations.keys()))
print("fvar:", [(a.axisTag, a.minValue, a.maxValue) for a in check["fvar"].axes])
print("cmap:", {hex(k): v for k, v in check.getBestCmap().items()})

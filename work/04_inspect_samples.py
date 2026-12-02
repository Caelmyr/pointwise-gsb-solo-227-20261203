"""Inspect the two received TTF samples: COLR/CPAL tables, layers, glyphs."""
import sys

sys.path.insert(0, "/workspace/.pylibs")
from fontTools.ttLib import TTFont

BASE = "/workspace/.data/press-inputs"
for fn in ["received-sample-01.ttf", "received-sample-02.ttf"]:
    print("=" * 70)
    print(fn)
    f = TTFont(f"{BASE}/{fn}")
    print("tables:", sorted(f.keys()))
    cmap = f.getBestCmap()
    print("cmap:", {hex(k): v for k, v in cmap.items()})
    glyf = f["glyf"]
    for name in f.getGlyphOrder():
        g = glyf[name]
        if g.numberOfContours == 0 and not g.isComposite():
            desc = "empty"
        elif g.isComposite():
            desc = "composite " + str([(c.glyphName, c.x, c.y) for c in g.components])
        else:
            desc = f"{g.numberOfContours} contours, bbox=({g.xMin},{g.yMin},{g.xMax},{g.yMax})"
        print(f"  glyph {name}: {desc}")
    if "COLR" in f:
        colr = f["COLR"]
        print("COLR version:", colr.version)
        for base_glyph, layers in colr.ColorLayers.items():
            print("  base glyph", base_glyph)
            for lyr in layers:
                pal = lyr.colorID
                color = f["CPAL"].palettes[0][pal] if pal < len(f["CPAL"].palettes[0]) else "foreground(0xFFFF)"
                print(f"    layer glyph={lyr.name} colorID={pal} color={color}")
    if "CPAL" in f:
        cpal = f["CPAL"]
        print("CPAL numPalettes:", len(cpal.palettes), "entries:", len(cpal.palettes[0]))
        for i, pal in enumerate(cpal.palettes):
            print("  palette", i, [c.toHex() if hasattr(c, "toHex") else str(c) for c in pal])
    if "fvar" in f:
        for a in f["fvar"].axes:
            print("fvar axis", a.axisTag, a.minValue, a.defaultValue, a.maxValue)
        print("fvar instances:", [(i.subfamilyNameID, i.coordinates) for i in f["fvar"].instances])
    if "gvar" in f:
        print("gvar glyphs with variations:", list(f["gvar"].variations.keys()))
    # head/name basics
    print("unitsPerEm:", f["head"].unitsPerEm)
    for rec in f["name"].names:
        if rec.nameID in (1, 2, 4, 6):
            try:
                print("  name", rec.nameID, rec.toUnicode())
            except Exception:
                pass

#!/usr/bin/env python3
"""Inspect the subset-native-inputs TTFs: cmap, slots, glyf, components, variations."""
import sys, os, json
sys.path.insert(0, '/workspace/work/pylibs')
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import RecordingPen

DIR = '/workspace/data/subset-native-inputs'
FILES = ['factory-13.ttf', 'machine-41.ttf', 'machine-46.ttf', 'machine-51.ttf',
         'machine-54.ttf', 'machine-61.ttf', 'machine-66.ttf']


def glyph_summary(font, name, glyf):
    g = glyf[name]
    d = {'name': name, 'number': font.getGlyphOrder().index(name)}
    if g.isComposite():
        d['type'] = 'composite'
        comps = []
        for c in g.components:
            comps.append({
                'glyph': c.glyphName,
                'glyph_number': font.getGlyphOrder().index(c.glyphName) if c.glyphName in font.getGlyphOrder() else None,
                'x': getattr(c, 'x', None), 'y': getattr(c, 'y', None),
                'scale': getattr(c, 'scale', None),
                'scale01': getattr(c, 'scale01', None),
                'transform': repr(getattr(c, 'transform', None)),
                'flags': c.flags,
            })
        d['components'] = comps
        d['numberOfContours'] = -1
    else:
        d['type'] = 'simple'
        d['numberOfContours'] = g.numberOfContours
        coords = list(g.coordinates) if hasattr(g, 'coordinates') else []
        flags = list(g.flags) if hasattr(g, 'flags') else []
        d['n_points'] = len(coords)
        d['on_curve'] = sum(1 for f in flags if f & 1)
        d['off_curve'] = sum(1 for f in flags if not (f & 1))
        # contour endpoint ranges
        ends = list(g.endPtsOfContours)
        d['endPtsOfContours'] = ends
        d['coords'] = [[int(x), int(y)] for x, y in coords]
        d['flags'] = [int(f) for f in flags]
    hmtx = font['hmtx']
    aw, lsb = hmtx[name]
    d['advance'] = int(aw)
    d['lsb'] = int(lsb)
    if hasattr(g, 'xMin'):
        d['bbox'] = [int(g.xMin), int(g.yMin), int(g.xMax), int(g.yMax)]
    return d


def inspect(path):
    print('=' * 90)
    print('FILE:', os.path.basename(path), os.path.getsize(path), 'bytes')
    font = TTFont(path, recalcBBoxes=False, recalcTimestamp=False)
    print('tables:', sorted(font.keys()))
    print('sfntVersion:', font.sfntVersion)
    order = font.getGlyphOrder()
    print('numGlyphs (maxp):', font['maxp'].numGlyphs, ' glyphOrder len:', len(order))
    print('glyph order:', order)
    # cmap
    cmap = font.getBestCmap()
    print('best cmap entries:', {f'U+{k:04X}': v for k, v in sorted(cmap.items())})
    for t in font['cmap'].tables:
        print('  cmap subtable format', t.format, 'platform', t.platformID, 'platEnc', t.platEncID,
              'lang', t.language, 'nmap', len(t.cmap),
              'maps', {f'U+{k:04X}': v for k, v in sorted(t.cmap.items())})
    # name
    if 'name' in font:
        for rec in font['name'].names:
            if rec.nameID in (1, 2, 4, 6):
                try:
                    print('  name', rec.nameID, repr(rec.toUnicode()))
                except Exception:
                    pass
    # fvar
    if 'fvar' in font:
        fvar = font['fvar']
        for a in fvar.axes:
            print('  fvar axis', a.axisTag, 'min', a.minValue, 'default', a.defaultValue, 'max', a.maxValue)
        for inst in fvar.instances:
            print('  fvar instance', inst.subfamilyNameID, dict(inst.coordinates))
    # gvar
    if 'gvar' in font:
        gvar = font['gvar']
        print('  gvar variations glyphs:', sorted(gvar.variations.keys()))
        for gn, vars_ in gvar.variations.items():
            info = []
            for v in vars_:
                info.append({'axes': dict(v.axes) if hasattr(v, 'axes') else None,
                             'n_tuples': len(v.tuples) if hasattr(v, 'tuples') else None})
            print('    gvar', gn, info)
    # head unitsPerEm etc
    print('  head unitsPerEm', font['head'].unitsPerEm, 'indexToLocFormat', font['head'].indexToLocFormat)
    print('  hhea numberOfHMetrics', font['hhea'].numberOfHMetrics)
    # glyphs
    glyf = font['glyf']
    for name in order:
        try:
            d = glyph_summary(font, name, glyf)
            print('  GLYPH', json.dumps(d, ensure_ascii=False))
        except Exception as e:
            print('  GLYPH', name, 'ERROR', repr(e))
    font.close()


for f in FILES:
    p = os.path.join(DIR, f)
    if os.path.exists(p):
        inspect(p)
    else:
        print('MISSING', p)

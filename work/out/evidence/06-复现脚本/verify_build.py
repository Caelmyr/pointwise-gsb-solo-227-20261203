#!/usr/bin/env python3
"""Strictly verify the built A/B order fonts against factory-13 originals."""
import sys, os, json
from io import BytesIO

sys.path.insert(0, '/workspace/work/pylibs')
sys.path.insert(0, '/workspace/work/scripts')
sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, '/workspace')

from fontTools.ttLib import TTFont

from font_audit import (INPUT_DIR, OUT_DIR, FONT_FILES, audit_file, expand_frames,
                        load_font, contour_rings, sha256_bytes, WEIGHTS)

A = os.path.join(OUT_DIR, 'fonts', 'factory13-order-common-edit-E101-E103-E104.ttf')
B = os.path.join(OUT_DIR, 'fonts', 'factory13-order-more-codes-E101-E102-E103-E104-baked.ttf')
FACTORY = os.path.join(INPUT_DIR, 'factory-13.ttf')

checks = []


def check(name, ok, detail=''):
    if not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    checks.append({'check': name, 'pass': bool(ok), 'detail': detail})
    print(('PASS' if ok else 'FAIL'), '-', name, ('| ' + detail if detail else ''))


def glyph_fingerprint(font, name):
    g = font['glyf'][name]
    if g.isComposite():
        return {'kind': 'composite',
                'components': [c.getComponentInfo()[1] + (c.glyphName,) for c in g.components],
                'advance': int(font['hmtx'][name][0]), 'lsb': int(font['hmtx'][name][1])}
    rings = contour_rings(g)
    return {'kind': 'simple',
            'ends': list(g.endPtsOfContours),
            'coords': [[int(x), int(y)] for x, y in g.coordinates],
            'kept_flags': [int(f) & 0xC1 for f in g.flags],
            'advance': int(font['hmtx'][name][0]), 'lsb': int(font['hmtx'][name][1]),
            'bbox': [int(g.xMin), int(g.yMin), int(g.xMax), int(g.yMax)]}


def flatten_rings(frames):
    """Canonical flattened ring sequence across attributed frames."""
    out = []
    for f in frames:
        for r in f['rings']:
            out.append({'points': r['points'], 'on_curve': r['on_curve'],
                        'signed_area': r['signed_area'], 'orientation': r['orientation']})
    return out


def rings_numeric_equal(x, y, tol=1e-6):
    """Compare flattened ring sequences ignoring int/float serialization types."""
    rx, ry = flatten_rings(x), flatten_rings(y)
    if len(rx) != len(ry):
        return False, f'ring count {len(rx)} vs {len(ry)}'
    for i, (a, b) in enumerate(zip(rx, ry)):
        if a['on_curve'] != b['on_curve']:
            return False, f'ring {i} on-curve flags differ'
        pa, pb = a['points'], b['points']
        if len(pa) != len(pb):
            return False, f'ring {i} point count {len(pa)} vs {len(pb)}'
        for j, ((x1, y1), (x2, y2)) in enumerate(zip(pa, pb)):
            if abs(x1 - x2) > tol or abs(y1 - y2) > tol:
                return False, f'ring {i} point {j} {pa[j]} vs {pb[j]}'
    return True, 'all rings/flags equal within tolerance'


def main():
    a_raw = open(A, 'rb').read()
    b_raw = open(B, 'rb').read()
    fac_raw = open(FACTORY, 'rb').read()
    m51 = TTFont(os.path.join(INPUT_DIR, 'machine-51.ttf'), recalcBBoxes=False, recalcTimestamp=False)
    fac = TTFont(FACTORY, recalcBBoxes=False, recalcTimestamp=False)
    a = TTFont(A, recalcBBoxes=False, recalcTimestamp=False)
    b = TTFont(B, recalcBBoxes=False, recalcTimestamp=False)

    # ---------- A: adopted common-edit order ----------
    check('A exists and is sfnt TTF', open(A, 'rb').read(4) == b'\x00\x01\x00\x00', A)
    check('A slot count == 5 (budget)', a['maxp'].numGlyphs == 5 and len(a.getGlyphOrder()) == 5,
          str(a.getGlyphOrder()))
    check('A glyph order', a.getGlyphOrder() == ['.notdef', 'frame', 'shopSharedFrame', 'signA', 'signB'],
          str(a.getGlyphOrder()))
    cmap_tables = [(t.platformID, t.platEncID, t.format, dict(t.cmap)) for t in a['cmap'].tables]
    for plat, enc, fmt, mp in cmap_tables:
        check(f'A cmap subtable p{plat}/e{enc} fmt{fmt} has exactly E101/E103/E104',
              sorted(mp) == [0xE101, 0xE103, 0xE104],
              {('U+%04X' % k): v for k, v in sorted(mp.items())})
    union = {}
    for _, _, _, mp in cmap_tables:
        union.update(mp)
    check('A no U+E105 or any other mapping', set(union) == {0xE101, 0xE103, 0xE104})
    check('A cmap targets resolve', all(v in a.getGlyphOrder() for v in union.values()))
    for name in ['.notdef', 'frame', 'shopSharedFrame', 'signA', 'signB']:
        ff, af = glyph_fingerprint(fac, name), glyph_fingerprint(a, name)
        check(f'A preserves glyph {name} exactly vs factory', ff == af,
              f'factory adv={ff.get("advance")} A adv={af.get("advance")}')
    check('A keeps wght axis 100/100/1000',
          [(x.axisTag, x.minValue, x.defaultValue, x.maxValue) for x in a['fvar'].axes] == [('wght', 100, 100, 1000)])
    check('A retains gvar table', 'gvar' in a and len(a['gvar'].variations) >= 5)
    # dependency: signs reference the SAME live source slot
    ea = {n: [c.glyphName for c in a['glyf'][n].components] for n in ('signA', 'signB')}
    check('A signA references shopSharedFrame x2', ea['signA'] == ['shopSharedFrame'] * 2, str(ea))
    check('A signB references shopSharedFrame x3', ea['signB'] == ['shopSharedFrame'] * 3, str(ea))
    # expanded A prints equal factory expanded prints for the retained codes at all weights
    for cp in (0xE101, 0xE103, 0xE104):
        for w in WEIGHTS:
            from font_audit import instanced
            fa = instanced(a_raw, w) if w != 100 else TTFont(BytesIO(a_raw), recalcBBoxes=False)
            ff = instanced(fac_raw, w) if w != 100 else fac
            ga = expand_frames(fa, codepoint=cp)
            gf = expand_frames(ff, codepoint=cp)
            same = json.dumps([f['rings'] for f in ga], sort_keys=True) == \
                   json.dumps([f['rings'] for f in gf], sort_keys=True)
            adv_a = fa['hmtx'][fa.getBestCmap()[cp]][0]
            adv_f = ff['hmtx'][ff.getBestCmap()[cp]][0]
            check(f'A U+{cp:04X} w={w} expanded outlines+flags == factory', same and adv_a == adv_f,
                  f'adv {adv_a} vs {adv_f}, frames {len(ga)}')

    # ---------- B: alternative more-codes baked ----------
    check('B exists and is sfnt TTF', open(B, 'rb').read(4) == b'\x00\x01\x00\x00', B)
    check('B slot count == 5', b['maxp'].numGlyphs == 5 and len(b.getGlyphOrder()) == 5, str(b.getGlyphOrder()))
    check('B glyph order', b.getGlyphOrder() == ['.notdef', 'frame', 'stairs', 'signA', 'signB'],
          str(b.getGlyphOrder()))
    bmap = b.getBestCmap()
    check('B cmap exactly E101-E104', sorted(bmap) == [0xE101, 0xE102, 0xE103, 0xE104],
          {('U+%04X' % k): v for k, v in sorted(bmap.items())})
    for t in b['cmap'].tables:
        check(f'B cmap p{t.platformID}/e{t.platEncID} no E105', 0xE105 not in t.cmap and sorted(t.cmap) == [0xE101, 0xE102, 0xE103, 0xE104])
    for name in ['.notdef', 'frame', 'stairs']:
        ff, bf = glyph_fingerprint(fac, name), glyph_fingerprint(b, name)
        check(f'B preserves {name} exactly vs factory', ff == bf)
    # baked signs must equal the factory composite expansion geometry
    for cp, baked_name, nframes in ((0xE103, 'signA', 2), (0xE104, 'signB', 3)):
        gb = expand_frames(b, codepoint=cp)
        gf = expand_frames(fac, codepoint=cp)
        same, why = rings_numeric_equal(gb, gf)
        check(f'B U+{cp:04X} baked print == factory composite print (flattened rings)', same
              and len(gb) == 1 and gb[0]['leaf_glyph'] == baked_name,
              f'{why}; leaf={gb[0]["leaf_glyph"]} rings={gb[0]["n_rings"]} vs factory frames={len(gf)}')
    # B's baked signs should match the authentic machine-51 more-codes exemplar point-for-point
    for name in ('signA', 'signB'):
        check(f'B baked {name} fingerprint == machine-51 {name}',
              glyph_fingerprint(b, name) == glyph_fingerprint(m51, name))
    for name in ('.notdef', 'frame', 'stairs'):
        check(f'B {name} fingerprint == machine-51 {name}',
              glyph_fingerprint(b, name) == glyph_fingerprint(m51, name))
    # B keeps stairs weight variation behaviour (22 @425, 61 @1000 max delta)
    from font_audit import weight_audit
    bwa = {(r['char'], r['weight']): r['max_coord_delta_vs_100'] for r in weight_audit(open(B, 'rb').read())}
    check('B stairs w425 variation delta 22', bwa.get(('U+E102', 425)) == 22.0, str(bwa.get(('U+E102', 425))))
    check('B stairs w1000 variation delta 61', bwa.get(('U+E102', 1000)) == 61.0, str(bwa.get(('U+E102', 1000))))
    check('B has no component edges (fully baked)',
          all(not b['glyf'][n].isComposite() for n in b.getGlyphOrder()))

    # ---------- LetterBench own validator ----------
    try:
        from letterbench import fontio
        info_a = fontio.face_info(a_raw)
        info_b = fontio.face_info(b_raw)
        check('LetterBench fontio.face_info accepts A', info_a['axis']['tag'] == 'wght'
              and [g['codepoint'] for g in info_a['glyphs']] == [0xE101, 0xE103, 0xE104],
              json.dumps(info_a, ensure_ascii=False))
        check('LetterBench fontio.face_info accepts B',
              [g['codepoint'] for g in info_b['glyphs']] == [0xE101, 0xE102, 0xE103, 0xE104],
              json.dumps(info_b, ensure_ascii=False))
        for cp in (0xE103, 0xE104):
            ginfo = fontio.glyph_at(a_raw, cp, 425)
            check(f'LetterBench glyph_at A U+{cp:04X} @425 returns contours',
                  len(ginfo['contours']) in (4, 6) and ginfo['advance'] == 2680,
                  f"contours={len(ginfo['contours'])} advance={ginfo['advance']}")
        try:
            fontio.glyph_at(a_raw, 0xE105, 425)
            check('LetterBench glyph_at A U+E105 must fail', False, 'no error raised')
        except Exception as e:
            check('LetterBench glyph_at A U+E105 rejected', 'no outline' in str(e), str(e))
    except Exception as e:
        check('LetterBench fontio validation import/run', False, repr(e))

    result = {'all_pass': all(c['pass'] for c in checks), 'checks': checks,
              'A_sha256': sha256_bytes(a_raw), 'B_sha256': sha256_bytes(b_raw)}
    with open(os.path.join(OUT_DIR, 'verify-build.json'), 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print('\nTOTAL', len(checks), 'PASS', sum(c['pass'] for c in checks), 'FAIL', sum(not c['pass'] for c in checks))
    print('ALL_PASS', result['all_pass'])


if __name__ == '__main__':
    main()

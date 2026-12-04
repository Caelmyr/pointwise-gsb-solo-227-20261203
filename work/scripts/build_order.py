#!/usr/bin/env python3
"""Build the two candidate order TTFs from the preserved factory-13.ttf.

A (ADOPTED, common-edit): 5 slots [.notdef, frame(E101), shopSharedFrame(S),
  signA(E103=2xS), signB(E104=3xS)]; cmap only U+E101/E103/E104. The single
  simple source frame S is the one editable entity; both required signs are
  live composite references to it. U+E102 (stairs) and the U+E105 alias are
  removed.
B (DOCUMENTED ALTERNATIVE, more codes): 5 slots [.notdef, frame(E101),
  stairs(E102), signA(E103 baked 2 frames), signB(E104 baked 3 frames)];
  cmap U+E101..E104. All frame copies are baked into the sign glyphs, so the
  common-edit dependency is gone. This is the 'more licensed characters'
  adoption, kept as the alternative the work card permits.

The input factory-13.ttf is only read; nothing under data/ is modified.
"""
import sys, os, shutil, json, hashlib
from io import BytesIO

sys.path.insert(0, '/workspace/work/pylibs')
sys.path.insert(0, '/workspace/work/scripts')

from fontTools.ttLib import TTFont
from fontTools.subset import Subsetter, Options
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables import ttProgram

from font_audit import (INPUT_DIR, OUT_DIR, sha256_file, sha256_bytes,
                        contour_rings, load_font)

FACTORY = os.path.join(INPUT_DIR, 'factory-13.ttf')
WORKCARD = os.path.join(INPUT_DIR, '工卡.md')
FONT_OUT = os.path.join(OUT_DIR, 'fonts')
os.makedirs(FONT_OUT, exist_ok=True)

A_PATH = os.path.join(FONT_OUT, 'factory13-order-common-edit-E101-E103-E104.ttf')
B_PATH = os.path.join(FONT_OUT, 'factory13-order-more-codes-E101-E102-E103-E104-baked.ttf')


def build_a(factory_path=FACTORY, a_path=A_PATH):
    raw = open(factory_path, 'rb').read()
    font = TTFont(BytesIO(raw), recalcBBoxes=False, recalcTimestamp=False)
    opts = Options()
    opts.glyph_names = True          # keep shopSharedFrame / signA / signB names
    opts.notdef_glyph = True
    opts.notdef_outline = True
    opts.recalc_bounds = False       # geometry unchanged -> keep original bboxes
    opts.recalc_timestamp = False
    opts.hinting = False
    # Use the subsetter's default name retention (keeps family records and the
    # name IDs referenced by the fvar wght axis, incl. nameID 256 'Weight').
    ss = Subsetter(options=opts)
    ss.populate(unicodes=[0xE101, 0xE103, 0xE104])
    ss.subset(font)
    font.save(a_path)
    return a_path, open(a_path, 'rb').read()


def baked_sign_glyph(source_glyph, placements, frame_ring_count=2):
    """Build a simple sign glyph with translated copies of a 2-ring frame.

    placements: list of (tx, ty) for each original ink frame. Each frame
    contributes the source's rings in order; the overlap flag 0x40 is placed
    on the first point of every frame's inner (CCW) ring, matching the
    fixture's original flag convention.
    """
    rings = contour_rings(source_glyph)
    assert len(rings) == frame_ring_count, f'expected {frame_ring_count} rings per frame'
    coords = []
    flags = bytearray()
    ends = []
    for (tx, ty) in placements:
        for ri, ring in enumerate(rings):
            start_index = len(coords)
            for (x, y), on in zip(ring['points'], ring['on_curve']):
                coords.append((int(x) + tx, int(y) + ty))
                fl = 0x01 if on else 0
                flags.append(fl)
            # tag the first point of the inner ring (ring index 0 of each frame)
            if ri == 0:
                flags[start_index] |= 0x40
            ends.append(len(coords) - 1)
    g = Glyph()
    g.numberOfContours = len(ends)
    g.endPtsOfContours = ends
    g.coordinates = GlyphCoordinates(coords)
    g.flags = flags
    g.program = ttProgram.Program()  # empty instruction stream, as TTGlyphPen does
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    g.xMin, g.yMin, g.xMax, g.yMax = min(xs), min(ys), max(xs), max(ys)
    return g


def build_b(factory_path=FACTORY, b_path=B_PATH):
    font = TTFont(factory_path, recalcBBoxes=False, recalcTimestamp=False)
    glyf = font['glyf']
    # Decompile/trim variation and cmap tables WHILE the original 6-slot order
    # is still in place (gvar header carries glyphCount=6 and its decompile
    # cross-checks the font glyph order).
    gvar = font['gvar']
    gvar.variations.pop('shopSharedFrame', None)
    for t in font['cmap'].tables:
        t.cmap.pop(0xE105, None)
    s = glyf['shopSharedFrame']
    # force decompile of the source
    _ = contour_rings(s)
    # Bake E103 signA: two frames at (0,0) and (740,0) -- original offsets.
    glyf['signA'] = baked_sign_glyph(s, [(0, 0), (740, 0)])
    # Bake E104 signB: three frames at (10,0),(920,0),(1840,0).
    glyf['signB'] = baked_sign_glyph(s, [(10, 0), (920, 0), (1840, 0)])
    # Drop the shared source slot through the glyf table API first (keeps its
    # glyphOrder/glyphs consistent), then sync the TTFont-level order.
    del glyf['shopSharedFrame']
    font.setGlyphOrder(list(glyf.glyphOrder))
    new_order = font.getGlyphOrder()
    assert new_order == ['.notdef', 'frame', 'stairs', 'signA', 'signB'], new_order
    # Sync header counts / metrics for exactly five full metrics.
    font['maxp'].numGlyphs = len(new_order)
    font['hhea'].numberOfHMetrics = len(new_order)
    font['hmtx'].metrics = {
        '.notdef': (1000, 260),
        'frame': (1000, 170),
        'stairs': (1000, 190),
        'signA': (2680, 170),
        'signB': (2680, 180),
    }
    font.save(b_path)
    return b_path, open(b_path, 'rb').read()


def main():
    import argparse
    ap = argparse.ArgumentParser(description='Build the 5-slot label order adoptions from a same-class factory TTF.')
    ap.add_argument('--input', default=FACTORY, help='same-class original TTF (default: data/subset-native-inputs/factory-13.ttf)')
    ap.add_argument('--mode', choices=['common', 'more', 'both'], default='both',
                    help='common = preserve shared component edit (U+E101/E103/E104); '
                         'more = all four licensed codes baked; both = build both candidates')
    ap.add_argument('--outdir', default=FONT_OUT)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.input))[0]
    default_input = os.path.abspath(args.input) == os.path.abspath(FACTORY)
    if default_input and args.outdir == FONT_OUT:
        a_path, b_path = A_PATH, B_PATH
        manifest_path = os.path.join(OUT_DIR, 'build-manifest.json')
    else:
        a_path = os.path.join(args.outdir, f'{stem}-common-edit-E101-E103-E104.ttf')
        b_path = os.path.join(args.outdir, f'{stem}-more-codes-E101-E102-E103-E104-baked.ttf')
        manifest_path = os.path.join(args.outdir, f'build-manifest-{stem}.json')
    card_raw = open(WORKCARD, 'rb').read() if os.path.exists(WORKCARD) else b''
    factory_hash = sha256_file(args.input)
    result = {'input': args.input, 'input_sha256': factory_hash, 'mode': args.mode}
    if args.mode in ('common', 'both'):
        a_path, a_raw = build_a(args.input, a_path)
        result['adopted_common'] = {'path': a_path, 'sha256': sha256_bytes(a_raw), 'bytes': len(a_raw),
                                    'codes': {'U+E101': 'frame', 'U+E103': 'signA', 'U+E104': 'signB'}, 'slots': 5}
    if args.mode in ('more', 'both'):
        b_path, b_raw = build_b(args.input, b_path)
        result['alternative_more'] = {'path': b_path, 'sha256': sha256_bytes(b_raw), 'bytes': len(b_raw),
                                      'codes': {'U+E101': 'frame', 'U+E102': 'stairs', 'U+E103': 'signA', 'U+E104': 'signB'}, 'slots': 5}
    if default_input:
        result['original'] = {
            'factory-13.ttf': {'path': FACTORY, 'sha256': factory_hash, 'bytes': os.path.getsize(FACTORY)},
            '工卡.md': {'path': WORKCARD, 'sha256': sha256_bytes(card_raw), 'bytes': len(card_raw)},
        }
        result['adopted'] = result.get('adopted_common')
        result['alternative'] = result.get('alternative_more')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

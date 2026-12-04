#!/usr/bin/env python3
"""Generate tidy CSV evidence, cross-file imprint equivalence and dependency map PNG."""
import sys, os, json, csv

sys.path.insert(0, '/workspace/work/pylibs')
sys.path.insert(0, '/workspace/work/scripts')
sys.path.insert(0, '/opt/pointwise-env/site-packages')

from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont
from font_audit import INPUT_DIR, OUT_DIR, FONT_FILES, expand_frames, instanced

P = os.path.join(OUT_DIR, 'tables')
os.makedirs(P, exist_ok=True)
A_PATH = os.path.join(OUT_DIR, 'fonts', 'factory13-order-common-edit-E101-E103-E104.ttf')
B_PATH = os.path.join(OUT_DIR, 'fonts', 'factory13-order-more-codes-E101-E102-E103-E104-baked.ttf')

ALLOWED = {0xE101, 0xE102, 0xE103, 0xE104}


def flatten(frames):
    out = []
    for f in frames:
        for r in f['rings']:
            out.append((r['points'], r['on_curve']))
    return out


def rings_equal(a, b, tol=1e-6):
    ra, rb = flatten(a), flatten(b)
    if len(ra) != len(rb):
        return False
    for (pa, oa), (pb, ob) in zip(ra, rb):
        if oa != ob or len(pa) != len(pb):
            return False
        for (x1, y1), (x2, y2) in zip(pa, pb):
            if abs(x1 - x2) > tol or abs(y1 - y2) > tol:
                return False
    return True


def main():
    audit = json.load(open(os.path.join(OUT_DIR, 'audit.json'), encoding='utf-8'))

    # ---- cmap-audit.csv ----
    with open(os.path.join(P, 'cmap-audit.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['file', 'platformID', 'platEncID', 'cmap_format', 'codepoint_dec', 'char',
                    'glyph', 'in_published_domain_E101_E104', 'verdict'])
        for fn, r in audit.items():
            for t in r['cmap_tables']:
                for ch, gn in t['map'].items():
                    cp = int(ch[2:], 16)
                    ok = cp in ALLOWED
                    verdict = 'allowed licensed/required code' if ok else 'UNAPPROVED mapping - must be removed'
                    if cp == 0xE105:
                        verdict = 'unlicensed old frame alias (U+E105) - forbidden on the shipped order'
                    w.writerow([fn, t['platformID'], t['platEncID'], t['format'], cp, ch, gn,
                                'yes' if ok else 'NO', verdict])

    # ---- slot-dependency.csv ----
    with open(os.path.join(P, 'slot-dependency.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['file', 'slot', 'glyph', 'kind', 'numberOfContours', 'mapped_codepoints',
                    'direct_component_children', 'reachable_from_cmap_target', 'machine_slot_budget_5'])
        for fn, r in audit.items():
            for row in r['accounting']['rows']:
                w.writerow([fn, row['slot'], row['glyph'], row['kind'], row['numberOfContours'],
                            ';'.join(row['mapped_codepoints']), ';'.join(row['component_edges']),
                            'yes' if row['reachable_from_cmap'] else 'no (.notdef/fallback)',
                            'within' if r['accounting']['num_glyphs'] <= 5 else 'OVER 5 SLOTS'])

    # ---- weight-check.csv ----
    with open(os.path.join(P, 'weight-check.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['file', 'char', 'weight_axis_value', 'advance', 'expanded_frames',
                    'rings_total', 'max_coord_delta_vs_weight100'])
        for fn, r in audit.items():
            for row in r['weight_audit']:
                w.writerow([fn, row['char'], row['weight'], row['advance'], row['n_frames'],
                            row['n_rings_total'], row['max_coord_delta_vs_100']])

    # ---- imprint-equivalence.csv at the card mid weight 425 vs factory ----
    fac_raw = open(os.path.join(INPUT_DIR, 'factory-13.ttf'), 'rb').read()
    fac425 = instanced(fac_raw, 425)
    fac_cmap = fac425.getBestCmap()
    eq_rows = []
    targets = {
        'factory-13.ttf': fac_raw,
        'machine-41.ttf': open(os.path.join(INPUT_DIR, 'machine-41.ttf'), 'rb').read(),
        'machine-46.ttf': open(os.path.join(INPUT_DIR, 'machine-46.ttf'), 'rb').read(),
        'machine-51.ttf': open(os.path.join(INPUT_DIR, 'machine-51.ttf'), 'rb').read(),
        'machine-54.ttf': open(os.path.join(INPUT_DIR, 'machine-54.ttf'), 'rb').read(),
        'machine-61.ttf': open(os.path.join(INPUT_DIR, 'machine-61.ttf'), 'rb').read(),
        'machine-66.ttf': open(os.path.join(INPUT_DIR, 'machine-66.ttf'), 'rb').read(),
        'A-adopted': open(A_PATH, 'rb').read(),
        'B-alternative': open(B_PATH, 'rb').read(),
    }
    for label, raw in targets.items():
        try:
            font = instanced(raw, 425)
        except Exception as e:
            eq_rows.append([label, '-', '-', 'LOAD_FAIL', repr(e)])
            continue
        cmap = font.getBestCmap()
        for cp in (0xE101, 0xE102, 0xE103, 0xE104, 0xE105):
            if cp not in cmap:
                eq_rows.append([label, 'U+%04X' % cp, 'absent', '', 'not typeable (no cmap)'])
                continue
            if cp not in fac_cmap:
                eq_rows.append([label, 'U+%04X' % cp, cmap[cp], '', 'present but absent in factory reference'])
                continue
            gf = expand_frames(fac425, codepoint=cp)
            gt = expand_frames(font, codepoint=cp)
            same = rings_equal(gf, gt)
            adv_same = fac425['hmtx'][fac_cmap[cp]][0] == font['hmtx'][cmap[cp]][0]
            eq_rows.append([label, 'U+%04X' % cp, cmap[cp], font['hmtx'][cmap[cp]][0],
                             'imprint+flags identical to factory@425' if same and adv_same
                             else f'DIFF geometry={not same} advance={adv_same}'])
    with open(os.path.join(P, 'imprint-equivalence.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['font', 'char', 'glyph', 'advance_at_425', 'comparison_vs_factory'])
        w.writerows(eq_rows)
    for r in eq_rows:
        print(r)

    draw_dependency_map()
    print('CSV tables written to', P)


def font(size, bold=False):
    path = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    if os.path.exists(path):
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def box(d, xy, text, fill=(255, 255, 255), outline=(45, 74, 58), width=3, tcolor=(20, 40, 30), fsize=20, bold=False, sub=None):
    x0, y0, x1, y1 = xy
    d.rounded_rectangle(xy, radius=10, fill=fill, outline=outline, width=width)
    f = font(fsize, bold)
    d.text((x0 + 12, y0 + 8), text, fill=tcolor, font=f)
    if sub:
        fs = font(15)
        d.text((x0 + 12, y0 + fsize + 12), sub, fill=(90, 110, 95), font=fs)


def arrow(d, p0, p1, color=(45, 74, 58), width=4, label=None, lcolor=(45, 74, 58)):
    d.line([p0, p1], fill=color, width=width)
    import math
    ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
    L = 12
    for da in (2.6, -2.6):
        d.line([p1, (p1[0] + L * math.cos(ang + da), p1[1] + L * math.sin(ang + da))], fill=color, width=width)
    if label:
        f = font(14)
        mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
        d.rectangle([mx - 4, my - 12, mx + 4 + len(label) * 8, my + 10], fill=(250, 247, 235))
        d.text((mx, my - 11), label, fill=lcolor, font=f)


def mtext(d, xy, text, fill=(20, 40, 30), size=16, bold=False, spacing=4):
    d.multiline_text(xy, text, fill=fill, font=font(size, bold), spacing=spacing)


def draw_dependency_map():
    W, H = 1760, 1300
    img = Image.new('RGB', (W, H), (250, 247, 235))
    d = ImageDraw.Draw(img)
    d.text((40, 22), 'LetterBench label order - real glyf component dependencies and common-edit trace',
           fill=(20, 40, 30), font=font(30, True))
    d.text((40, 62), 'Arrows = TrueType composite references (glyf component glyphName + integer translate). Red panel = broken shared edit.',
           fill=(90, 110, 95), font=font(18))

    def panel(y, h, title, color):
        d.rounded_rectangle([30, y, W - 30, y + h], radius=16, outline=color, width=3, fill=(255, 253, 244))
        d.text((52, y + 14), title, fill=color, font=font(22, True))

    def tag(x, y, text, color=(45, 74, 58)):
        f = font(15, True)
        w = d.textlength(text, font=f) + 16
        d.rounded_rectangle([x - 8, y - 12, x + w, y + 12], radius=6, fill=(250, 247, 235), outline=color, width=1)
        d.text((x, y - 10), text, fill=color, font=f)

    # ---- Panel 1: adopted A ----
    y = 95
    panel(y, 330, 'A ADOPTED  factory13-order-common-edit  (5 slots)  - both required signs share ONE live source frame', (37, 90, 60))
    box(d, (60, y + 70, 270, y + 155), '.notdef', sub='slot0 fallback adv=1000', fsize=20)
    box(d, (60, y + 190, 330, y + 285), 'frame', fill=(232, 244, 235), sub='slot1 mapped U+E101 (5 loops, 3 marks)', fsize=20, bold=True)
    mtext(d, (60, y + 292), 'E101 print is self-contained\n(its box loops are baked here)', fill=(90, 110, 95), size=14)
    box(d, (560, y + 110, 900, y + 240), 'shopSharedFrame', fill=(214, 238, 220), outline=(20, 110, 60), width=5,
        sub='slot2 THE shared entity frame\n2 expanded closed loops, 16 on-curve pts\neditable point[0]=(305,503)', fsize=21, bold=True)
    box(d, (1260, y + 70, 1640, y + 155), 'signA  U+E103', fill=(232, 244, 235), sub='slot3 two-frame print  adv=2680', fsize=21, bold=True)
    box(d, (1260, y + 190, 1640, y + 275), 'signB  U+E104', fill=(232, 244, 235), sub='slot4 three-frame print  adv=2680', fsize=21, bold=True)
    arrow(d, (900, y + 150), (1260, y + 112))
    tag(1030, y + 118, 'x2  @(0,0) / (740,0)')
    arrow(d, (900, y + 205), (1260, y + 232))
    tag(1010, y + 232, 'x3  @(10,920,1840)')
    d.text((560, y + 292), 'Mutation proof on a throwaway copy: edit S.point[0] +40x -> all 5 original ink frames follow (E103 x2 + E104 x3).',
           fill=(20, 110, 60), font=font(17, True))

    # ---- Panel 2: machine-61 good return ----
    y = 445
    panel(y, 330, 'machine-61 RETURN  - verified common-edit for the two required chars only (5 slots; cmap U+E103/U+E104)', (37, 90, 60))
    box(d, (60, y + 120, 270, y + 205), '.notdef', sub='slot0', fsize=20)
    box(d, (340, y + 105, 640, y + 230), 'frame', fill=(214, 238, 220), outline=(20, 110, 60), width=5,
        sub='slot1 SIMPLE source frame\n2 loops / 16 pts\npoint[0]=(305,503)', fsize=20, bold=True)
    box(d, (740, y + 105, 1060, y + 230), 'shopSharedFrame', fill=(240, 248, 242), sub='slot2 composite wrapper\nreferences frame @(0,0)', fsize=19)
    box(d, (1260, y + 70, 1640, y + 155), 'signA  U+E103', fill=(232, 244, 235), sub='slot3 -> wrapper x2', fsize=21, bold=True)
    box(d, (1260, y + 190, 1640, y + 275), 'signB  U+E104', fill=(232, 244, 235), sub='slot4 -> wrapper x3', fsize=21, bold=True)
    arrow(d, (640, y + 168), (740, y + 168)); tag(668, y + 150, '@(0,0)')
    arrow(d, (1060, y + 140), (1260, y + 112)); tag(1100, y + 118, 'x2')
    arrow(d, (1060, y + 200), (1260, y + 232)); tag(1100, y + 226, 'x3')
    d.text((340, y + 285), 'Mutation frame[0] -> 5/5 leaf frames follow through the wrapper (raster diff E103=306px, E104=459px @425).',
           fill=(20, 110, 60), font=font(17, True))

    # ---- Panel 3: machine-66 broken ----
    y = 795
    panel(y, 470, 'machine-66 RETURN  - same imprints/contours/advances as A (0 pixel diff), but common edit is broken: two rival source copies', (170, 60, 40))
    box(d, (60, y + 120, 270, y + 205), '.notdef', sub='slot0', fsize=20)
    box(d, (340, y + 70, 640, y + 165), 'frame', fill=(250, 226, 214), outline=(190, 70, 40), width=4,
        sub='slot1 SIMPLE copy - referenced ONLY by signB', fsize=19, bold=True)
    box(d, (340, y + 220, 640, y + 315), 'shopSharedFrame', fill=(250, 226, 214), outline=(190, 70, 40), width=4,
        sub='slot2 SIMPLE duplicate outline - referenced ONLY by signA', fsize=18, bold=True)
    box(d, (1260, y + 70, 1640, y + 165), 'signB  U+E104', fill=(232, 244, 235), sub='slot4 -> frame x3  @(10,920,1840)', fsize=20, bold=True)
    box(d, (1260, y + 220, 1640, y + 315), 'signA  U+E103', fill=(232, 244, 235), sub='slot3 -> shopSharedFrame x2 @(0,740)', fsize=20, bold=True)
    arrow(d, (640, y + 118), (1260, y + 118), color=(190, 70, 40), width=4)
    tag(820, y + 100, 'edit frame[0]: E104 three frames FOLLOW', color=(190, 70, 40))
    arrow(d, (640, y + 268), (1260, y + 268), color=(190, 70, 40), width=4)
    tag(800, y + 250, 'edit shopSharedFrame[0]: E103 two frames FOLLOW only', color=(190, 70, 40))
    d.line([(490, y + 165), (490, y + 220)], fill=(190, 70, 40), width=3)
    mtext(d, (505, y + 170), 'no component\nreference between\nthe two copies', fill=(190, 70, 40), size=15, bold=True)
    d.rounded_rectangle([60, y + 330, W - 60, y + 458], radius=10, fill=(252, 240, 236), outline=(190, 70, 40), width=2)
    mtext(d, (80, y + 342),
          'Signed verdict for machine-66: NOT acceptable for the common-edit commitment.\n'
          'Editing the canonical frame point (305,503) in glyph "frame" moves the 3 ink frames of U+E104,\n'
          'but NONE of the 2 original ink frames of U+E103: signA references the independent duplicate glyph\n'
          '"shopSharedFrame" (vector changed points = 0; raster diff U+E103 = 0 px). Font proof Compare reports\n'
          '0 different pixels for both chars at wght 425 - the real dependency trace and mutation test are the only detector.',
          fill=(140, 45, 30), size=17, bold=False, spacing=7)

    out = os.path.join(OUT_DIR, 'dependency-map.png')
    img.save(out)
    print('wrote', out)


if __name__ == '__main__':
    main()

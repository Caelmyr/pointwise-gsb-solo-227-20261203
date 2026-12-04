#!/usr/bin/env python3
"""Common-edit mutation propagation proof.

For each case we mutate ONE original contour point of ONE candidate source frame
on a throwaway in-memory/temp copy (never the preserved inputs, never the
delivered file, never anything imported into the workbench), then attribute the
change to every original ink frame of U+E103 and U+E104 through the real
component dependency graph. Also renders before/after with the same native
FreeType/PIL stack used by LetterBench Font proof.
"""
import sys, os, json, csv, shutil
from io import BytesIO

sys.path.insert(0, '/workspace/work/pylibs')
sys.path.insert(0, '/workspace/work/scripts')
sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, '/workspace')

import numpy as np
from PIL import Image, ImageDraw

from fontTools.ttLib import TTFont

from font_audit import INPUT_DIR, OUT_DIR, expand_frames, contour_rings, sha256_bytes

MUT_DIR = os.path.join(OUT_DIR, 'mutation')
os.makedirs(MUT_DIR, exist_ok=True)
DX, DY = 40, 0
TARGET_XY = (305, 503)  # first point of the shared box's inner closed loop

CASES = [
    # (label, font file or built path, mutated glyph, point index, codepoints to check, relation)
    ('A-adopted-common-edit', os.path.join(OUT_DIR, 'fonts', 'factory13-order-common-edit-E101-E103-E104.ttf'),
     'shopSharedFrame', 0, (0xE103, 0xE104), 'adopted: signs -> live shared source S'),
    ('machine-61-good-return', os.path.join(INPUT_DIR, 'machine-61.ttf'),
     'frame', 0, (0xE103, 0xE104), 'good return: signs -> shopSharedFrame(comp) -> frame(simple)'),
    ('machine-66-broken-on-frame', os.path.join(INPUT_DIR, 'machine-66.ttf'),
     'frame', 0, (0xE103, 0xE104), 'broken return: signB -> frame; signA -> duplicate shopSharedFrame'),
    ('machine-66-broken-on-sharedcopy', os.path.join(INPUT_DIR, 'machine-66.ttf'),
     'shopSharedFrame', 0, (0xE103, 0xE104), 'broken return converse: signA -> shopSharedFrame copy; signB -> frame'),
    ('machine-46-partial', os.path.join(INPUT_DIR, 'machine-46.ttf'),
     'shopSharedFrame', 0, (0xE103, 0xE104), 'partial: signA composite shares S; signB baked'),
    ('machine-51-all-baked', os.path.join(INPUT_DIR, 'machine-51.ttf'),
     'signA', 0, (0xE103, 0xE104), 'more-codes exemplar: all frames baked, no shared slot'),
    ('B-our-more-codes-baked', os.path.join(OUT_DIR, 'fonts', 'factory13-order-more-codes-E101-E102-E103-E104-baked.ttf'),
     'signA', 0, (0xE103, 0xE104), 'our alternative B: all frames baked'),
]


def ink_frame_units(font, cp):
    """Split expanded glyph into per-original-ink-frame units (each box = 2 loops)."""
    frames = expand_frames(font, codepoint=cp)
    units = []
    ordinal = 0
    for fr in frames:
        rings = fr['rings']
        if fr['chain']:
            # Composite leaf placement: this leaf is one source box (2 loops).
            groups = [rings]
        else:
            # Simple baked sign: its rings are ordered [frame0 inner, frame0
            # outer, frame1 inner, frame1 outer, ...] -> group per ink frame.
            groups = [rings[i:i + 2] for i in range(0, len(rings), 2)]
        for gi, group in enumerate(groups):
            ordinal += 1
            units.append({
                'char': 'U+%04X' % cp, 'cp': cp, 'ordinal_in_char': gi + 1,
                'top_glyph': fr['top_glyph'], 'leaf_glyph': fr['leaf_glyph'],
                'chain': fr['chain'], 'placement': fr['placement'],
                'rings': group,
                'key': (cp, fr['top_glyph'], fr['leaf_glyph'],
                        tuple((s['parent'], s['component_index'], s['child'], s['tx'], s['ty'])
                              for s in fr['chain']), gi),
            })
    return units


def unit_points(unit):
    pts = []
    for r in unit['rings']:
        pts.extend((p[0], p[1]) for p in r['points'])
    return pts


def mutate_bytes(path, glyph_name, idx, dx, dy, out_path):
    raw = open(path, 'rb').read()
    font = TTFont(BytesIO(raw), recalcBBoxes=True, recalcTimestamp=False)
    g = font['glyf'][glyph_name]
    old = tuple(int(v) for v in g.coordinates[idx])
    g.coordinates[idx] = (old[0] + dx, old[1] + dy)
    # force bounds refresh for the mutated simple glyph
    if g.numberOfContours > 0:
        xs = [int(p[0]) for p in g.coordinates]
        ys = [int(p[1]) for p in g.coordinates]
        g.xMin, g.yMin, g.xMax, g.yMax = min(xs), min(ys), max(xs), max(ys)
    font.save(out_path)
    return raw, old, open(out_path, 'rb').read()


def render_pane(raw, cp, weight=425, pixels=200):
    from letterbench import fontio
    _, pane = fontio.raster_proof(raw, cp, weight, pixels)
    return pane  # PIL L image


def main():
    rows = []
    summary = {}
    contact = []
    for label, path, glyph, idx, cps, relation in CASES:
        mut_path = os.path.join(MUT_DIR, f'mut-{label}.ttf')
        base_raw, old_xy, mut_raw = mutate_bytes(path, glyph, idx, DX, DY, mut_path)
        base_font = TTFont(BytesIO(base_raw), recalcBBoxes=False)
        mut_font = TTFont(BytesIO(mut_raw), recalcBBoxes=False)
        case_rows = []
        frame_verdicts = []
        for cp in cps:
            bu = ink_frame_units(base_font, cp)
            mu = ink_frame_units(mut_font, cp)
            assert len(bu) == len(mu), (label, cp, len(bu), len(mu))
            # render evidence for the required chars
            for tag, raw in (('base', base_raw), ('mut', mut_raw)):
                pane = render_pane(raw, cp)
                pane.save(os.path.join(MUT_DIR, f'{label}-U+{cp:04X}-{tag}.png'))
            pb = np.asarray(render_pane(base_raw, cp), dtype=np.int16)
            pm = np.asarray(render_pane(mut_raw, cp), dtype=np.int16)
            raster_diff = int(np.count_nonzero(np.abs(pb - pm) > 24)) if pb.shape == pm.shape else None
            # diff overlay
            if pb.shape == pm.shape:
                arr = np.full((pb.shape[0], pb.shape[1], 3), 250, dtype=np.uint8)
                a, b = pb >= 180, pm >= 180
                arr[a & ~b] = (225, 108, 64)
                arr[b & ~a] = (39, 134, 203)
                arr[a & b] = (37, 72, 48)
                Image.fromarray(arr).save(os.path.join(MUT_DIR, f'{label}-U+{cp:04X}-diff.png'))
            for ub, um in zip(bu, mu):
                pb_pts = unit_points(ub)
                pm_pts = unit_points(um)
                changed = 0
                max_dx = max_dy = 0
                for (x1, y1), (x2, y2) in zip(pb_pts, pm_pts):
                    ddx, ddy = x2 - x1, y2 - y1
                    if abs(ddx) > 1e-6 or abs(ddy) > 1e-6:
                        changed += 1
                        max_dx = max(max_dx, abs(ddx))
                        max_dy = max(max_dy, abs(ddy))
                follows = changed > 0
                placement = ub['placement']
                chain_desc = ' <- '.join(
                    [ub['top_glyph']] + [f"{s['parent']}#{s['component_index']}->{s['child']}@({s['tx']},{s['ty']})"
                                         for s in ub['chain']] + [ub['leaf_glyph']])
                row = {
                    'case': label, 'relation': relation,
                    'mutated_glyph': glyph, 'mutated_point_index': idx,
                    'mutated_point_old_xy': f'{old_xy[0]},{old_xy[1]}',
                    'mutation_delta': f'+{DX},+{DY}',
                    'codepoint': 'U+%04X' % cp,
                    'ink_frame_ordinal': ub['ordinal_in_char'],
                    'top_glyph': ub['top_glyph'], 'leaf_source': ub['leaf_glyph'],
                    'placement_xy': f'{placement[0]},{placement[1]}',
                    'dependency_path': chain_desc,
                    'changed_points_in_frame': changed,
                    'max_dx': max_dx, 'max_dy': max_dy,
                    'follows_mutation': follows,
                    'raster_diff_pixels': raster_diff,
                }
                rows.append(row)
                case_rows.append(row)
                frame_verdicts.append(f"U+{cp:04X} frame{ub['ordinal_in_char']} via {ub['leaf_glyph']} "
                                      f"{'FOLLOWS' if follows else 'NO-FOLLOW'} ({changed} pts)")
        n_follow = sum(1 for r in case_rows if r['follows_mutation'])
        n_total = len(case_rows)
        summary[label] = {
            'font': path, 'mutated': f'{glyph}[{idx}]={old_xy}', 'delta': (DX, DY),
            'frames_checked': n_total, 'frames_following': n_follow,
            'all_required_frames_follow': n_follow == n_total,
            'verdicts': frame_verdicts,
            'mutated_copy_sha256': sha256_bytes(mut_raw),
            'mutated_copy_path': mut_path,
        }
        print('=' * 100)
        print(label, '->', f'{n_follow}/{n_total} ink frames follow')
        for v in frame_verdicts:
            print('   ', v)

    csv_path = os.path.join(OUT_DIR, 'mutation-propagation.csv')
    with open(csv_path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(OUT_DIR, 'mutation-proof.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print('\nwrote', csv_path)
    print('wrote', os.path.join(OUT_DIR, 'mutation-proof.json'))


if __name__ == '__main__':
    main()

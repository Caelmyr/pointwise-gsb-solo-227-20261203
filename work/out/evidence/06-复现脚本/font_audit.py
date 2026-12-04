#!/usr/bin/env python3
"""Shared audit engine for the factory-13 / machine-*.ttf label-order task.

All analysis is read-only against the input fonts. Mutation tests operate on
in-memory copies / temp bytes only; the preserved originals are never written.
"""
import sys, os, json, hashlib, struct
from io import BytesIO

sys.path.insert(0, '/workspace/work/pylibs')

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

INPUT_DIR = '/workspace/data/subset-native-inputs'
OUT_DIR = '/workspace/work/out'
FONT_FILES = ['factory-13.ttf', 'machine-41.ttf', 'machine-46.ttf', 'machine-51.ttf',
              'machine-54.ttf', 'machine-61.ttf', 'machine-66.ttf']
WEIGHTS = [100, 425, 1000]
E101, E102, E103, E104, E105 = 0xE101, 0xE102, 0xE103, 0xE104, 0xE105
APPROVED = {E101: 'U+E101', E102: 'U+E102', E103: 'U+E103', E104: 'U+E104'}
REQUIRED = {E103: 'U+E103', E104: 'U+E104'}
LICENSED_EXTRA = {E101: 'U+E101', E102: 'U+E102'}
BUDGET_SLOTS = 5


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def load_font(raw=None, path=None):
    if path is not None:
        return TTFont(path, recalcBBoxes=False, recalcTimestamp=False)
    return TTFont(BytesIO(raw), recalcBBoxes=False, recalcTimestamp=False)


def instanced(raw, weight):
    font = TTFont(BytesIO(raw), recalcBBoxes=False, recalcTimestamp=False)
    instantiateVariableFont(font, {'wght': float(weight)}, inplace=True)
    return font


def signed_area(ring):
    """Shoelace area; y-up design coordinates. Positive == CCW in font space."""
    total = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total / 2.0


def contour_rings(glyph):
    """Return absolute contour rings for a SIMPLE glyph with per-point flags."""
    coords = [(int(x), int(y)) for x, y in glyph.coordinates]
    flags = [int(f) for f in glyph.flags]
    ends = list(glyph.endPtsOfContours)
    rings = []
    start = 0
    for end in ends:
        idx = list(range(start, end + 1))
        pts = [coords[i] for i in idx]
        on = [bool(flags[i] & 0x01) for i in idx]
        overlap_starts = [i for i in idx if flags[i] & 0x40]
        area = signed_area(pts)
        rings.append({
            'points': pts,
            'on_curve': on,
            'n_points': len(idx),
            'signed_area': round(area, 3),
            'orientation': 'CCW_positive' if area > 0 else 'CW_negative' if area < 0 else 'zero',
            'overlap_flag_points': [[coords[i][0], coords[i][1]] for i in overlap_starts],
        })
        start = end + 1
    return rings


def component_edges(font):
    """Direct component references of every composite glyph."""
    glyf = font['glyf']
    edges = {}
    for name in font.getGlyphOrder():
        g = glyf[name]
        if g.isComposite():
            rows = []
            for i, c in enumerate(g.components):
                child, mat = c.getComponentInfo()
                rows.append({
                    'index': i,
                    'child': child,
                    'matrix': [round(float(v), 6) for v in mat],
                    'tx': int(round(mat[4])), 'ty': int(round(mat[5])),
                    'persistent_flags': int(getattr(c, 'flags', 0)),
                })
            edges[name] = rows
    return edges


def compose(mat, other):
    """Compose affine matrices (xx,xy,yx,yy,dx,dy) fontTools convention."""
    a, b, c, d, e, f = mat
    a2, b2, c2, d2, e2, f2 = other
    return (a * a2 + c * b2,
            b * a2 + d * b2,
            a * c2 + c * d2,
            b * c2 + d * d2,
            a * e2 + c * f2 + e,
            b * e2 + d * f2 + f)


def apply_mat(mat, p):
    a, b, c, d, e, f = mat
    x, y = p
    return (a * x + c * y + e, b * x + d * y + f)


def expand_frames(font, codepoint=None, glyph_name=None):
    """Expand a mapped glyph (or named glyph) into attributed leaf ink frames.

    Each returned frame is one actual source simple-glyph box placement reached
    through the component graph, with transformed contour rings.
    """
    cmap = font.getBestCmap()
    if glyph_name is None:
        glyph_name = cmap[codepoint]
        cp = codepoint
    else:
        cp = next((cp for cp, gn in cmap.items() if gn == glyph_name), None)
    glyf = font['glyf']
    frames = []

    def walk(name, mat, chain, top, cp):
        g = glyf[name]
        if g.isComposite():
            for i, c in enumerate(g.components):
                child, m = c.getComponentInfo()
                cm = (float(m[0]), float(m[1]), float(m[2]), float(m[3]),
                      float(m[4]), float(m[5]))
                newmat = compose(mat, cm)
                step = {'parent': name, 'component_index': i, 'child': child,
                        'tx': int(round(m[4])), 'ty': int(round(m[5]))}
                walk(child, newmat, chain + [step], top, cp)
        else:
            rings = contour_rings(g)
            trings = []
            for r in rings:
                tpts = [[round(v, 3) for v in apply_mat(mat, p)] for p in r['points']]
                area = signed_area([(p[0], p[1]) for p in tpts])
                trings.append({
                    'points': tpts,
                    'on_curve': r['on_curve'],
                    'n_points': r['n_points'],
                    'signed_area': round(area, 3),
                    'orientation': 'CCW_positive' if area > 0 else 'CW_negative' if area < 0 else 'zero',
                })
            aw, lsb = font['hmtx'][name]
            frames.append({
                'codepoint': cp,
                'char': ('U+%04X' % cp) if cp is not None else None,
                'top_glyph': top,
                'leaf_glyph': name,
                'chain': chain,
                'placement': [chain[-1]['tx'], chain[-1]['ty']] if chain else [0, 0],
                'n_rings': len(trings),
                'rings': trings,
                'leaf_advance': int(aw),
                'leaf_lsb': int(lsb),
            })

    walk(glyph_name, (1, 0, 0, 1, 0, 0), [], glyph_name, cp)
    return frames


def frame_geometry_key(frame):
    """Compact comparable geometry of a frame (rings of rounded points + flags)."""
    return [[(p[0], p[1], 1 if on else 0) for p, on in zip(r['points'], r['on_curve'])]
            for r in frame['rings']]


def cmap_report(font):
    tables = []
    union = {}
    for t in font['cmap'].tables:
        mp = {int(k): v for k, v in t.cmap.items()}
        tables.append({
            'format': t.format, 'platformID': t.platformID, 'platEncID': t.platEncID,
            'language': t.language, 'nmap': len(mp),
            'map': {('U+%04X' % k): v for k, v in sorted(mp.items())},
        })
        for k, v in mp.items():
            union.setdefault(k, set()).add(v)
    union_out = {('U+%04X' % k): sorted(v) for k, v in sorted(union.items())}
    return tables, union_out


def dependency_accounting(font):
    order = font.getGlyphOrder()
    cmap = font.getBestCmap()
    edges = component_edges(font)
    # direct cmap targets
    targets = set(cmap.values())
    # transitive component closure from every cmap target
    reachable = set()
    stack = list(targets)
    while stack:
        name = stack.pop()
        if name in reachable:
            continue
        reachable.add(name)
        for row in edges.get(name, []):
            if row['child'] not in reachable:
                stack.append(row['child'])
    rows = []
    for i, name in enumerate(order):
        g = font['glyf'][name]
        mapped = [('U+%04X' % cp) for cp, gn in cmap.items() if gn == name]
        rows.append({
            'slot': i, 'glyph': name,
            'kind': 'composite' if g.isComposite() else ('simple' if g.numberOfContours > 0 else 'empty'),
            'numberOfContours': g.numberOfContours,
            'mapped_codepoints': mapped,
            'component_edges': [r['child'] for r in edges.get(name, [])],
            'reachable_from_cmap': name in reachable,
            'is_notdef': name == '.notdef',
        })
    return {'num_glyphs': len(order), 'maxp_numGlyphs': font['maxp'].numGlyphs,
            'order': order, 'rows': rows,
            'cmap_targets': sorted(targets),
            'component_closure': sorted(reachable - targets),
            'all_slots_counted': len(order) <= BUDGET_SLOTS}


def fvar_report(font):
    if 'fvar' not in font:
        return None
    fvar = font['fvar']
    return {'axes': [{'tag': a.axisTag, 'min': a.minValue, 'default': a.defaultValue, 'max': a.maxValue}
                     for a in fvar.axes],
            'instances': [dict(i.coordinates) for i in fvar.instances]}


def gvar_report(font):
    if 'gvar' not in font:
        return {}
    out = {}
    for name, vars_ in font['gvar'].variations.items():
        out[name] = []
        for v in vars_:
            axes = {}
            for tag, region in getattr(v, 'axes', {}).items():
                try:
                    axes[tag] = [float(x) for x in region]
                except TypeError:
                    axes[tag] = str(region)
            out[name].append({'axes': axes,
                              'n_deltas': len(getattr(v, 'coordinates', []) or [])})
    return out


def weight_audit(raw):
    """For every mapped codepoint, expand at 100/425/1000 and compare to w=100."""
    base_font = load_font(raw=raw)
    cmap = base_font.getBestCmap()
    result = []
    base_frames = {cp: expand_frames(base_font, codepoint=cp) for cp in cmap}
    for w in WEIGHTS:
        f = instanced(raw, w) if w != 100 else load_font(raw=raw)
        for cp in sorted(cmap):
            frames = expand_frames(f, codepoint=cp)
            max_delta = 0.0
            n_points = 0
            for bf, cf in zip(base_frames[cp], frames):
                for br, cr in zip(bf['rings'], cf['rings']):
                    for bp, cpnt in zip(br['points'], cr['points']):
                        n_points += 1
                        max_delta = max(max_delta, abs(cpnt[0] - bp[0]), abs(cpnt[1] - bp[1]))
            aw = f['hmtx'][cmap[cp]][0]
            result.append({'codepoint': cp, 'char': 'U+%04X' % cp, 'weight': w,
                           'advance': int(aw), 'n_frames': len(frames),
                           'n_rings_total': sum(fr['n_rings'] for fr in frames),
                           'max_coord_delta_vs_100': round(max_delta, 4),
                           'frame_leaves': [fr['leaf_glyph'] for fr in frames]})
    return result


def audit_file(path):
    raw = open(path, 'rb').read()
    font = load_font(path=path)
    cmap_tables, union = cmap_report(font)
    acc = dependency_accounting(font)
    info = {
        'file': os.path.basename(path),
        'path': path,
        'sha256': sha256_bytes(raw),
        'bytes': len(raw),
        'tables': sorted(font.keys()),
        'unitsPerEm': font['head'].unitsPerEm,
        'indexToLocFormat': font['head'].indexToLocFormat,
        'numberOfHMetrics': font['hhea'].numberOfHMetrics,
        'fvar': fvar_report(font),
        'gvar': gvar_report(font),
        'cmap_tables': cmap_tables,
        'cmap_union': union,
        'accounting': acc,
        'glyphs': {},
    }
    glyf = font['glyf']
    for name in font.getGlyphOrder():
        g = glyf[name]
        rec = {'advance': int(font['hmtx'][name][0]), 'lsb': int(font['hmtx'][name][1])}
        if g.isComposite():
            rec['kind'] = 'composite'
            rec['components'] = component_edges(font).get(name, [])
            rec['bbox'] = [int(g.xMin), int(g.yMin), int(g.xMax), int(g.yMax)]
        else:
            rings = contour_rings(g) if g.numberOfContours > 0 else []
            rec['kind'] = 'simple' if g.numberOfContours > 0 else 'empty'
            rec['numberOfContours'] = g.numberOfContours
            rec['n_points'] = sum(r['n_points'] for r in rings)
            rec['all_on_curve'] = all(all(r['on_curve']) for r in rings)
            rec['rings'] = rings
            rec['bbox'] = [int(g.xMin), int(g.yMin), int(g.xMax), int(g.yMax)] if g.numberOfContours > 0 else None
        info['glyphs'][name] = rec
    font.close()
    info['weight_audit'] = weight_audit(raw)
    return info


if __name__ == '__main__':
    os.makedirs(OUT_DIR, exist_ok=True)
    reports = {}
    for fn in FONT_FILES:
        p = os.path.join(INPUT_DIR, fn)
        if os.path.exists(p):
            print('auditing', fn, flush=True)
            reports[fn] = audit_file(p)
    with open(os.path.join(OUT_DIR, 'audit.json'), 'w', encoding='utf-8') as f:
        json.dump(reports, f, ensure_ascii=False, indent=1)
    print('wrote', os.path.join(OUT_DIR, 'audit.json'))

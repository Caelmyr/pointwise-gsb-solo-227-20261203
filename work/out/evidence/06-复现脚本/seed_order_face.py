#!/usr/bin/env python3
"""Seed the first label-machine order into a LetterBench workbench project.

Uses the app's own Workbench storage layer (same primitive as demo.seed) to
retain the externally built, verified common-edit TTF as a retained face.
The project is created through the ordinary POST /api/projects entry; this
script only inserts the retained face row and its signing manifest.
"""
import sys, os, json, uuid

sys.path.insert(0, '/workspace/work/pylibs')
sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, '/workspace')

from letterbench.store import Workbench
from letterbench.template import canonical, digest
from letterbench.values import now_iso

DATA = os.environ.get('LETTERBENCH_DATA', '/workspace/.data')
OUT = '/workspace/work/out'
A_PATH = os.path.join(OUT, 'fonts', 'factory13-order-common-edit-E101-E103-E104.ttf')
B_PATH = os.path.join(OUT, 'fonts', 'factory13-order-more-codes-E101-E102-E103-E104-baked.ttf')
FACTORY = '/workspace/data/subset-native-inputs/factory-13.ttf'
CARD = '/workspace/data/subset-native-inputs/工卡.md'


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding='utf-8'))
    except FileNotFoundError:
        return default


def main():
    project_id = sys.argv[1]
    store = Workbench(DATA)
    project = store.case(project_id)  # raises Missing if unknown
    a_raw = open(A_PATH, 'rb').read()
    b_raw = open(B_PATH, 'rb').read()
    f_raw = open(FACTORY, 'rb').read()
    card_raw = open(CARD, 'rb').read()
    vbuild = load_json(os.path.join(OUT, 'verify-build.json'), {})
    mut = load_json(os.path.join(OUT, 'mutation-proof.json'), {})
    manifest = load_json(os.path.join(OUT, 'build-manifest.json'), {})

    font_key = store.stash(a_raw)
    a_sha = digest(a_raw)
    assert a_sha == font_key

    def sha(b):
        return digest(b)

    doc = {
        'schema': 'letterbench.label-order-signing.v1',
        'kind': 'label-machine-first-order',
        'family': 'LetterBench Teaching Shapes',
        'title': '标牌机首单 factory-13 保共同编辑 A（U+E101/E103/E104，5 槽）',
        'axis': {'tag': 'wght', 'min': 100, 'default': 100, 'max': 1000,
                 'sample_weights': [100, 425, 1000]},
        'adoption': 'common-edit-A',
        'adoption_reason': 'Same 5-slot piece keeps the live shared source frame for both '
                           'required chars U+E103 (two frames) and U+E104 (three frames) '
                           'and also carries licensed U+E101 with its three recognition marks.',
        'remaining_codes': [
            {'codepoint': 57601, 'char': 'U+E101', 'glyph': 'frame', 'role': 'licensed extra: original 5-contour print incl. 3 recognition points', 'advance': 1000},
            {'codepoint': 57603, 'char': 'U+E103', 'glyph': 'signA', 'role': 'required two-frame print', 'advance': 2680},
            {'codepoint': 57604, 'char': 'U+E104', 'glyph': 'signB', 'role': 'required three-frame print', 'advance': 2680},
        ],
        # The Font proof UI / delivery ZIP iterate doc.glyphs; each mapped row
        # carries masters=[] because this order is a native TTF subset rather
        # than a scan-driven compile. Full slot inventory below.
        'glyphs': [
            {'name': 'frame', 'codepoint': 57601, 'advance': 1000, 'masters': []},
            {'name': 'signA', 'codepoint': 57603, 'advance': 2680, 'masters': []},
            {'name': 'signB', 'codepoint': 57604, 'advance': 2680, 'masters': []},
        ],
        'slot_budget': 5,
        'slot_used': 5,
        'slot_inventory': [
            {'slot': 0, 'glyph': '.notdef', 'type': 'simple', 'counts_as_slot': True,
             'role': 'original .notdef fallback, 3 closed loops/9 on-curve points, advance 1000/lsb 260, byte-identical to factory'},
            {'slot': 1, 'glyph': 'frame', 'type': 'simple', 'mapped': 'U+E101',
             'role': 'E101 licensed print: shared box loops + three real recognition triangles', 'advance': 1000},
            {'slot': 2, 'glyph': 'shopSharedFrame', 'type': 'simple', 'mapped': None,
             'role': 'THE single editable entity frame: 2 expanded closed loops (inner CCW + outer CW), 16 on-curve points, overlap flag 0x40 at inner start; point[0]=(305,503)', 'advance': 1000},
            {'slot': 3, 'glyph': 'signA', 'type': 'composite', 'mapped': 'U+E103',
             'components': ['shopSharedFrame @(0,0)', 'shopSharedFrame @(740,0)'], 'advance': 2680},
            {'slot': 4, 'glyph': 'signB', 'type': 'composite', 'mapped': 'U+E104',
             'components': ['shopSharedFrame @(10,0)', 'shopSharedFrame @(920,0)', 'shopSharedFrame @(1840,0)'], 'advance': 2680},
        ],
        'cmap_tables': [
            {'platformID': 0, 'platEncID': 3, 'format': 4, 'maps': {'U+E101': 'frame', 'U+E103': 'signA', 'U+E104': 'signB'}},
            {'platformID': 3, 'platEncID': 1, 'format': 4, 'maps': {'U+E101': 'frame', 'U+E103': 'signA', 'U+E104': 'signB'}},
        ],
        'removed_codes': [
            {'codepoint': 57602, 'char': 'U+E102', 'glyph': 'stairs', 'why': 'licensed ladder pattern with wght gvar delta; faithful inclusion needs a 6th slot (factory has 6) or baking that breaks sharing; traded away in adoption A',
             'kept_in_alternative_B': B_PATH, 'alternative_B_sha256': sha(b_raw)},
            {'codepoint': 57605, 'char': 'U+E105', 'glyph': 'shopSharedFrame', 'why': 'unapproved old frame alias mapped to the shared source; removed from every cmap subtable; the glyph itself survives only as the component source and is not typeable'},
        ],
        'original_binding': {
            'workcard': {'path': CARD, 'sha256': sha(card_raw), 'bytes': len(card_raw)},
            'factory_ttf': {'path': FACTORY, 'sha256': sha(f_raw), 'bytes': len(f_raw)},
            'preserved_unchanged': True,
        },
        'delivered_file': {'path': A_PATH, 'sha256': a_sha, 'bytes': len(a_raw)},
        'verification': {
            'build_checks_total': vbuild.get('checks') and len(vbuild['checks']),
            'build_checks_pass': sum(1 for c in vbuild.get('checks', []) if c['pass']),
            'build_all_pass': vbuild.get('all_pass'),
            'common_edit_mutation': {
                'mutation': 'shopSharedFrame.point[0] (305,503) -> (345,503) on a throwaway copy',
                'frames_following': mut.get('A-adopted-common-edit', {}).get('frames_following'),
                'frames_checked': mut.get('A-adopted-common-edit', {}).get('frames_checked'),
                'all_required_frames_follow': mut.get('A-adopted-common-edit', {}).get('all_required_frames_follow'),
            },
            'return_audit_machine61': mut.get('machine-61-good-return', {}).get('all_required_frames_follow'),
            'return_audit_machine66_edit_frame': mut.get('machine-66-broken-on-frame', {}).get('verdicts'),
            'artifacts': {
                'audit_json': '/workspace/work/out/audit.json',
                'verify_build_json': '/workspace/work/out/verify-build.json',
                'mutation_csv': '/workspace/work/out/mutation-propagation.csv',
                'mutation_json': '/workspace/work/out/mutation-proof.json',
                'report_md': '/workspace/work/out/签收与共修核验报告.md',
            },
        },
    }
    full = canonical(doc)
    doc_sha = digest(full.encode('utf-8'))
    face_id = uuid.uuid4().hex
    stamp = now_iso()
    with store.session(True) as conn:
        conn.execute(
            'INSERT INTO retained (id,project,title,doc,doc_sha,font,stamp) VALUES (?,?,?,?,?,?,?)',
            (face_id, project_id, doc['title'], full, doc_sha, font_key, stamp))
    # round-trip through the app's own reader (verifies doc_sha + blob digest)
    row = store.face(project_id, face_id)
    assert row['font'] == a_sha
    print(json.dumps({'project': project_id, 'face': face_id, 'font_blob_sha256': font_key,
                      'doc_sha256': doc_sha, 'title': doc['title']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

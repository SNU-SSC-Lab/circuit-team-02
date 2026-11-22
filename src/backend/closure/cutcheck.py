"""Two explicit NSPL cross-cut distance probes on flattened rectangular cuts.

Independent geometry precheck, NOT official DRC, LVS, PEX or a full rule deck.
Input is integer nanometres. All cuts, including same-net and PG cuts, are checked.
Do NOT add a same-net exemption: NSPL v1.1 p24 9.VIA1.S and p26 11.VIA2.S
state 0.6 um spacing and prohibit stacking.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
from pathlib import Path
from io_utils import load_json, write_new, sha256

RULES = (('VIA1', 'CONT', '9.VIA1.S', 24), ('VIA2', 'VIA1', '11.VIA2.S', 26))
GAP_NM = 600


def validate(data: dict) -> dict[str, list[dict]]:
    if data.get('schema') != 't2-cut-rectangles-1' or data.get('units') != 'nm':
        raise ValueError('Unqualified rectangle schema/units')
    if data.get('coverage') != 'ALL_HIERARCHY_ALL_CUTS' or data.get('unsupported_shapes') != 0:
        raise ValueError('Incomplete shape/hierarchy coverage')
    digest = data.get('gds_sha256', '')
    if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('Missing/invalid GDS identity')
    if not data.get('top'):
        raise ValueError('Missing top cell')
    by_layer = defaultdict(list)
    ids = set()
    for rec in data.get('rectangles', []):
        if set(rec) != {'id', 'layer', 'bbox_nm'} or rec['id'] in ids:
            raise ValueError('Unknown fields or duplicate shape ID')
        ids.add(rec['id'])
        b = rec['bbox_nm']
        if len(b) != 4 or any(type(v) is not int for v in b) or b[0] >= b[2] or b[1] >= b[3]:
            raise ValueError('Noninteger/degenerate rectangle')
        if rec['layer'] not in ('CONT', 'VIA1', 'VIA2'):
            raise ValueError('Unexpected layer')
        by_layer[rec['layer']].append(rec)
    if any(not by_layer[k] for k in ('CONT', 'VIA1', 'VIA2')):
        raise ValueError('A required cut layer is empty; no vacuous PASS')
    return dict(by_layer)


def pair_distance(a: list[int], b: list[int]) -> tuple[int, int]:
    dx = max(a[0]-b[2], b[0]-a[2], 0)
    dy = max(a[1]-b[3], b[1]-a[3], 0)
    overlap = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return dx*dx + dy*dy, overlap


def find_pairs(left: list[dict], right: list[dict], gap: int = GAP_NM) -> list[dict]:
    if type(gap) is not int or gap <= 0:
        raise ValueError('Invalid gap')
    # Spatial buckets only prune search; final comparison uses exact integer squares.
    bucket = 2000
    index = defaultdict(list)
    for j, row in enumerate(right):
        b = row['bbox_nm']
        for x in range(b[0]//bucket, b[2]//bucket+1):
            for y in range(b[1]//bucket, b[3]//bucket+1):
                index[x, y].append(j)
    result = []
    for a in left:
        b = a['bbox_nm']
        candidates = set()
        for x in range((b[0]-gap)//bucket, (b[2]+gap)//bucket+1):
            for y in range((b[1]-gap)//bucket, (b[3]+gap)//bucket+1):
                candidates.update(index.get((x, y), ()))
        for j in sorted(candidates):
            c = right[j]
            dist2, overlap = pair_distance(b, c['bbox_nm'])
            if dist2 < gap*gap:
                result.append({'a_id': a['id'], 'b_id': c['id'], 'distance_squared_nm2': dist2,
                               'overlap_nm2': overlap, 'a_bbox_nm': b, 'b_bbox_nm': c['bbox_nm']})
    return result


def analyze(data: dict) -> dict:
    layers = validate(data)
    reports = []
    for a, b, rule, page in RULES:
        pairs = find_pairs(layers[a], layers[b])
        reports.append({'rule': rule, 'document_page': page, 'layers': [a, b],
                        'minimum_edge_distance_nm': GAP_NM,
                        'pair_count': len(pairs),
                        'direct_overlap_pairs': sum(p['overlap_nm2'] > 0 for p in pairs),
                        'pairs': pairs})
    return {'schema': 't2-crosscut-precheck-1', 'gds_sha256': data['gds_sha256'], 'top': data['top'],
            'counts': {k: len(v) for k, v in layers.items()}, 'rules': reports,
            'status': 'FINDINGS' if any(r['pair_count'] for r in reports) else 'LIMITED_PRECHECK_CLEAR',
            'scope': 'Exactly two rectangular cross-cut distance checks; NOT full DRC/LVS/PEX or foundry approval.'}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--rectangles', type=Path, required=True)
    ap.add_argument('--gds', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    data = load_json(args.rectangles)
    if data.get('gds_sha256') != sha256(args.gds):
        raise ValueError('Rectangle file is not bound to this GDS')
    result = analyze(data)
    result['rectangles_sha256'] = sha256(args.rectangles)
    write_new(args.out, result)
    print(result['status'])
    return 1 if result['status'] == 'FINDINGS' else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print('INCOMPLETE_EVIDENCE:', exc)
        raise SystemExit(2)

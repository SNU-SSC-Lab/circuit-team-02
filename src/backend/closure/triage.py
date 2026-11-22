"""Parse ALL TritonRoute markers; preserve duplicates and original source identity.

Not foundry DRC. An empty report is meaningful only with the independently obtained
expected router count (required CLI argument) and final DB identity.
"""
from __future__ import annotations
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from io_utils import sha256, write_new, nonnegative_int


def parse_markers(text: str, expected_total: int) -> list[dict]:
    nonnegative_int(expected_total, 'expected_total')
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) % 3:
        raise ValueError('Truncated or unfamiliar marker format')
    records = []
    bbox_re = re.compile(r'bbox\s*=\s*\(([^,]+),\s*([^\)]+)\)\s*-\s*'
                         r'\(([^,]+),\s*([^\)]+)\)\s+on Layer\s+(\S+)$')
    for offset in range(0, len(lines), 3):
        a, b, c = lines[offset:offset+3]
        if not a.startswith('violation type:') or not b.startswith('srcs:'):
            raise ValueError('Unknown marker header')
        kind = a.partition(':')[2].strip()
        if not kind:
            raise ValueError('Empty marker type')
        sources = []
        for token in b.partition(':')[2].split():
            if ':' not in token:
                raise ValueError('Unknown marker source ' + token)
            source_type, name = token.split(':', 1)
            if source_type not in ('net', 'inst', 'pin', 'bterm') or not name:
                raise ValueError('Unknown/empty marker source ' + token)
            sources.append({'type': source_type, 'name': name})
        if not sources:
            raise ValueError('No marker sources')
        match = bbox_re.fullmatch(c)
        if not match:
            raise ValueError('Unknown marker bbox')
        values = [Decimal(x.strip()) for x in match.groups()[:4]]
        if not all(x.is_finite() for x in values) or values[0] > values[2] or values[1] > values[3]:
            raise ValueError('Invalid marker bbox')
        records.append({'id': len(records), 'type': kind, 'layer': match.group(5),
                        'bbox_um': [float(x) for x in values], 'sources': sources})
    if len(records) != expected_total:
        raise ValueError(f'Router/report count mismatch: {expected_total} != {len(records)}')
    return records


def parse_components(def_text: str) -> dict[str, str]:
    sections = re.findall(r'(?ms)^COMPONENTS\s+(\d+)\s*;(.*?)^END COMPONENTS\s*$', def_text)
    if len(sections) != 1:
        raise ValueError('Need one complete DEF COMPONENTS section')
    n, body = sections[0]
    result = {}
    for entry in body.split(';'):
        if not entry.strip():
            continue
        match = re.match(r'^\s*-\s+(\S+)\s+(\S+)\s', entry)
        if not match or match.group(1) in result:
            raise ValueError('Unknown/duplicate DEF component')
        result[match.group(1)] = match.group(2)
    if len(result) != int(n):
        raise ValueError('DEF component count mismatch')
    return result


def summarize(records: list[dict], components: dict[str, str]) -> dict:
    types, layers, masters, net_pairs = Counter(), Counter(), Counter(), Counter()
    unresolved = set()
    short_net_net = short_net_inst = 0
    for marker in records:
        types[marker['type']] += 1
        layers[marker['layer']] += 1
        nets = sorted({s['name'] for s in marker['sources'] if s['type'] == 'net'})
        insts = [s['name'] for s in marker['sources'] if s['type'] == 'inst']
        for inst in insts:
            if inst not in components:
                unresolved.add(inst)
            else:
                masters[components[inst]] += 1
        if marker['type'] == 'Short':
            if len(nets) >= 2:
                short_net_net += 1
                net_pairs[' | '.join(nets)] += 1
            if nets and insts:
                short_net_inst += 1
    return {'total': len(records), 'types': dict(types), 'layers': dict(layers),
            'instance_reference_occurrences_by_master': dict(masters),
            'unresolved_instances': sorted(unresolved),
            'short_net_net_markers': short_net_net, 'short_net_inst_markers': short_net_inst,
            'short_net_pairs': dict(net_pairs),
            'count_note': 'Raw marker counts; repeated boxes retained. Master values count references, not cells.'}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--report', type=Path, required=True)
    ap.add_argument('--def', dest='def_file', type=Path, required=True)
    ap.add_argument('--odb', type=Path, required=True)
    ap.add_argument('--expected-total', type=int, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    records = parse_markers(args.report.read_text(encoding='utf-8'), args.expected_total)
    result = {'schema': 't2-marker-triage-1',
              'sources': {k: sha256(p) for k, p in [('report', args.report), ('def', args.def_file), ('odb', args.odb)]},
              'summary': summarize(records, parse_components(args.def_file.read_text(encoding='utf-8'))),
              'records': records, 'scope': 'Router internal evidence, not official DRC/LVS/PEX'}
    if result['summary']['unresolved_instances']:
        raise ValueError('Marker instances not present in associated DEF')
    write_new(args.out, result)
    print('MARKERS_PRESENT' if records else 'NO_ROUTER_MARKERS_IN_BOUND_REPORT')
    return 1 if records else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, InvalidOperation) as exc:
        print('INCOMPLETE_EVIDENCE:', exc)
        raise SystemExit(2)

"""Inventory stored GDS text and reference hierarchy without extracting devices.

Reports direct labels separately from leaf-cell labels. Optional source-net contract
checks label presence only. It cannot prove that a label lands on the intended
metal; a qualified independent geometry witness remains required. No edits made.
"""
from __future__ import annotations
import argparse
import hashlib
import struct
import sys
from collections import Counter
from pathlib import Path
from common import load_json, sha256, write_new


def inspect(path: Path, top: str, required_nets: list[str] | None = None) -> dict:
    data = path.read_bytes()
    if len(data) > 512*1024*1024:
        raise ValueError('GDS inventory limit exceeded')
    pos = 0
    cells: dict[str, dict] = {}
    current = None
    element = None
    record_count = 0
    ended = False
    while pos < len(data):
        if ended or pos + 4 > len(data):
            raise ValueError('Trailing/truncated GDS')
        size, kind, dtype = struct.unpack('>HBB', data[pos:pos+4])
        if size < 4 or size % 2 or pos + size > len(data):
            raise ValueError('Invalid GDS record size')
        payload = data[pos+4:pos+size]
        pos += size
        record_count += 1
        def text():
            return payload.rstrip(b'\x00').decode('ascii')
        if kind == 0x05:  # BGNSTR
            if current is not None:
                raise ValueError('Nested structure')
            current = {'labels': [], 'refs': [], 'elements': Counter()}
        elif kind == 0x06:  # STRNAME
            if current is None or 'name' in current:
                raise ValueError('Bad structure name')
            name = text()
            if not name or name in cells:
                raise ValueError('Empty/duplicate structure')
            current['name'] = name
            cells[name] = current
        elif kind == 0x07:  # ENDSTR
            if current is None or 'name' not in current or element is not None:
                raise ValueError('Unterminated structure or element')
            current = None
        elif kind in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x15, 0x2D):
            if current is None or element is not None:
                raise ValueError('Element outside structure/nested')
            element = {'kind': kind}
            current['elements'][str(kind)] += 1
        elif kind == 0x11:  # ENDEL
            if element is None or current is None:
                raise ValueError('Orphan ENDEL')
            if element['kind'] in (0x0A, 0x0B):
                if 'sname' not in element:
                    raise ValueError('Reference missing name')
                current['refs'].append(element['sname'])
            elif element['kind'] == 0x0C:
                if not all(k in element for k in ('layer', 'texttype', 'string', 'xy')) or len(element['xy']) != 2:
                    raise ValueError('Incomplete text record')
                current['labels'].append({k: element[k] for k in ('layer', 'texttype', 'string', 'xy')})
            element = None
        elif kind == 0x04:  # ENDLIB
            if current is not None or element is not None or payload:
                raise ValueError('Invalid ENDLIB')
            ended = True
        elif element is not None:
            if kind in (0x0D, 0x16):
                if len(payload) != 2:
                    raise ValueError('Bad layer/texttype')
                element['layer' if kind == 0x0D else 'texttype'] = struct.unpack('>h', payload)[0]
            elif kind == 0x12:
                element['sname'] = text()
            elif kind == 0x19:
                element['string'] = text()
            elif kind == 0x10:
                if not payload or len(payload) % 8:
                    raise ValueError('Bad XY record')
                element['xy'] = list(struct.unpack('>'+'i'*(len(payload)//4), payload))
    if not ended or top not in cells:
        raise ValueError('Missing ENDLIB or requested top')
    referenced = {x for c in cells.values() for x in c['refs']}
    if referenced - cells.keys():
        raise ValueError('Missing referenced cells: ' + str(sorted(referenced-cells.keys())))
    roots = sorted(cells.keys()-referenced)
    if top not in roots:
        raise ValueError('Requested cell is not a top root')
    active, visited = set(), set()
    def walk(n):
        if n in active:
            raise ValueError('Recursive hierarchy')
        if n in visited:
            return
        active.add(n)
        for child in cells[n]['refs']:
            walk(child)
        active.remove(n); visited.add(n)
    walk(top)
    labels = cells[top]['labels']
    names = {l['string'] for l in labels}
    if required_nets is not None and (not required_nets or any(not isinstance(n,str) or not n for n in required_nets)
                                     or len(set(required_nets)) != len(required_nets)):
        raise ValueError('Expected nets must be distinct and nonempty')
    missing = sorted(set(required_nets or []) - names)
    return {
        'schema': 't2-gds-port-inventory-1', 'gds_sha256': hashlib.sha256(data).hexdigest(),
        'top': top, 'top_roots': roots, 'records': record_count,
        'top_direct_labels': labels,
        'reachable_cells': len(visited),
        'labels_by_cell': {n: cells[n]['labels'] for n in sorted(visited) if cells[n]['labels']},
        'direct_children': dict(Counter(cells[top]['refs'])),
        'expected_nets_missing_direct_top_label': missing,
        'status': 'LABEL_NAMES_PRESENT_ONLY' if required_nets and not missing else
                  'MISSING_DIRECT_LABELS' if missing else 'INVENTORY_ONLY',
        'scope': 'Stored TEXT names and reference hierarchy only, not physical label attachment, electrical port equivalence, approved alternative port map, LVS or fabrication readiness.',
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--gds', type=Path, required=True)
    p.add_argument('--top', required=True)
    p.add_argument('--net-contract', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    nets = None
    if a.net_contract:
        obj = load_json(a.net_contract)
        if obj.get('schema') != 't2-electrical-port-contract-1':
            raise ValueError('Wrong port contract schema')
        nets = obj['electrical_nets']
    result = inspect(a.gds, a.top, nets)
    if a.net_contract:
        result['contract_sha256'] = sha256(a.net_contract)
    write_new(a.out, result)
    return 1 if result['expected_nets_missing_direct_top_label'] else 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OSError, struct.error) as exc:
        print('GDS_INVENTORY_ERROR: ' + str(exc), file=sys.stderr)
        sys.exit(2)

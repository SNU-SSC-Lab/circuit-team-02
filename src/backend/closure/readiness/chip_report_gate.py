"""Strict gate for the existing chip geometry reports, not DRC/LVS/PEX.

Checks BOTH package-only and assembled-chip results, all reported cut/grid/source
findings, negative controls, and target hashes. A clear result only means that the
reported implementation checks passed. Source/model/timing/approvals are separate.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path
from common import integer, load_json, sha256, write_new

HASH = re.compile(r'[0-9a-f]{64}\Z')
GRAPH_FINDINGS = {
    'opens': dict, 'shorts': list, 'unhit_or_ambiguous': list,
    'via_center_without_exactly_one_landing': dict,
}
SIGNALS = {'CLK', 'RST_N', 'IN_VALID', 'IN_READY', 'OUT_VALID',
           *(f'IN[{k}]' for k in range(4)), *(f'OUT[{k}]' for k in range(4))}
INTERFACE_FINDINGS = {
    'unhit_original_probes': list, 'unexpected_direct_new_to_original_owner': list,
    'proximity_to_other_original_islands': list,
    'spacing_between_new_different_net_shapes': list,
}


def empty_field(data: dict, key: str, cls: type, prefix: str, findings: list[str]) -> None:
    value = data.get(key)
    if not isinstance(value, cls):
        raise ValueError(f'Missing/wrong-type {prefix}.{key}')
    if value:
        findings.append(f'{prefix}.{key}')


def assess(report: dict, interface: dict, *, gds_hash: str,
           expected_masters: set[str], top: str = 'v_match4_top') -> dict:
    if not HASH.fullmatch(gds_hash):
        raise ValueError('Bad GDS SHA-256')
    findings: list[str] = []
    for data, label in ((report, 'chip'), (interface, 'interface')):
        if data.get('chip_sha256') != gds_hash:
            raise ValueError(f'{label} report belongs to another GDS')
    if report.get('single_top') != top or report.get('dbu_um') != 0.001:
        raise ValueError('Unexpected top/units')
    bounds = report.get('chip_bounds')
    if (not isinstance(bounds, list) or len(bounds) != 4 or
            any(type(x) is not int for x in bounds) or
            bounds[0] >= bounds[2] or bounds[1] >= bounds[3]):
        raise ValueError('Invalid chip bounds')
    if integer(report.get('bond_centres_verified'), 'bond count') != 28:
        findings.append('BOND_COUNT')
    reg = report.get('registration', {})
    for key in ('original_outline_xor_area', 'all_28_original_pad_openings_xor_area'):
        if integer(reg.get(key), key):
            findings.append('registration.' + key)
    if type(reg.get('package_owner_bond_map_ratified')) is not bool:
        raise ValueError('Bond-map ratification must be explicit')
    # Every declared source master must appear in the check; absence is not zero.
    deltas = report.get('source_geometry_xor_area_by_layer')
    if not isinstance(deltas, dict) or not expected_masters:
        raise ValueError('Source master coverage missing')
    if set(deltas) != expected_masters:
        raise ValueError('Source-master coverage differs from the independent contract')
    for master, values in deltas.items():
        if not isinstance(values, dict):
            raise ValueError('Malformed source comparison')
        for name, value in values.items():
            if integer(value, f'{master}/{name}'):
                findings.append('source_geometry.' + master)
    for key in ('package_graph', 'assembled_graph'):
        graph = report.get(key)
        if not isinstance(graph, dict):
            raise ValueError('Missing ' + key)
        layers = graph.get('metal_components', {})
        if set(layers) != {'32', '34', '36'}:
            raise ValueError('Missing conductor coverage: ' + key)
        for layer, count in layers.items():
            integer(count, key + '.' + layer, 1)
        for field, cls in GRAPH_FINDINGS.items():
            empty_field(graph, field, cls, key, findings)
        probes = graph.get('probes')
        if not isinstance(probes, list) or not probes:
            raise ValueError('No terminal witnesses: ' + key)
        names: set[str] = set()
        core_signals: set[str] = set()
        for probe in probes:
            if not isinstance(probe, dict) or not isinstance(probe.get('endpoint'), str):
                raise ValueError('Bad terminal witness')
            if probe['endpoint'] in names:
                raise ValueError('Duplicate terminal witness')
            names.add(probe['endpoint'])
            if probe.get('group') == 'core_signal':
                core_signals.add(probe.get('net'))
            comps = probe.get('components')
            if not isinstance(comps, list) or len(comps) != 1 or any(type(c) is not int for c in comps):
                findings.append(key + '.terminal_components:' + probe['endpoint'])
        if core_signals != SIGNALS:
            raise ValueError('Core-interface witness coverage is incomplete')
    grid = report.get('grid', {})
    integer(grid.get('points'), 'grid coverage', 1)
    if integer(grid.get('offgrid_total'), 'offgrid'):
        findings.append('OFF_GRID')
    if not isinstance(grid.get('breakdown'), dict):
        raise ValueError('Grid breakdown missing')
    if sum(integer(v, 'grid subcount') for v in grid['breakdown'].values()) != grid['offgrid_total']:
        raise ValueError('Grid count mismatch')
    for level in ('fabric', 'chip'):
        cut = report.get('cut_checks', {}).get(level, {})
        for mode in ('raw', 'unique'):
            counts = cut.get(mode, {})
            if set(counts) != {'31', '33', '35'}:
                raise ValueError('Cut layer coverage missing')
            for count in counts.values():
                integer(count, 'cut coverage', 1)
        pairs = cut.get('pairs', {})
        if set(pairs) != {'33-31', '35-33'}:
            raise ValueError('Cut rules missing')
        for rule, value in pairs.items():
            n = integer(value.get('pairs'), 'cut pairs')
            if integer(value.get('overlap'), 'overlap') > n:
                raise ValueError('Inconsistent overlap count')
            if n:
                findings.append(level + '.crosscut.' + rule)
    controls = report.get('controls', {})
    for kind, field in (('removed_segment', 'opens'), ('added_short', 'shorts')):
        control = controls.get(kind, {})
        if control.get('detected') is not True or not control.get('outcome', {}).get(field):
            findings.append('NEGATIVE_CONTROL_NOT_DETECTED:' + kind)
        h = control.get('file_sha256')
        if not isinstance(h, str) or not HASH.fullmatch(h) or h == gds_hash:
            raise ValueError('Negative control is not an identified changed GDS')
    integer(interface.get('added_rectangles'), 'interface coverage', 1)
    for name, cls in INTERFACE_FINDINGS.items():
        empty_field(interface, name, cls, 'interface', findings)
    owners = interface.get('preexisting_source_overlaps_confirmed_by_net', {})
    if set(owners) != SIGNALS | {'VDD', 'VSS'} or any(type(n) is not int or n < 1 for n in owners.values()):
        raise ValueError('Interface owner coverage missing')
    return {
        'schema': 't2-strict-chip-report-gate-1',
        'gds_sha256': gds_hash,
        'status': 'REPORTED_GEOMETRY_CLEAR' if not findings else 'REPORTED_GEOMETRY_FINDINGS',
        'findings': sorted(set(findings)),
        'package_owner_bond_map_ratified': reg['package_owner_bond_map_ratified'],
        'scope': 'Recorded implementation geometry only. Not source/label closure, model qualification, electrical timing, independent mask re-execution or official DRC/LVS/PEX.',
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('report', 'interface', 'gds', 'contract', 'out'):
        p.add_argument('--' + name, type=Path, required=True)
    a = p.parse_args()
    contract = load_json(a.contract)
    if contract.get('schema') != 't2-chip-report-contract-1':
        raise ValueError('Wrong contract schema')
    result = assess(load_json(a.report), load_json(a.interface), gds_hash=sha256(a.gds),
                    expected_masters=set(contract['expected_masters']), top=contract['top'])
    result['inputs'] = {n: {'sha256': sha256(getattr(a, n))} for n in ('report', 'interface', 'gds', 'contract')}
    write_new(a.out, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if not result['findings'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as e:
        print('INPUT_OR_REPORT_ERROR: ' + str(e), file=sys.stderr)
        sys.exit(2)

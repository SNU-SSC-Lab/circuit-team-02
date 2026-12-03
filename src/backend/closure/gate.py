"""Fail-closed pre-signoff HANDOFF gate; never certifies manufacturing readiness.

Consumes an explicit candidate snapshot and hash-bound evidence. This does not
replace the meaning of the checks, an independent reviewer, or official DRC/LVS/PEX.
Missing evidence is INCOMPLETE, not zero violations. No metric-only PASS.
"""
from __future__ import annotations
import argparse
from pathlib import Path, PurePosixPath
import re
from io_utils import load_json, sha256, canonical_sha, write_new
from triage import parse_markers

DESIGN = ('rtl_contract', 'source_binding', 'liberty', 'raw_cell_lef', 'effective_tech_lef',
          'route_odb', 'route_def', 'route_netlist', 'sdc', 'gds', 'tool_lock')
CHECKS = ('source_binding', 'functional', 'reset', 'equivalence', 'placement', 'power',
          'signal_continuity', 'clock_sinks', 'electrical_limits', 'timing_estimate',
          'rule_canaries', 'well_substrate', 'gds_roundtrip', 'grid')
CHIP_CHECKS = ('aperture', 'pad_assembly', 'pad_polarity', 'pad_power_esd',
               'unused_pads', 'port_to_package_connectivity')
EXCLUDED = ('official_drc', 'lvs', 'pex', 'extracted_signoff_sta', 'submission')


def local_path(root: Path, name: str) -> Path:
    p = PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name:
        raise ValueError('Unsafe relative evidence path')
    out = root.joinpath(*p.parts)
    if any(x.is_symlink() for x in [out, *out.parents] if x != root.parent):
        raise ValueError('Symlink in evidence path')
    if not out.is_file() or not out.resolve().is_relative_to(root.resolve()):
        raise ValueError('Evidence missing or outside bundle')
    return out


def verify_artifacts(root: Path, artifacts: dict) -> dict:
    files = {}
    for name, spec in artifacts.items():
        if set(spec) != {'path', 'sha256'}:
            raise ValueError('Artifact requires path and sha256: ' + name)
        path = local_path(root, spec['path'])
        if sha256(path) != spec['sha256']:
            raise ValueError('Changed artifact: ' + name)
        files[name] = path
    return files


def snapshot(artifacts: dict) -> str:
    return canonical_sha({name: artifacts[name]['sha256'] for name in DESIGN})


def evaluate(root: Path, data: dict) -> tuple[dict, int]:
    if data.get('schema') != 't2-pre-signoff-closure-1' or data.get('level') not in ('CORE', 'CHIP_TOP'):
        raise ValueError('Unknown handoff schema/level')
    artifacts = data['artifacts']
    files = verify_artifacts(root, artifacts)
    bind = snapshot(artifacts)
    if bind != data.get('snapshot_id'):
        raise ValueError('Wrong snapshot binding')
    scope = data.get('executed_excluded_stages')
    if set(scope or {}) != set(EXCLUDED) or any(scope[k] is not False for k in EXCLUDED):
        raise ValueError('Excluded stage executed or scope not explicitly recorded')
    if data.get('raw_cells_preserved') is not True or data.get('raw_gds_cells_preserved') is not True:
        raise ValueError('Unresolved standardcell modification')
    if data.get('obstruction_reclassification') is not False:
        raise ValueError('CONT-only obstacle reinterpretation is not an accepted path')
    missing = [x for x in ('router_report', 'router_log', 'cuts_report') if x not in files]
    if missing:
        raise ValueError('Missing semantic evidence: ' + ', '.join(missing))
    log = files['router_log'].read_text(encoding='utf-8', errors='replace')
    totals = re.findall(r'Number of violations = (\d+)', log)
    if not totals:
        raise ValueError('Router completion count missing')
    records = parse_markers(files['router_report'].read_text(encoding='utf-8'), int(totals[-1]))
    cut = load_json(files['cuts_report'])
    if cut.get('schema') != 't2-crosscut-precheck-1' or cut.get('gds_sha256') != artifacts['gds']['sha256']:
        raise ValueError('Cross-cut evidence not bound to selected GDS')
    if set(cut.get('counts', {})) != {'CONT', 'VIA1', 'VIA2'} or any(type(v) is not int or v <= 0 for v in cut['counts'].values()):
        raise ValueError('Empty or missing cut-layer coverage')
    expected_rules = {'9.VIA1.S', '11.VIA2.S'}
    rules = cut.get('rules', [])
    if len(rules) != 2 or {r['rule'] for r in rules} != expected_rules:
        raise ValueError('Missing/duplicate cross-cut rules')
    for rule in rules:
        if type(rule.get('pair_count')) is not int or rule['pair_count'] < 0 or rule['minimum_edge_distance_nm'] != 600:
            raise ValueError('Invalid cut criterion')
        if rule['pair_count'] != len(rule.get('pairs', [])):
            raise ValueError('Cut finding count/pairs mismatch')
    blockers = []
    if records:
        blockers.append('ROUTER_MARKERS:' + str(len(records)))
    if any(r['pair_count'] for r in rules):
        blockers.append('CROSSCUT_SPACING_OR_STACKING')
    if cut.get('status') != ('FINDINGS' if any(r['pair_count'] for r in rules) else 'LIMITED_PRECHECK_CLEAR'):
        raise ValueError('Inconsistent cut status')
    required = CHECKS + (CHIP_CHECKS if data['level'] == 'CHIP_TOP' else ())
    checked = data.get('checks', {})
    for name in required:
        row = checked.get(name, {})
        if row.get('status') not in ('PASS', 'FAIL', 'NOT_EXECUTED', 'UNVERIFIED') or row.get('snapshot_id') != bind:
            raise ValueError('Incomplete/stale check binding: ' + name)
        refs = row.get('evidence_artifacts', [])
        if not refs or any(ref not in files for ref in refs):
            raise ValueError('Missing check evidence: ' + name)
        if row['status'] != 'PASS':
            blockers.append(name + ':' + row['status'])
    continuity = checked['signal_continuity']
    if continuity.get('method') != 'GEOMETRIC_ROUTED_GRAPH' or continuity.get('negative_control_detected') is not True:
        blockers.append('SIGNAL_GRAPH_NOT_QUALIFIED_DBWIRE_PRESENCE_IS_INSUFFICIENT')
    model = data.get('cell_model_resolution', {})
    if model.get('status') not in ('QUALIFIED_FOR_IMPLEMENTATION', 'UNRESOLVED'):
        raise ValueError('Missing model resolution')
    if not model.get('evidence_artifacts') or any(x not in files for x in model['evidence_artifacts']):
        raise ValueError('Missing model qualification/negative evidence')
    if model['status'] == 'UNRESOLVED':
        blockers.append('CELL_MODEL_RESOLUTION_PENDING')
    if data['level'] == 'CHIP_TOP' and data.get('pinmap_status') != 'TEAM_RATIFIED':
        blockers.append('PINMAP_RATIFICATION_PENDING')
    result = {'schema': 't2-pre-signoff-gate-result-1', 'snapshot_id': bind,
              'status': 'NEEDS_REPAIR_OR_REVIEW' if blockers else data['level'] + '_PRECHECK_CLEAR',
              'blockers': blockers, 'router_markers': len(records),
              'crosscut_pairs': {r['rule']: r['pair_count'] for r in rules},
              'scope': 'Engineering handoff criteria only; independent acceptance and official DRC/LVS/PEX remain unperformed.'}
    return result, 1 if blockers else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--candidate', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if __debug__ is False:
        raise ValueError('Optimized Python mode is forbidden for validation runs')
    result, code = evaluate(args.root.resolve(), load_json(args.candidate))
    write_new(args.out, result)
    print(result['status'])
    return code

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print('INCOMPLETE_EVIDENCE:', exc)
        raise SystemExit(2)

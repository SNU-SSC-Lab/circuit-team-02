"""Read-only geometric audit of a returned physical bundle. Writes new reports only.

Run in WSL Bash: python3 src/backend/closure/audit_return.py \
  --physical /private/unpacked_core --expected-marker-count 184 --top t2_top \
  --out /private/new_audit_directory

Exit 1 is EXPECTED for the 2026-11-21 diagnostic core. Never suppress it as a PASS.
"""
from pathlib import Path
import argparse
from io_utils import sha256, write_new
from triage import parse_markers, parse_components, summarize
from gds_cuts import export
from cutcheck import analyze


def run(source: Path, dest: Path, expected: int, top: str) -> int:
    if dest.exists():
        raise FileExistsError('Use a fresh output directory')
    required = ['route.odb', 'route.def', 'route.v', 't2_top.sdc', 'core_review.gds',
                'router_internal_violations.rpt']
    hashes = {name: sha256(source/name) for name in required}
    markers = parse_markers((source/'router_internal_violations.rpt').read_text(), expected)
    triage = summarize(markers, parse_components((source/'route.def').read_text()))
    cuts = export(source/'core_review.gds', top)
    cut_report = analyze(cuts)
    dest.mkdir(parents=True, exist_ok=False)
    write_new(dest/'marker_triage.json', {'sources': hashes, 'summary': triage, 'markers': markers})
    write_new(dest/'cut_rectangles_nm.json', cuts)
    write_new(dest/'crosscut_precheck.json', cut_report)
    findings = bool(markers or any(r['pair_count'] for r in cut_report['rules']))
    result = {'status': 'PHYSICAL_REPAIR_REQUIRED' if findings else 'LIMITED_GEOMETRY_CHECKS_CLEAR',
              'inputs': hashes, 'router_markers': len(markers),
              'crosscut_pairs': {r['rule']: r['pair_count'] for r in cut_report['rules']},
              'direct_cut_overlaps': {r['rule']: r['direct_overlap_pairs'] for r in cut_report['rules']},
              'scope': 'Existing returned artifacts only. No P&R rerun; no official DRC/LVS/PEX; no manufacturing approval.'}
    write_new(dest/'AUDIT_RESULT.json', result)
    print(result['status'])
    return 1 if findings else 0


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--physical',type=Path,required=True)
    ap.add_argument('--expected-marker-count',type=int,required=True)
    ap.add_argument('--top',required=True)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    return run(a.physical,a.out,a.expected_marker_count,a.top)

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print('INCOMPLETE_EVIDENCE:',exc)
        raise SystemExit(2)

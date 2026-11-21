"""Evaluate an already saved core DB from the router evidence and a fresh reopen."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

def evaluate(attempt, reopen):
    for name in ('route.odb','route.def','route.v','stage_done.txt'):
        if (attempt/name).stat().st_size == 0:raise ValueError('Empty artifact '+name)
    if (attempt/'stage_done.txt').read_text().strip()!='route':
        raise ValueError('Incomplete route stage')
    detail=attempt/'logs/detail.stdout.txt'
    if not detail.is_file():detail=attempt/'logs/openroad.stdout.txt'
    counts=re.findall(r'Number of violations = (\d+)',detail.read_text(errors='replace'))
    if not counts:raise ValueError('Missing detailed-router completion statistics')
    markers=Counter(re.findall(r'(?m)^violation type:\s*([^\n]+)',(attempt/'router_internal_violations.rpt').read_text()))
    db=(reopen/'db_inventory.rpt').read_text()
    nums={}
    for key in ('UNPLACED','MULTIPIN_NET_WITHOUT_DBWIRE','UNCONNECTED_PG','WRONG_PG_NET','PG_ITERM_COUNT'):
        rows=re.findall(r'(?m)^'+key+r' (\d+)$',db)
        if len(rows)!=1:raise ValueError('Missing or ambiguous '+key)
        nums[key]=int(rows[0])
    if nums['PG_ITERM_COUNT']==0:raise ValueError('No power pins observed')
    checks={}
    for line in (reopen/'reopen_checks.rpt').read_text().splitlines():
        parts=line.split()
        if len(parts)<2 or parts[0] in checks:raise ValueError('Invalid DB check')
        checks[parts[0]]=parts[1]
    if set(checks)!={'PLACEMENT','VDD','VSS'} or not set(checks.values())<={'PASS','FAIL'}:
        raise ValueError('Incomplete DB checks')
    findings=bool(markers or int(counts[-1]) or any(v for n,v in nums.items() if n!='PG_ITERM_COUNT') or 'FAIL' in checks.values())
    return {'status':'CORE_PHYSICAL_FINDINGS' if findings else 'CORE_INTERNAL_CHECKS_CLEAR',
            'last_router_count':int(counts[-1]),'marker_types':dict(markers),'db':nums,'fresh_checks':checks,
            'scope':'core implementation checks only'},int(findings)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--attempt',type=Path,required=True);cli.add_argument('--reopen',type=Path,required=True)
    a=cli.parse_args()
    try:report,code=evaluate(a.attempt,a.reopen)
    except (OSError,ValueError) as err:report,code={'status':'INCOMPLETE','error':str(err)},2
    print(json.dumps(report,sort_keys=True))
    return code

if __name__=='__main__':raise SystemExit(main())

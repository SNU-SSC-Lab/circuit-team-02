"""Read-only staged-file guard. Deliberately does not stage, commit, push or create PRs."""
from __future__ import annotations
import argparse
from pathlib import Path
import re
import subprocess
import sys
from common import GateError, check_runtime, require

def allowed(path: str) -> bool:
    p=Path(path)
    return (not p.is_absolute() and '..' not in p.parts and path.startswith('src/backend/')
            and p.suffix in {'.py','.tcl','.json','.md','.txt','.csv','.ys','.sdc','.toml'})

def inspect(repo: Path) -> list[str]:
    cmd=['git','-C',str(repo),'diff','--cached','--name-status','-z','--no-renames']
    proc=subprocess.run(cmd,capture_output=True)
    require(proc.returncode==0,'Cannot inspect staged files')
    raw=proc.stdout.decode('utf-8').split('\0')
    rows=[];i=0
    while i<len(raw) and raw[i]:
        kind=raw[i];path=raw[i+1];i+=2
        require(kind == 'A','Deletion/rename/type-change refused: '+path)
        require(allowed(path),'Out-of-scope staged path: '+path)
        mode=subprocess.run(['git','-C',str(repo),'ls-files','--stage','--',path],capture_output=True,text=True)
        require(mode.returncode==0 and mode.stdout.startswith(('100644 ','100755 ')), 'Non-regular staged entry: '+path)
        blob=subprocess.run(['git','-C',str(repo),'show',':'+path],capture_output=True)
        require(blob.returncode==0,'Cannot read staged blob: '+path)
        data=blob.stdout
        require(len(data)<=2_000_000,'Large staged artifact refused: '+path)
        require(b'\0' not in data,'Binary staged artifact refused: '+path)
        text=data.decode('utf-8')
        patterns=[r'-----BEGIN [A-Z ]*PRIVATE KEY-----',r'github_pat_[A-Za-z0-9_]{20,}',
                  r'gh[pousr]_[A-Za-z0-9]{20,}',r'[A-Za-z]:\\Users\\[^\\\s]+',
                  r'(?m)^\s*library\s*\(NSPL_',r'(?m)^\s*module\s+(?:DFFPOSX1|AND2X1)\s*\(']
        require(not any(re.search(p,text) for p in patterns),'Potential secret/personal path/PDK source: '+path)
        rows.append(path)
    return rows

def main():
    check_runtime()
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path,required=True)
    a=p.parse_args()
    try:
        files=inspect(a.repo)
        require(bool(files),'Nothing staged; no publication approval implied')
        print('\n'.join(files))
        print('STAGED_ALLOWLIST_CHECK_COMPLETED; human/agent full diff and CI contract review still required')
    except (GateError,UnicodeError) as exc:
        print(str(exc),file=sys.stderr);sys.exit(2)

if __name__=='__main__':main()

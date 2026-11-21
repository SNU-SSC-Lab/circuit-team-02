"""Read-only repository identity/layout inspection; not a frontend approval tool."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from common import check_runtime, ordinary_file, require, sha256, write_json

SOURCES = ('src/rtl/t2_hamming_core.v', 'src/rtl/t2_top.v', 'src/tb/tb_t2_top.v', 'src/Makefile')
OLD_HASHES = {
 'src/rtl/t2_top.v': '08e54faba56464989eb358604c20288b8f7fb49567159455b8596c27c58b4727',
 'src/rtl/t2_hamming_core.v': '6a524d67467dae385ce5e485406cd5d75b872770886d81a8ff17d8c0857d575c',
 'src/tb/tb_t2_top.v': '7db0e2ebcb089ddfdccfc05ea8df26173fb24fb007e4de414bcc42371db16982',
 'src/Makefile': '9db72822aeb684a7ebff78d209a9d4ed3702cbdd139dcaceaea9435fd4d857fa'}

def inspect(repo: Path, expected_oid: str | None = None) -> dict:
    repo = repo.resolve()
    # The reviewed reset branch predates the team's move into src/.
    prefix = '' if (repo/'src/rtl').is_dir() else 'src/'
    paths = {name: name.removeprefix(prefix) for name in SOURCES}
    hashes = {}
    for rel in SOURCES:
        physical = paths[rel]
        ordinary_file(repo / physical)
        require((repo/physical).resolve() == repo/physical, 'Redirected source: '+physical)
        hashes[rel] = sha256(repo / physical)
    oid = None
    dirty = None
    git = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True)
    if git.returncode == 0:
        oid = git.stdout.strip()
        status = subprocess.run(['git', '-C', str(repo), 'status', '--porcelain=v1'], capture_output=True, text=True)
        dirty = status.stdout.splitlines() if status.returncode == 0 else ['STATUS_UNAVAILABLE']
    require(oid and (expected_oid is None or expected_oid == oid), 'Source checkout OID mismatch')
    for name, physical in paths.items():
        blob = subprocess.run(['git','-C',str(repo),'show',oid+':'+physical], capture_output=True)
        require(blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == hashes[name], 'Source differs from committed bytes: '+physical)
    same = {rel: digest == OLD_HASHES[rel] for rel, digest in hashes.items()}
    return {'git_oid': oid, 'git_status': dirty, 'git_source_paths': paths, 'top': 't2_top', 'source_sha256': hashes,
            'root_entries': sorted(p.name for p in repo.iterdir() if p.name != '.git'),
            'matches_old_review': same,
            'frontend_approval': 'NOT_ESTABLISHED_BY_THIS_TOOL',
            'intake_flag': 'RESET_CONTRACT_RECONCILE' if same['src/rtl/t2_top.v'] else 'RECHECK_CHANGED_RTL',
            'notes': ['Do not overwrite current source with the old ZIP.',
                      'Matching old bytes is not evidence of a new regression.',
                      'A changed hash is not evidence that the reset issue is fixed.']}

def main() -> None:
    check_runtime()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    report = inspect(args.repo)
    write_json(args.out, report)
    print(json.dumps({'flag': report['intake_flag'], 'git_oid': report['git_oid']}, ensure_ascii=False))

if __name__ == '__main__':
    main()

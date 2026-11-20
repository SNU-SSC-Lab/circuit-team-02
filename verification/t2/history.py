"""Reproduce the frozen 2026-11-18 review. Use verify.py for a changed checkout."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import zipfile
from support import capture, guard_runtime, require, sha, streams, write_json

ARCHIVE_SHA256="ff78b22d0fda03aafda3b6c37e0f4511b98a8089fcca574a636208b89720279d"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--profile",choices=("smoke","full"),default="smoke")
    a=p.parse_args();out=a.out.resolve()
    try:
        out.mkdir(parents=True,exist_ok=False)
    except OSError as exc:
        print(json.dumps({"exit_code":2,"status":"INCOMPLETE","error":str(exc)}),file=sys.stderr);return 2
    record={"mode":"historical_reproduction","profile":a.profile,"original_dut":"NOT_EXECUTED"}
    try:
        guard_runtime()
        require(sha(a.archive)==ARCHIVE_SHA256,"historical archive identity mismatch")
        kit=out/"historical";kit.mkdir()
        with zipfile.ZipFile(a.archive) as z:
            manifest=json.loads(z.read("MANIFEST.json"))
            expected={r["path"]:r for r in manifest["files"]}
            require(len(expected)==434 and len(z.namelist())==435 and set(z.namelist())==set(expected)|{"MANIFEST.json"} and z.testzip() is None,"historical archive membership or CRC")
            for name in z.namelist():
                rel=PurePosixPath(name)
                require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in name and
                        (z.getinfo(name).external_attr>>16)&0o170000!=0o120000,"invalid archive member")
                data=z.read(name)
                if name in expected:
                    item=expected[name]
                    require(len(data)==item["bytes"] and hashlib.sha256(data).hexdigest()==item["sha256"],"historical member checksum")
                target=kit/rel;target.parent.mkdir(parents=True,exist_ok=True)
                with target.open("xb") as f:f.write(data)
        d=capture(kit,out/"logs","archive_replay",[sys.executable,"-B","suite/replay.py","--profile",a.profile,"--out","new_run"],1200)
        code,_=streams(d)
        older=json.loads((kit/"new_run/REPLAY.json").read_text())
        require(code==1 and older["review_reproduction"]=="MATCH" and older["dut_original_sync_reset"]=="FAIL" and
                older["reset_cases"]==165 and older["leak_cases"]==9 and older["profile"]==a.profile,"historical result did not match")
        record.update(exit_code=0,status="HISTORICAL_MATCH",original_dut="FAIL",original_process_exit=code,archive_sha256=ARCHIVE_SHA256)
    except Exception as exc:
        record.update(exit_code=2,status="INCOMPLETE",error=str(exc))
    write_json(out/"RESULT.json",record);print(json.dumps(record));return record["exit_code"]
if __name__=="__main__":
    raise SystemExit(main())

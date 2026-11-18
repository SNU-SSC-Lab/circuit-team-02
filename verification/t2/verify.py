"""Verify the bytes of an explicitly selected Git checkout. See README.md for exit codes."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
from checks import functional, legacy, reset
from support import (HERE, LEGACY, LEGACY_TB_HASH, RTL, DISPATCH_HASHES, DutFailure, Incomplete,
                     capture, clean_tool, compile_tb, copy_checked, guard_runtime, identity,
                     require, sha, streams, write_json)
from qualification import campaign, checker_controls
from vectors import SEED

def arguments():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",required=True,type=Path,help="actual Git checkout root")
    p.add_argument("--out",required=True,type=Path,help="new result directory")
    p.add_argument("--suite",choices=("gate","pins","qualification"),default="gate")
    p.add_argument("--profile",choices=("smoke","quick","full"),default="full")
    p.add_argument("--timing",choices=("dispatch","spec"),default="dispatch")
    p.add_argument("--expected-revision",help="optional full Git OID, checked before simulation")
    p.add_argument("--working-tree",action="store_true",help="test deliberate local edits and record both Git and disk identities")
    p.add_argument("--legacy-counts",nargs=2,type=int,metavar=("QUICK","FULL"),help="reviewed counts for a changed legacy TB")
    return p.parse_args()

def toolchain(work,logs):
    observed={}
    for name,flag in (("python3","--version"),("iverilog","-V"),("vvp","-V"),("verilator","--version"),("yosys","-V"),("git","--version")):
        path=Path(sys.executable) if name=="python3" else shutil.which(name)
        require(path is not None,"missing tool "+name)
        path=Path(path)
        code,text=streams(capture(work,logs,"version_"+name,[path,flag],20))
        require(code==0 and bool(text.strip()),"version probe failed for "+name)
        observed[name]=dict(path=str(path),resolved=str(path.resolve()),sha256=sha(path),version=text.strip().splitlines()[0])
    return observed

def run_work(args,out,result,work):
    repo=args.repo.resolve()
    target=identity(repo,args.expected_revision,args.working_tree)
    result["target"]=target
    staged={}
    for name,entry in target["sources"].items():
        staged[name]=copy_checked(repo/name,work/name,entry["sha256"])
    result["copy_sha256"]=staged
    tests=["tb_pins.sv","tb_reset_matrix.sv","dispatch_coverage.svh"]
    for name in tests:copy_checked(HERE/name,work/name,sha(HERE/name))
    harness_files=(*tests,"verify.py","checks.py","qualification.py","vectors.py","support.py","mutation_cases.json")
    harness={name:sha(HERE/name) for name in harness_files}
    result["checker_sha256"]=harness
    logs=out/"logs";logs.mkdir()
    def stage(name,call):
        try:
            data=call()
            status=data.get("status","PASS")
            require(status in ("PASS","DUT_FAIL","INCOMPLETE","OBSERVED","NOT_EXECUTED"),"unknown stage status")
            result["stages"][name]={**data,"status":status}
        except DutFailure as exc:
            result["stages"][name]=dict(status="DUT_FAIL",first_failure=str(exc))
        except (OSError,ValueError,KeyError,Incomplete) as exc:
            result["stages"][name]=dict(status="INCOMPLETE",error=str(exc))
        write_json(out/"RESULT.json",result)
        return result["stages"][name]
    try:
        env=stage("toolchain",lambda:{"tools":toolchain(work,logs)})
        if env["status"]!="PASS":return
        if args.suite=="qualification":
            stage("checker_controls",lambda:checker_controls(work,logs,repo))
            def run_campaign():
                value=campaign(work,logs,args.timing)
                value["status"]="PASS" if value["complete"] else "INCOMPLETE"
                return value
            stage("mutation_campaign",run_campaign)
            return
        def tools_check():
            checks=[
                ("rtl2005",["iverilog","-g2005","-Wall","-tnull","-s","t2_top",*RTL]),
                ("lint",["verilator","--lint-only","-Wall","--top-module","t2_top",*RTL]),
                ("structure",["yosys","-p","read_verilog "+" ".join(RTL)+"; hierarchy -check -top t2_top; proc; check -assert; select -assert-none t:$dlatch t:$adlatch t:$dlatchsr; stat"])]
            for label,cmd in checks:
                data=clean_tool(capture(work,logs,label,cmd))
                if label=="structure":require("Found and reported 0 problems" in data,"missing structural report")
            return {"checks":[k for k,_ in checks]}
        stage("static",tools_check)
        if args.suite=="gate" and args.timing=="dispatch":
            orig=stage("legacy_compile",lambda:compile_tb(work,logs,"legacy_compile","tb_t2_top",LEGACY,"legacy.vvp"))
            if orig["status"]=="PASS":
                counts=args.legacy_counts
                def run_legacy(tag):
                    if staged[LEGACY]==LEGACY_TB_HASH:
                        require(counts is None or counts==[16631,82167],"published legacy counts conflict with original TB")
                        chosen=[16631,82167]
                    else:
                        require(counts is not None and min(counts)>0,"changed legacy TB: supply reviewed --legacy-counts QUICK FULL")
                        chosen=counts
                    return legacy(work,logs,tag,chosen)
                for tag in (["quick","full"] if args.profile=="full" else ["quick"]):
                    stage("legacy_"+tag,lambda:run_legacy(tag))
        elif args.suite=="gate":
            result["stages"]["legacy_dispatch"]=dict(status="NOT_EXECUTED",reason="legacy TB embeds DISPATCH timing; spec mode runs the independent interface checks")
        built=stage("pins_compile",lambda:compile_tb(work,logs,"pins_compile","tb_pins","tb_pins.sv","pins.vvp"))
        if built["status"]=="PASS":
            profiles=["smoke","quick","full"]
            for name in profiles[:profiles.index(args.profile)+1]:
                stage("pins_"+name,lambda:functional(work,logs,name,args.timing))
        if args.suite=="gate":
            primary=stage("reset_pins",lambda:reset(work,logs))
            if tuple(staged[p] for p in RTL)==DISPATCH_HASHES and "rows" in primary:
                def measure():
                    data=reset(work,logs,coverage=True)
                    require(data["rows"]==primary["rows"],"adapter run and pin-only run disagree")
                    return dict(status="OBSERVED",bins=data["coverage_bins"],count=len(data["coverage_bins"]))
                stage("dispatch_coverage",measure)
            else:
                result["stages"]["dispatch_coverage"]=dict(status="NOT_EXECUTED",reason="optional adapter is bound to original RTL hashes or requires complete pin observations")
    finally:
        after=identity(repo,working=True)
        result["target_after"]=after
        require(after==target and all(sha(work/n)==h for n,h in staged.items()),"input source, HEAD or copied bytes changed during execution")
        require(harness=={name:sha(HERE/name) for name in harness_files},"checker changed during execution")

def main():
    args=arguments();out=args.out.resolve();repo=args.repo.resolve()
    if any(out==repo/p or repo/p in out.parents for p in ("rtl","tb",".git","verification/t2")):
        print(json.dumps(dict(status="INCOMPLETE",exit_code=2,error="output overlaps protected paths")),file=sys.stderr);return 2
    try:
        out.mkdir(parents=True,exist_ok=False)
    except OSError as exc:
        print(json.dumps(dict(status="INCOMPLETE",exit_code=2,error=str(exc))),file=sys.stderr);return 2
    result=dict(schema=1,status="RUNNING",suite=args.suite,profile=args.profile,timing=args.timing,seed=SEED,
                stages={},not_executed=["PDK mapping","gate-level simulation","STA","DRC/LVS/PEX","silicon signoff"])
    write_json(out/"RESULT.json",result)
    try:
        guard_runtime()
        with tempfile.TemporaryDirectory(prefix="t2-",dir="/tmp") as temp:
            work=Path(temp)
            try:
                run_work(args,out,result,work)
            finally:
                shutil.copytree(work,out/"artifacts")
        statuses={v["status"] for v in result["stages"].values()}
        require(bool(statuses) and "INCOMPLETE" not in statuses,"one or more required stages incomplete")
        result["status"]="DUT_FAIL" if "DUT_FAIL" in statuses else "PASS"
        result["exit_code"]=int(result["status"]=="DUT_FAIL")
    except Exception as exc:
        result.update(status="INCOMPLETE",exit_code=2,error=f"{type(exc).__name__}: {exc}")
    result["first_failure"]=next(({"stage":k,"status":v["status"],"reason":v.get("first_failure") or v.get("error") or v.get("leak_offsets")}
                                  for k,v in result["stages"].items() if v["status"] in ("DUT_FAIL","INCOMPLETE")),None)
    write_json(out/"RESULT.json",result)
    print(json.dumps({"status":result["status"],"exit_code":result["exit_code"],"report":str(out/"RESULT.json")},ensure_ascii=False))
    return result["exit_code"]
if __name__=="__main__":
    raise SystemExit(main())

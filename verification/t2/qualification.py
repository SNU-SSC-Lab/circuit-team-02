"""Checker controls. A mutant counts only after a passing matched baseline and successful compile."""
import json
from pathlib import Path
import re
import sys
from checks import RESET_ARGS, parse_reset, reset, write_vectors
from support import (HERE, RTL, Incomplete, capture, clean_tool, compile_tb, copy_checked, identity,
                     known_negative, pin_result, require, sha, streams, write_json)

def checker_controls(work,logs,repo):
    checks={}
    def reject(name,call):
        try:
            call()
        except Incomplete as exc:
            checks[name]=str(exc)
            return
        raise Incomplete("bad control was accepted: "+name)
    write_vectors(work/"controls.txt","smoke")
    compile_tb(work,logs,"controls_compile","tb_pins","tb_pins.sv","controls.vvp")
    general=["vvp","-n","controls.vvp","+cases=12","+seed=20261118","+dispatch_timing"]
    good=capture(work,logs,"known_good",[*general,"+vectors=controls.txt"])
    pin_result(good,12,"dispatch");checks["positive"]="12 packets"
    wrong=capture(work,logs,"wrong_golden",[*general,"+vectors=controls.txt","+negative=1"])
    checks["wrong_golden"]=known_negative(wrong,r"^CHECK_FAIL RESULT_MISMATCH row=1\b")
    lines=(work/"controls.txt").read_text().splitlines()
    (work/"truncated.txt").write_text("\n".join(lines[:-1])+"\n")
    bad=capture(work,logs,"truncated_vector",[*general,"+vectors=truncated.txt"])
    checks["truncated_vector"]=known_negative(bad,r"^CHECK_FAIL VECTOR_TRUNCATED row=12\b")
    actual=(good/"stdout.log").read_text();marker=next(s for s in actual.splitlines() if s.startswith("REVIEW_PASS"))
    for label,so,se,rc in [
        ("duplicate",actual+marker+"\n","",0),("missing_marker",actual.replace(marker,""),"",0),
        ("malformed_second",actual+"REVIEW_PASS incomplete\n","",0),("zero",actual.replace("cases=12","cases=0"),"",0),
        ("corrupt_fields",actual.replace("outputs=24","outputs=23"),"",0),("stderr_error",actual,"ERR injected\n",0),
        ("nonzero",actual,"",1),("missing_log",actual,"",0),("hash_mismatch",actual,"",0)]:
        d=logs/("synthetic_"+label);d.mkdir()
        so_path=d/"stdout.log";se_path=d/"stderr.log"
        so_path.write_text(so);se_path.write_text(se)
        write_json(d/"command.json",dict(execution="EXECUTED",exit_code=rc,stdout_sha256=sha(so_path),stderr_sha256=sha(se_path)))
        if label=="missing_log":se_path.unlink()
        if label=="hash_mismatch":so_path.write_text(so+"changed")
        reject(label,lambda:pin_result(d,12,"dispatch"))
    reject("wrong_revision",lambda:identity(repo,expected="0"*40))
    reject("source_hash_mismatch",lambda:copy_checked(repo/RTL[0],work/"mismatch.v","0"*64))
    failed_out=work/"wrong_target"
    argv=[sys.executable,"-B",str(HERE/"verify.py"),"--repo",str(repo),"--out",str(failed_out),"--expected-revision","0"*40]
    code,_=streams(capture(work,logs,"wrong_checkout_cli",argv,20))
    bad_target=json.loads((failed_out/"RESULT.json").read_text())
    require(code==2 and not bad_target["stages"] and "OID mismatch" in bad_target["error"],"wrong checkout was used")
    original_result=sha(failed_out/"RESULT.json")
    code,_=streams(capture(work,logs,"existing_output_cli",argv,20))
    require(code==2 and sha(failed_out/"RESULT.json")==original_result,"prior evidence overwritten")
    checks["wrong_checkout_cli"]="exit 2 before simulation"
    checks["existing_output_cli"]="exit 2, original RESULT hash unchanged"
    for key,flag in [("optimize_O","-O"),("optimize_OO","-OO"),("optimize_environment",None)]:
        output=work/key
        cmd=[sys.executable]+([flag] if flag else [])+["-B",str(HERE/"verify.py"),"--repo",str(repo),"--out",str(output),"--profile","smoke"]
        if flag is None:cmd=["env","PYTHONOPTIMIZE=1",*cmd]
        code,txt=streams(capture(work,logs,key,cmd,20))
        result=json.loads((output/"RESULT.json").read_text())
        require(code==2 and result["exit_code"]==2 and "optimization" in result["error"],key+" guard was bypassed")
        checks[key]="exit 2 before any HDL command"
    # Put a sleeping descendant in this command's dedicated process group.
    cmd=[sys.executable,"-c",
         "import pathlib,subprocess,sys,time;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
         "pathlib.Path('child.pid').write_text(str(p.pid));time.sleep(30)"]
    d=capture(work,logs,"external_timeout",cmd,1)
    reject("process_timeout",lambda:streams(d))
    pid=int((work/"child.pid").read_text())
    proc=Path("/proc")/str(pid)/"stat"
    state=proc.read_text().rsplit(")",1)[1].strip().split()[0] if proc.exists() else None
    require(state in (None,"Z","X"),"owned timed-out descendant still running")
    checks["child_group_cleanup"]="terminated"
    reset(work,logs)
    code,raw=streams(logs/"reset")
    parsed=parse_reset(raw,code)
    if parsed["out_valid_leak_cases"]:
        reject("unexpected_fatal_with_known_leak",lambda:parse_reset(raw+"\nFATAL: unrelated",code))
    # Exercise a zero-leak trace with READY still high. This is a synthetic judge test.
    clean=[]
    for line in raw.splitlines():
        if line.startswith("POST "):line=re.sub(r"\bvalid=1\b","valid=0",line)
        if line.startswith("TRIAL "):line=re.sub(r"\bleak_edges=\d+","leak_edges=0",line)
        if line.startswith("RESET_MATRIX "):
            line=re.sub(r"\b(valid_leak_cases|leaked_edges)=\d+",r"\1=0",line)
        if line.startswith(("FATAL:","RESET_COMPLETED")) or "Scope: tb_reset_matrix" in line:continue
        clean.append(line)
    clean.append("RESET_COMPLETED cases=165 recovery_only=0")
    reduced=parse_reset("\n".join(clean),0)
    require(reduced["status"]=="PASS" and reduced["ready_observation_cases"]==parsed["ready_observation_cases"],"READY observation contaminated pin gate")
    checks["synthetic_zero_leak"]="PASS with measured READY observations retained"
    return {"count":len(checks),"controls":checks}

def campaign(work,logs,timing):
    specs=json.loads((HERE/"mutation_cases.json").read_text())
    write_vectors(work/"directed.txt","smoke")
    pin_args=["+vectors=directed.txt","+cases=12","+seed=20261118"]+(["+dispatch_timing"] if timing=="dispatch" else [])
    rec_args=[*RESET_ARGS,"+target=10","+width=4","+recovery_only"]
    def simulate(name,domain,sources):
        top="tb_reset_matrix" if domain=="recovery" else "tb_pins"
        img=name+".vvp"
        build=compile_tb(work,logs,name+"_compile",top,sources[2],img,rtl=sources[:2])
        directory=capture(work,logs,name,["vvp","-n",img,*(rec_args if domain=="recovery" else pin_args)],25)
        return build,directory
    def passing(d,domain):
        if domain=="pins":
            pin_result(d,12,timing)
        else:
            txt=clean_tool(d)
            from support import one
            one(txt,"RESET_COMPLETED",r"RESET_COMPLETED cases=1 recovery_only=1")
            one(txt,"RESET_MATRIX",r"RESET_MATRIX cases=1 recoveries=1 valid_leak_cases=\d+ ready_cases=\d+ leaked_edges=\d+")
            require("TRIAL t=10 w=4" in txt and "fresh_in=10 fresh_out=2 result=20" in txt,"recovery baseline incomplete")
    baselines={}
    for domain,tb in [("pins","tb_pins.sv"),("recovery","tb_reset_matrix.sv")]:
        build,d=simulate("baseline_"+domain,domain,[*RTL,tb]);passing(d,domain);baselines[domain]=build
    results=[]
    for s in specs:
        name=s["name"];domain=s["test"];path=s["target"];original=work/path
        text=original.read_text(encoding="utf-8")
        if text.count(s["before"])!=1:
            results.append(dict(name=name,status="UNSUPPORTED_ANCHOR",purpose=s["purpose"]))
            continue
        mutant=Path("variants")/name/Path(path).name;(work/mutant).parent.mkdir(parents=True)
        (work/mutant).write_text(text.replace(s["before"],s["after"]),encoding="utf-8")
        sources=[*RTL, "tb_reset_matrix.sv" if domain=="recovery" else "tb_pins.sv"]
        sources[sources.index(path)]=str(mutant)
        entry=dict(name=name,purpose=s["purpose"],suite=domain,original_sha256=sha(original),mutant_sha256=sha(work/mutant))
        try:
            build,d=simulate(name,domain,sources)
            entry["compiled_image"]=build["image"]
            if s["purpose"]=="positive_control":
                passing(d,domain);entry["status"]="EXPECTED_PASS"
            else:
                detector=r"\b(?:"+s["detector"]+r")\b"
                prefix=r"^FATAL:.*" if domain=="recovery" else r"^CHECK_FAIL "
                entry["first_failure"]=known_negative(d,prefix+detector)
                entry["status"]="KILLED" if s["purpose"]=="dut_fault" else "HOST_NEGATIVE_DETECTED"
        except (Incomplete,ValueError) as exc:
            entry.update(status="NOT_CONFIRMED",reason=str(exc))
        results.append(entry)
    def swapped(n):return ((n&15)<<4)|(n>>4)
    pairs=sum((a^b).bit_count()==(swapped(a)^swapped(b)).bit_count() for a in range(256) for b in range(256))
    require(pairs==65536,"common permutation distance proof failed")
    return dict(baselines=baselines,expected_faults=sum(s["purpose"]=="dut_fault" for s in specs),
                confirmed_faults=sum(r["status"]=="KILLED" for r in results), controls=results,
                equivalent_byte_pairs=pairs, complete=all(r["status"] in ("KILLED","EXPECTED_PASS","HOST_NEGATIVE_DETECTED") for r in results))

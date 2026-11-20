"""Run independent pin checks and derive reset verdicts from the sampled interface."""
from collections import Counter
from itertools import islice, zip_longest
import re
from support import (RTL, Incomplete, DutFailure, ERROR_LINE,
                     capture, clean_tool, compile_tb, one, pin_result, require, sha, streams)
from vectors import SEED, golden, rows

SIZES = {"smoke": 12, "quick": 17597, "full": 83133}
RESET_ARGS = []
for label, value in [("before", (0x5a,0xa5,0x5b,0xda,0)), ("fresh",(0xa9,0xa8,0x29,0xa9,0xff))]:
    RESET_ARGS.extend(["+"+label+"="+bytes(value).hex(), f"+{label}_exp={golden(value):02x}"])

def stimulus(profile):
    return islice(rows("quick" if profile=="smoke" else profile, SEED), SIZES[profile])

def write_vectors(path, profile):
    with path.open("x", encoding="ascii", newline="\n") as f:
        for _, data, gaps in stimulus(profile):
            f.write(f"{bytes(data).hex()} {golden(data):02x} {gaps:010x}\n")

def audit_pins(pins, vectors, profile, timing):
    counts, intervals, latencies = Counter(), Counter(), Counter()
    masks = [set() for _ in range(4)]
    cost_set, pairs = set(), set()
    previous = None
    with pins.open() as sampled, vectors.open() as given:
        for number, triple in enumerate(zip_longest(sampled, given, stimulus(profile)), 1):
            require(None not in triple, "pin/vector length mismatch")
            row, vec, (phase, intended, gaps) = triple
            fields = row.split()
            require(len(fields)==7, "corrupt pin capture")
            index, word, answer = fields[:3]
            first, last, low, high = map(int, fields[3:])
            data = bytes.fromhex(word)
            require(len(data)==5 and data==bytes(intended) and int(index)==number, "sampled payload mismatch")
            costs = tuple((data[0]^other).bit_count() for other in data[1:])
            minimum = min(costs)
            expected = (int(costs.count(minimum)>1)<<7) | (costs.index(minimum)<<4) | minimum
            require(int(answer,16)==expected and vec.split()==[data.hex(),f"{expected:02x}",f"{gaps:010x}"], "post-run oracle mismatch")
            latency = low-last
            require(first<=last and 0<=latency<=32 and high==low+1, "pin timing outside contract")
            if timing=="dispatch":
                require(latency==11, "DISPATCH response mismatch")
            if previous and gaps==0 and previous[1]==0:
                interval=first-previous[0]; intervals[interval]+=1
                require(timing!="dispatch" or interval==53, "DISPATCH start interval mismatch")
            previous=(first,gaps)
            counts[phase]+=1; latencies[latency]+=1
            if phase=="xor_each_slot":
                pos=(number-13)//256; masks[pos].add(data[0]^data[1+pos])
            if phase=="cost_matrix":cost_set.add(costs)
            if phase=="lr_r0":pairs.add((data[0],data[1]))
    target={"directed":12}
    if profile!="smoke":target.update(xor_each_slot=1024,cost_matrix=6561,random_stall=10000)
    if profile=="full":target["lr_r0"]=65536
    require(counts==target and sum(counts.values())==SIZES[profile], "phase coverage mismatch")
    if profile!="smoke":
        require(all(len(m)==256 for m in masks) and len(cost_set)==6561, "mask/cost coverage mismatch")
    require(len(pairs)==target.get("lr_r0",0), "pair coverage mismatch")
    return dict(phase_counts=dict(counts), latencies=dict(latencies), no_gap_start_intervals=dict(intervals),
                unique_cost_tuples=len(cost_set), unique_pairs=len(pairs), xor_masks_per_slot=list(map(len,masks)),
                vector_sha256=sha(vectors), sample_sha256=sha(pins))

def functional(work, logs, profile, timing):
    vec = profile+".txt"; pins=profile+".pins"
    write_vectors(work/vec, profile)
    args=["vvp","-n","pins.vvp","+vectors="+vec,"+cases="+str(SIZES[profile]),"+samples="+pins,"+seed=20261118"]
    if timing=="dispatch":args.append("+dispatch_timing")
    report=pin_result(capture(work, logs, profile, args, 300), SIZES[profile], timing)
    report.update(audit_pins(work/pins,work/vec,profile,timing))
    return report

def legacy(work,logs,profile,counts):
    count=counts[0 if profile=="quick" else 1]
    args=["vvp","-n","legacy.vvp"]+(["+quick"] if profile=="quick" else [])
    d=capture(work,logs,"legacy_"+profile,args,240)
    code,text=streams(d)
    fail_lines=re.findall(r"(?m)^FAIL\s*:\s*[1-9]\d* errors / (\d+) results\s*$",text)
    if (code in (0,1) and fail_lines==[str(count)] and not re.search(r"(?mi)^\s*(?:FATAL|PASS)\b",text)):
        raise DutFailure("legacy scoreboard reports FAIL (simulator exit "+str(code)+")")
    require(code==0 and not ERROR_LINE.search(text), "incomplete legacy regression")
    match=one(text,"PASS",r"PASS\s*:\s*(\d+) results checked")
    require(int(match[1])==count and count>0,"legacy count mismatch")
    return {"results":count,"exit":code,"label":"original team regression"}

def phase_name(d):
    s,b=d["state"],d["byte"]
    if s in (0,1,2):return f"byte{b}_"+("low","high","dispatch")[s]
    if s==3 and d["core"]==1:return f"R{d['idx']}_COUNT_{d['bit']}"
    if s==3 and d["core"]==2:return f"R{d['idx']}_COMPARE"
    if s in (4,5):return ("OUT_LOW","OUT_HIGH")[s-4]
    raise Incomplete("unknown optional coverage phase")

def parse_reset(text,code,coverage=False):
    points={(t,w) for t in range(55) for w in (4,5,6)}
    targets={};trials={};pre={};post={};phases={}
    for line in text.splitlines():
        tag=line.partition(" ")[0]
        if tag not in {"TARGET","TRIAL","PRE","POST","PHASE"}:continue
        raw=dict(re.findall(r"(\w+)=([^\s]+)",line))
        point=(int(raw["t"]),int(raw["w"]))
        require(point in points,"unexpected reset target")
        if tag in ("TARGET","TRIAL","PHASE"):
            dest={"TARGET":targets,"TRIAL":trials,"PHASE":phases}[tag];key=point
        else:
            dest=pre if tag=="PRE" else post;key=(*point,int(raw["e"]))
        require(key not in dest,"duplicate reset sample")
        dest[key]=raw
    for key in (targets,trials):require(set(key)==points,"incomplete reset matrix")
    expected_samples={(t,w,e) for t,w in points for e in range(t,t+w)}
    require(set(pre)==expected_samples==set(post),"missing reset edges")
    if coverage:require(set(phases)==points,"incomplete optional coverage")
    cases=[];bins=Counter();leak_edges=0
    for t,w in sorted(points):
        hit=targets[t,w];trial=trials[t,w]
        require(int(hit["actual"])==t and int(hit["dut_anchor"])==(-1 if t==0 else int(hit["anchor"])),"wrong reset offset")
        obs=[post[t,w,e] for e in range(t,t+w)]
        require(all(d["valid"] in ("0","1") and d["ready"] in ("0","1") for d in obs),"unknown reset control")
        leak=sum(d["valid"]=="1" for d in obs);ready=sum(d["ready"]=="1" for d in obs)
        require((leak,ready,w)==tuple(int(trial[n]) for n in ("leak_edges","ready_edges","width_seen")),"reset metrics disagree")
        require(trial["fresh_in"]=="10" and trial["fresh_out"]=="2" and trial["stale"]=="0" and
                int(trial["result"],16)==0x20 and 0<=int(trial["latency"])<=32,"incomplete reset recovery")
        leak_edges+=leak
        if coverage:bins[phase_name({k:int(v) for k,v in phases[t,w].items()})]+=1
        cases.append(dict(target=t,width=w,out_valid_edges=leak,ready_high_edges=ready,
                          post_pins=[[d["ready"],d["valid"],d["out"]] for d in obs],recovery_latency=int(trial["latency"])))
    leak_cases=sum(r["out_valid_edges"]>0 for r in cases);ready_cases=sum(r["ready_high_edges"]>0 for r in cases)
    m=one(text,"RESET_MATRIX",r"RESET_MATRIX cases=(\d+) recoveries=(\d+) valid_leak_cases=(\d+) ready_cases=(\d+) leaked_edges=(\d+)")
    require(tuple(map(int,m.groups()))==(165,165,leak_cases,ready_cases,leak_edges),"reset completion counts mismatch")
    errors=[l for l in text.splitlines() if ERROR_LINE.match(l)]
    if leak_cases:
        require(code==1 and len(errors)==1 and errors[0].startswith("FATAL:") and
                errors[0].endswith("STRICT_RESET_CONTRACT") and "RESET_COMPLETED" not in text,"unclassified error alongside reset failure")
    else:
        require(code==0 and not errors,"unexpected reset simulator failure")
        one(text,"RESET_COMPLETED",r"RESET_COMPLETED cases=165 recovery_only=0")
    return dict(status="DUT_FAIL" if leak_cases else "PASS",cases=165,recovered=165,post_edges=len(post),
                out_valid_leak_cases=leak_cases,out_valid_leak_edges=leak_edges,
                leak_offsets=sorted({r["target"] for r in cases if r["out_valid_edges"]}),
                ready_observation_cases=ready_cases,union_observation_cases=sum(bool(r["out_valid_edges"] or r["ready_high_edges"]) for r in cases),
                coverage_bins=dict(bins),zero_target_anchors="matched witness first acceptance, reset has priority on DUT",
                rows=cases)

def reset(work, logs, coverage=False):
    label="coverage" if coverage else "reset"
    image=label+".vvp"
    compiled=compile_tb(work,logs,label+"_compile","tb_reset_matrix","tb_reset_matrix.sv",image,
                        options=["-DT2_DISPATCH_COVERAGE"] if coverage else [])
    code,text=streams(capture(work,logs,label,["vvp","-n",image,*RESET_ARGS],100))
    product_errors=("RESET_CONTROL_OR_DATA_XZ","STALE_AFTER_RESET","RECOVERY_EARLY_OUTPUT","RECOVERY_RESPONSE_TIMEOUT",
                    "RECOVERY_RESULT_MISMATCH","RECOVERY_INPUT_OR_RESULT_TIMEOUT","DUPLICATE_AFTER_RECOVERY","PREFIX_OUTPUT",
                    "RESET_INITIAL_READY_TIMEOUT")
    errors=[line for line in text.splitlines() if ERROR_LINE.match(line)]
    for reason in product_errors:
        if code==1 and len(errors)==1 and "RESET_MATRIX cases=" not in text and re.search(r"(?m)^FATAL:.*\b"+reason+r"\b",text):
            raise DutFailure(reason)
    report=parse_reset(text,code,coverage);report["compilation"]=compiled
    if coverage:
        require(len(report["coverage_bins"])==53, "DISPATCH adapter coverage incomplete")
    return report

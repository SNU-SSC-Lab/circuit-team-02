"""Local pre-signoff building blocks. No network, installs, Git writes, DRC/LVS/PEX."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from common import (GateError, check_runtime, completed, load_json, ordinary_file, require,
                    run_command, sha256, under, verify_hashes, write_json)
from intake import inspect, SOURCES
from pdk_audit import extract
from router_lef import stage_router_lef

HERE = Path(__file__).resolve().parents[1]
EXCLUDED = {'official_DRC':'NOT_EXECUTED_SCOPE_EXCLUDED', 'LVS':'NOT_EXECUTED_SCOPE_EXCLUDED',
            'PEX':'NOT_EXECUTED_SCOPE_EXCLUDED', 'signoff_STA':'NOT_EXECUTED_SCOPE_EXCLUDED',
            'manufacturing_submission':'NOT_AUTHORIZED'}

def workspace(path: Path) -> tuple[Path, dict]:
    path = path.resolve()
    ordinary_file(path/'workspace.json')
    meta = load_json(path/'workspace.json')
    verify_hashes(path/'input', meta['input_hashes'])
    inv = load_json(path/'private/pdk/inventory.json')
    verify_hashes(path/'private/pdk', {k:v['sha256'] for k,v in inv['selected_views'].items()})
    return path, meta

def attempt(work: Path, label: str) -> Path:
    parent = work/'attempts'
    parent.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=label+'-', dir=parent))

def prepare(args) -> None:
    repo = args.repo.resolve()
    require(not args.work.exists(), 'Use a new, empty workspace path')
    work = args.work.resolve()
    require(not under(work, repo) and not under(repo, work), 'Keep private EDA workspace outside the Git repository')
    require(str(work).isascii(), 'Use a new ASCII WSL/ext4 workspace; do not rename the existing project')
    identity = inspect(repo, args.expected_oid)
    work.mkdir(parents=True)
    (work/'input').mkdir()
    hashes = {}
    for rel in SOURCES:
        target = work/'input'/rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo/identity['git_source_paths'][rel], target)
        hashes[rel] = sha256(target)
        require(hashes[rel] == identity['source_sha256'][rel], 'Source changed during staging')
    pdk = extract(args.pdk_zip.resolve(), work/'private/pdk')
    tool_hashes = {p.relative_to(HERE).as_posix():sha256(p) for p in HERE.rglob('*')
                   if p.is_file() and '__pycache__' not in p.parts}
    record = {'source':identity, 'input_hashes':hashes, 'backend_tool_hashes':tool_hashes,
              'pdk_zip_sha256':pdk['pdk_zip_sha256'], 'scope':'PRE_SIGNOFF_ONLY',
              'frontend_entry':'UNRESOLVED_UNTIL_LIVE_COMMIT_AND_CONTRACT_RECONCILED',
              'excluded':EXCLUDED}
    write_json(work/'workspace.json', record)
    shutil.copyfile(HERE/'config/profile.example.json', work/'profile.json')
    print(f'WORKSPACE_CREATED {work}')
    print('No RTL approval or EDA completion is implied. Review profile.json before PnR.')

def yosys_quote(value: str | Path) -> str:
    return '"'+str(value).replace('\\','\\\\').replace('"','\\"')+'"'

def base_identity(work: Path, meta: dict) -> dict:
    return {'source_sha256':meta['input_hashes'], 'source_git_oid':meta['source']['git_oid'],
            'pdk_zip_sha256':meta['pdk_zip_sha256'], 'excluded':EXCLUDED,
            'frontend_entry':meta['frontend_entry'],
            'backend_tool_hashes_at_prepare':meta['backend_tool_hashes'],
            'backend_tool_hashes_this_run':{p.relative_to(HERE).as_posix():sha256(p)
                for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}}


def mapped_check(path: Path, pdk: dict) -> dict:
    design = load_json(path)
    require('t2_top' in design.get('modules',{}), 'Mapped top is missing')
    top = design['modules']['t2_top']
    expected = {'CLK':('input',1),'RST_N':('input',1),'IN':('input',4),'IN_VALID':('input',1),
                'IN_READY':('output',1),'OUT':('output',4),'OUT_VALID':('output',1)}
    got = {k:(v['direction'],len(v['bits'])) for k,v in top['ports'].items()}
    require(got == expected, 'Top port contract changed')
    cells = top.get('cells',{})
    require(bool(cells), 'Empty mapped design')
    counts = Counter(v['type'] for v in cells.values())
    catalog = pdk['liberty_cells']
    invalid = sorted(set(counts)-set(catalog))
    require(not invalid, 'Unmapped/unknown cells: '+','.join(invalid))
    risk = sorted(n for n in counts if n.startswith(('LATCH','TBUF')))
    require(not risk, 'Unexpected latch/tri-state cells: '+','.join(risk))
    for inst, cell in cells.items():
        require(set(cell['connections']) <= set(catalog[cell['type']]['pins']), f'Unknown cell pin: {inst}')
    area = sum(catalog[n]['area_um2']*count for n,count in counts.items())
    return {'result':'MAPPED_STRUCTURE_CHECK_COMPLETED', 'counts':dict(sorted(counts.items())),
            'cell_count':sum(counts.values()), 'cell_area_um2':area,
            'sequential_count':sum(c for n,c in counts.items() if catalog[n]['sequential']),
            'not_proven':['functional equivalence','GPIO timing','placement','manufacturability']}

def synth(args) -> None:
    work,meta = workspace(args.work)
    out = attempt(work,'synth')
    lib = work/'private/pdk/library.lib'
    rtl = [work/'input/src/rtl/t2_hamming_core.v',work/'input/src/rtl/t2_top.v']
    text = '\n'.join([
        'read_liberty -lib -ignore_miss_func '+yosys_quote(lib),
        'read_verilog '+' '.join(yosys_quote(p) for p in rtl),
        'hierarchy -check -top t2_top',
        'synth -top t2_top -flatten -noabc',
        'dfflibmap -liberty '+yosys_quote(lib),
        'abc -liberty '+yosys_quote(lib),
        'hilomap -singleton -hicell TIEHIX1 Y -locell TIELOX1 Y',
        'clean', 'check -assert',
        'tee -o area.rpt stat -liberty '+yosys_quote(lib),
        'write_verilog -noattr -noexpr t2_top.v',
        'write_json t2_top.json',''])
    (out/'synth.ys').write_text(text)
    result = run_command([args.yosys,'-s','synth.ys'],out,out/'logs','yosys',args.timeout)
    status = base_identity(work,meta)
    status['command'] = result
    try:
        completed(result)
        status['mapped_structure'] = mapped_check(out/'t2_top.json',load_json(work/'private/pdk/inventory.json'))
        status['artifacts'] = {p.name:sha256(p) for p in (out/'t2_top.v',out/'t2_top.json',out/'area.rpt')}
        status['result']='MAPPED_CANDIDATE_NOT_RELEASED'
    except Exception as exc:
        status['result']='FAILED_OR_BLOCKED'; status['error']=str(exc)
        write_json(out/'result.json',status)
        raise
    write_json(out/'result.json',status)
    workspace(work)  # Detect accidental mutation of staged inputs/PDK.
    print(out)

def marker_check(stdout: str, stderr: str, expected: int) -> None:
    markers = re.findall(r'^PASS\s*:\s*(\d+)\s+results checked\s*$',stdout,re.M)
    require(markers == [str(expected)], 'Missing/duplicate/wrong-count TB completion marker')
    require(not re.search(r'\b(?:ERR|FAIL|FATAL|ERROR)\b',stdout+'\n'+stderr,re.I), 'TB/tool reported failure')

def regression(args) -> None:
    work,meta=workspace(args.work)
    out=attempt(work,'regression')
    files=[work/'input/src/tb/tb_t2_top.v']
    origin='RTL_BASELINE_TB_SCOPE_ONLY'
    if args.netlist:
        ordinary_file(args.netlist)
        require(under(args.netlist,work), 'Netlist must be an explicit artifact in this private workspace')
        files.append(args.netlist.resolve())
        if args.model == 'official':
            files.append(work/'private/pdk/official_cells.v')
            origin='OFFICIAL_MODEL_REGRESSION_NOT_SIGNOFF'
        else:
            script='read_liberty -ignore_miss_func '+yosys_quote(work/'private/pdk/library.lib')+'\nwrite_verilog -noattr liberty_functional.v\n'
            (out/'models.ys').write_text(script)
            generated=run_command([args.yosys,'-s','models.ys'],out,out/'logs','models',args.timeout)
            completed(generated)
            files.append(out/'liberty_functional.v')
            origin='LIBERTY_LOGICAL_CONSISTENCY_ONLY_NOT_FOUNDRY_MODEL_SIGNOFF'
    else:
        files += [work/'input/src/rtl/t2_hamming_core.v',work/'input/src/rtl/t2_top.v']
    manifest={str(p.relative_to(work)):sha256(p) for p in files}
    record=base_identity(work,meta)
    record.update({'model_scope':origin,'inputs':manifest,'expected_results':args.expected,'quick':args.quick})
    try:
        compiled=run_command([args.iverilog,'-g2012','-Wall','-s','tb_t2_top','-o','sim.vvp',*[str(p) for p in files]],out,out/'logs','compile',args.timeout)
        completed(compiled)
        command=[args.vvp,'-n','sim.vvp']+(['+quick'] if args.quick else [])
        executed=run_command(command,out,out/'logs','simulate',args.timeout)
        completed(executed)
        marker_check((out/'logs/simulate.stdout.txt').read_text(errors='replace'),(out/'logs/simulate.stderr.txt').read_text(errors='replace'),args.expected)
        record['result']='EXISTING_TB_ASSERTIONS_PASS_NOT_RESET_CERTIFICATION'
    except Exception as exc:
        record['result']='FAILED_OR_BLOCKED';record['error']=str(exc)
        write_json(out/'result.json',record);raise
    write_json(out/'result.json',record)
    workspace(work)
    print(out)

def number(value, name: str, *, positive=False, nonnegative=False) -> float:
    require(isinstance(value,(int,float)) and not isinstance(value,bool), 'Set numeric '+name)
    require(math.isfinite(value), 'Nonfinite '+name)
    if positive: require(value>0,'Positive '+name+' required')
    if nonnegative: require(value>=0,'Nonnegative '+name+' required')
    return float(value)

def validate_profile(profile: dict, stop: str) -> None:
    require(profile.get('top')=='t2_top','Top must remain t2_top')
    require(profile.get('review',{}).get('platform_import_reviewed') is True,'Review official LEF import/adapter first')
    require(profile.get('review',{}).get('geometry_source'),'Record geometry source')
    geom=profile['geometry']
    die=geom['die_um'];core=geom['core_um']
    require(len(die)==4 and len(core)==4,'Four coordinates required')
    for i,v in enumerate(die+core):number(v,f'coordinate {i}')
    require(die[0] <= core[0] < core[2] <= die[2] and die[1] <= core[1] < core[3] <= die[3], 'Core outside die/empty')
    require(core[2]-core[0] <= 1000 and core[3]-core[1] <= 1000, 'Core exceeds provisional 1mm planning box; reconcile actual pad aperture')
    for length, pitch in [(core[2]-core[0],3.2),(core[3]-core[1],36.0)]:
        require(abs(length/pitch-round(length/pitch))<1e-6,'Core size must align to official site')
    for v in die+core:require(abs(v/0.01-round(v/0.01))<1e-5,'Coordinate is off the 0.01um grid')
    density=number(geom['placement_density'],'placement density',positive=True)
    require(density<0.8,'Excessive default density; review separately')
    require(profile['review'].get('well_tie_strategy'),'Document cell well/substrate tie strategy')
    timing=profile['timing']
    require(number(timing['clock_period_ns'],'clock period',positive=True)==100.0,'Clock contract is 100ns; do not relax')
    for k in ['uncertainty_ns','input_max_ns','input_min_ns','output_max_ns','output_min_ns','input_transition_ns','output_load_pf']:
        number(timing[k],k,nonnegative=True)
    require(timing['input_max_ns'] >= timing['input_min_ns'] and timing['output_max_ns'] >= timing['output_min_ns'],'Timing min/max swapped')
    require(timing.get('assumption_note'),'State provisional I/O timing/load basis')
    require(profile['review'].get('pdn_source'),'Record PDN geometry/source and rail polarity')
    for k,v in profile['pdn'].items(): number(v,'pdn '+k,nonnegative=k.endswith('offset_um'),positive=not k.endswith('offset_um'))
    require(set(profile['pdn']) == {'rail_width_um','vertical_width_um','vertical_pitch_um','vertical_spacing_um','vertical_offset_um','horizontal_width_um','horizontal_pitch_um','horizontal_spacing_um','horizontal_offset_um'}, 'PDN keys incomplete')
    if stop in ('cts','route'):
        rc=profile['wire_rc']
        for k in ['signal_res_ohm_per_um','signal_cap_pf_per_um','clock_res_ohm_per_um','clock_cap_pf_per_um']:
            number(rc[k],k,positive=True)
        require(rc.get('source_note') and rc.get('units_verified') is True,'Document RC estimate and units; no foreign/zero RC')
    if stop == 'route':
        layers=profile.get('routing_layer_rc',{})
        require(set(layers)=={'MET1','MET2','MET3'},'Layer RC required for global-routing estimates')
        for name, entry in layers.items():
            number(entry['res_ohm_per_um'],name+' resistance',positive=True)
            number(entry['cap_pf_per_um'],name+' capacitance',positive=True)
            require(entry.get('source_note'),'Record layer RC source/estimate: '+name)
        require(profile.get('via_rc_note'),'Record via resistance model or explicit estimation limitation')


def scalar_tcl(value) -> str:
    if isinstance(value,(int,float)) and not isinstance(value,bool):return str(value)
    require(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.-]+',value) is not None,'Unsafe Tcl scalar')
    return value

def write_platform(out: Path, profile: dict, work: Path) -> None:
    geom=profile['geometry'];rc=profile['wire_rc'];tim=profile['timing']
    values={'top':'t2_top','site':'core','density':geom['placement_density'],
            'threads':min(4,max(1,int(profile.get('threads',4)))),
            'clock_period_ns':tim['clock_period_ns'],
            **{'pdn_'+k:v for k,v in profile['pdn'].items()},
            **{k:v for k,v in tim.items() if k!='assumption_note'},
            **{k:v for k,v in rc.items() if k not in ('source_note','units_verified') and v is not None}}
    for layer,entry in profile.get('routing_layer_rc',{}).items():
        require(layer in ('MET1','MET2','MET3'),'Unexpected routing layer')
        for kind in ('res_ohm_per_um','cap_pf_per_um'):
            if entry[kind] is not None:values['layer_'+layer+'_'+kind]=entry[kind]
    lines=['# Generated numeric configuration. Original JSON retains assumptions.']
    values['padding_sites']=int(geom.get('padding_sites',0))
    require(0 <= values['padding_sites'] <= 4,'Placement padding must be 0 through 4 sites')
    for key,val in values.items():lines.append(f'set cfg({key}) {scalar_tcl(val)}')
    for key,val in [('die_um',geom['die_um']),('core_um',geom['core_um'])]:
        lines.append(f'set cfg({key}) {{{" ".join(scalar_tcl(x) for x in val)}}}')
    (out/'platform.tcl').write_text('\n'.join(lines)+'\n')
    for fn in ('flow.tcl','constraints.tcl','pdn.tcl','db_inventory.tcl','route_from_def.tcl'):
        shutil.copyfile(HERE/'tcl'/fn,out/fn)
    (out/'private').mkdir()
    for fn in ('library.lib','cells.lef'):
        shutil.copyfile(work/'private/pdk'/fn,out/'private'/fn)
    receipt = stage_router_lef(work/'private/pdk/tech.lef',out/'private/tech.lef')
    write_json(out/'router_lef_receipt.json',receipt)

def pnr(args) -> None:
    work,meta=workspace(args.work)
    require(under(args.netlist,work),'Explicit synth netlist must be inside this workspace')
    ordinary_file(args.netlist)
    profile=load_json(args.profile)
    validate_profile(profile,args.stop)
    out=attempt(work,'pnr-'+args.stop)
    write_json(out/'profile.json',profile)
    write_platform(out,profile,work)
    shutil.copyfile(args.netlist,out/'mapped.v')
    env=os.environ.copy();env['T2_STOP']=args.stop
    env['T2_SPLIT_DETAIL']='1' if args.router and args.stop == 'route' else '0'
    require(1 <= args.router_iterations <= 64,'Router iteration range is 1..64')
    env['T2_DETAIL_ITER']=str(args.router_iterations)
    result=run_command([args.openroad,'-exit','flow.tcl'],out,out/'logs','openroad',args.timeout,env=env)
    rec=base_identity(work,meta)
    rec.update({'requested_stop':args.stop,'profile_sha256':sha256(args.profile),
                'input_netlist_sha256':sha256(args.netlist),'command':result,
                'gpio_pad_status':'NOT_IMPLEMENTED_BY_THIS_CORE_FLOW',
                'parasitics':'ESTIMATE_ONLY_NO_EXTRACTION',
                'result':'FAILED_OR_BLOCKED'})
    try:
        completed(result)
        if env['T2_SPLIT_DETAIL']=='1':
            detail=run_command([args.router,'-exit','route_from_def.tcl'],out,out/'logs','detail',args.timeout,env=env)
            rec['detail_command']=detail
            completed(detail)
        require((out/(args.stop+'.odb')).is_file(),'Requested checkpoint missing')
        require((out/'stage_done.txt').is_file(),'Missing stage completion record')
        require((out/'stage_done.txt').read_text().strip()==args.stop,'Wrong stage marker')
        rec['result']='CORE_TOOL_RUN_COMPLETED_PENDING_CONNECTIVITY_AND_FUNCTION_REVIEW'
        rec['artifacts']={p.name:sha256(p) for p in out.iterdir() if p.is_file()}
    except Exception as exc:
        rec['error']=str(exc);write_json(out/'result.json',rec);raise
    write_json(out/'result.json',rec)
    workspace(work)
    print(out)

def main():
    check_runtime()
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('prepare');q.add_argument('--repo',type=Path,required=True);q.add_argument('--expected-oid',required=True,help='Full Git OID of the selected DUT checkout');q.add_argument('--pdk-zip',type=Path,required=True);q.add_argument('--work',type=Path,required=True);q.set_defaults(func=prepare)
    q=sub.add_parser('synth');q.add_argument('--work',type=Path,required=True);q.add_argument('--yosys',default='yosys');q.add_argument('--timeout',type=int,default=900);q.set_defaults(func=synth)
    q=sub.add_parser('regress');q.add_argument('--work',type=Path,required=True);q.add_argument('--netlist',type=Path);q.add_argument('--model',choices=('liberty','official'),default='liberty');q.add_argument('--expected',type=int,required=True);q.add_argument('--quick',action='store_true');q.add_argument('--yosys',default='yosys');q.add_argument('--iverilog',default='iverilog');q.add_argument('--vvp',default='vvp');q.add_argument('--timeout',type=int,default=1200);q.set_defaults(func=regression)
    q=sub.add_parser('pnr');q.add_argument('--work',type=Path,required=True);q.add_argument('--netlist',type=Path,required=True);q.add_argument('--profile',type=Path,required=True);q.add_argument('--stop',choices=('floorplan','placement','cts','route'),default='route');q.add_argument('--openroad',default='openroad');q.add_argument('--timeout',type=int,default=3600);q.set_defaults(func=pnr)
    q.add_argument('--router',help='Optional separate detailed-router binary with MET1 planar access support')
    q.add_argument('--router-iterations',type=int,default=40)
    args=p.parse_args()
    try:args.func(args)
    except (GateError,ValueError,OSError,KeyError) as exc:
        print('BLOCKED_OR_FAILED: '+str(exc),file=sys.stderr)
        sys.exit(2)

if __name__=='__main__':main()

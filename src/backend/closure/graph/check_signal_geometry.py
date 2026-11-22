"""Check streamed core routing geometry against DEF terminals and source cell GDS.

This is an interconnect implementation check, with no device extraction. Use a
new output directory. A physical finding returns exit 1; input errors return 2.
"""
import argparse
from collections import Counter,defaultdict
from dataclasses import dataclass
import hashlib,json,sys,time
from pathlib import Path
from mask_geometry import (CONDUCTORS,CUTS,METALS,Grid,Library,Union,area,contains,
                           intersect,placements,point,rectangles,transform)
from route_labels import Routes,parse_lef,path_key

def sha(path):
    with Path(path).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def emit(path,data):
    with path.open('x',encoding='utf8',newline='\n') as f:
        json.dump(data,f,indent=2,ensure_ascii=False);f.write('\n')

@dataclass(slots=True)
class Shape:
    layer:int
    box:tuple
    owner:str
    source:str

class Graph:
    def __init__(self,details=True):
        self.shapes=[];self.index=Grid()
        self.all=Union();self.owned=Union()
        self.details=details;self.contacts=defaultdict(list);self.isolated_tangent=Counter()
        self.via_sides=defaultdict(set)

    def add(self,layer,box,owner,source):
        if not area(box): raise ValueError('Empty conductor '+str((layer,box,source)))
        idx=self.all.add();self.owned.add()
        item=Shape(layer,box,owner,source)
        self.shapes.append(item)
        for other in (layer,layer-1,layer+1):
            if other not in CONDUCTORS:continue
            for j in self.index.nearby(other,box):
                prev=self.shapes[j];hit=intersect(box,prev.box)
                x=hit[2]-hit[0];y=hit[3]-hit[1]
                if min(x,y)<0: continue
                if other!=layer and min(x,y)==0:continue
                tangent=(x==0 and y==0)
                if tangent and self.details and owner!=prev.owner:
                    self.isolated_tangent[(layer,)+tuple(sorted((owner,prev.owner)))]+=1
                if other!=layer:
                    if layer in CUTS: self.via_sides[idx].add(other)
                    else: self.via_sides[j].add(layer)
                self.all.join(idx,j)
                if owner==prev.owner and not tangent:
                    self.owned.join(idx,j)
                if (self.details and owner!=prev.owner and not tangent and
                    not(owner.startswith('!') and prev.owner.startswith('!'))):
                    a=(owner,source);b=(prev.owner,prev.source)
                    key=(*min(a,b),*max(a,b),min(layer,other),max(layer,other))
                    self.contacts[key].append(hit)
        self.index.add(layer,box,idx)
        return idx

    def anchors(self,layer,at):
        q=(*at,*at)
        return [i for i in self.index.nearby(layer,q) if contains(self.shapes[i].box,at)]

def local_master(name,lib,lef):
    solids,labels=lib.flattened(name)
    g=Graph(details=False)
    for layer,box in solids:g.add(layer,box,'',name)
    ports=lef[name][1];group_names=defaultdict(set);anchors=defaultdict(list);warnings=[]
    for layer,label,at in labels:
        ids=g.anchors(layer,at)
        if label not in ports:
            continue
        if not ids: raise ValueError('Official label outside drawn metal '+name+'/'+label)
        if not any(l==layer and contains(b,at) for l,b in ports[label]):
            warnings.append({'name':label,'layer':layer,'xy_nm':at,'reason':'anchor outside LEF access'})
        for i in ids: group_names[g.all.root(i)].add(label)
        anchors[label].append((layer,at))
    if set(ports)!=set(anchors):
        raise ValueError('Missing official conducting pin labels '+name+' '+str(set(ports)-set(anchors)))
    if any(len(v)!=1 for v in group_names.values()):
        raise ValueError('Distinct master pins conduct in the raw metal '+name+' '+str(group_names))
    owned=[]
    for i,(layer,box) in enumerate(solids):
        group=g.all.root(i)
        names=group_names.get(group,set())
        owned.append((layer,box,next(iter(names)) if names else None,group))
    return owned,anchors,warnings

def geometry_union_area(boxes):
    xs=sorted({v for q in boxes for v in (q[0],q[2])})
    total=0
    for a,b in zip(xs,xs[1:]):
        ys=sorted((q[1],q[3]) for q in boxes if q[0]<b and q[2]>a and q[3]>q[1])
        tail=None;covered=0
        for lo,hi in ys:
            if tail is None:covered=hi-lo
            else:covered+=max(0,hi-max(tail,lo))
            tail=hi if tail is None else max(tail,hi)
        total+=(b-a)*covered
    return total

def key_string(key):
    return json.dumps(key,separators=(',',':'))

def analyze(args,dir_out):
    dir_out.mkdir(parents=True,exist_ok=False)
    raw=Library(args.gds);ref=Library(args.cell_gds);lef=parse_lef(args.cell_lef)
    routes=Routes(args.route_def,lef)
    if routes.top not in raw.cells:raise ValueError('DEF/GDS top identity mismatch')
    design_roots=set(raw.cells)-{e.name for elements in raw.cells.values() for e in elements if e.kind in (10,11)}
    if design_roots!={routes.top}:
        raise ValueError('Expected one matching GDS root, observed '+str(sorted(design_roots)))
    signal_ends=[ends for net,ends in routes.ends.items() if routes.use[net] not in ('POWER','GROUND')]
    if not routes.components or not any(len(ends)>=2 for ends in signal_ends):
        raise ValueError('Core check requires at least one placed cell and one multipin clock or signal')
    graph=Graph();anchors=defaultdict(list);cellinfo={};master_warnings=[]
    observed_members=set();observed_paths=Counter();observed_vias=Counter()
    unexplained=[];which_path={};which_via={};top_pins=defaultdict(list)
    for e in raw.cells[routes.top]:
        if e.kind in (10,11):
            for t in placements(e):
                key=e.name,t
                if key in routes.members:
                    inst=routes.members[key]
                    if inst in observed_members: raise ValueError('Repeated GDS component '+inst)
                    observed_members.add(inst)
                    if e.name not in cellinfo:
                        src,txt=ref.flattened(e.name);ss,ll=raw.flattened(e.name)
                        if Counter(src)!=Counter(ss) or Counter(txt)!=Counter(ll):raise ValueError('Master GDS mismatch '+e.name)
                        cellinfo[e.name]=local_master(e.name,ref,lef)
                        master_warnings.extend(dict(w,master=e.name) for w in cellinfo[e.name][2])
                    solids,labels,_=cellinfo[e.name]
                    for layer,b,pin,group in solids:
                        ep=(inst,pin);owner=routes.pin_net.get(ep,'!'+inst+'/'+(pin or str(group)))
                        graph.add(layer,transform(t,b),owner,'cell/'+inst+'/'+(pin or str(group)))
                    for pin,ls in labels.items():
                        anchors[(inst,pin)].extend((l,point(t,at)) for l,at in ls)
                else:
                    relative=e.name.removeprefix('VIA_')
                    k=relative,(t[4],t[5])
                    owners=routes.vias.get(k)
                    if not owners:
                        if e.name in ref.cells:raise ValueError('Unexpected instance location/orientation '+str(key))
                        raise ValueError('Unowned GDS via/reference '+str(key))
                    i=observed_vias[k];observed_vias[k]+=1
                    if i>=len(owners):raise ValueError('Extra via instance '+str(k))
                    if len(set(owners))>1:
                        unexplained.append(dict(reason='coincident via references have multiple DEF owners',center_nm=k[1],owners=owners))
                    owner=owners[i];source=f'via/{owner}/{relative}@{t[4]},{t[5]}'
                    which_via[(owner,k)]=e
                    solid,lab=raw.flattened(e.name)
                    for l,b in solid:graph.add(l,transform(t,b),owner,source)
        elif e.layer in METALS and e.typ==0 and e.kind==9:
            k=path_key(e.layer,e.xy);owners=routes.paths.get(k)
            if not owners: raise ValueError('DEF has no associated GDS path '+str(k))
            i=observed_paths[k];observed_paths[k]+=1
            if i>=len(owners):raise ValueError('Extra GDS path '+str(k))
            if len(set(owners))>1:
                unexplained.append(dict(reason='coincident paths have multiple DEF owners',centerline_nm=k,owners=owners))
            owner=owners[i];source=f'path/{owner}/{e.start}'
            which_path.setdefault(owner,[]).append((e,k))
            for b in rectangles(e):graph.add(e.layer,b,owner,source)
        elif e.layer in METALS and e.typ==2:
            top_pins[e.layer].extend(rectangles(e))
        elif e.layer in CONDUCTORS and e.typ==0 and e.kind!=12:
            raise ValueError('Unattributed top-level conductive element '+str((e.kind,e.layer)))
    if set(routes.components)-observed_members:raise ValueError('Missing placed GDS instances')
    if not any(observed_paths.values()):
        raise ValueError('No streamed core signal or power route paths to check')
    incomplete_paths=[(k,len(owners)-observed_paths[k],owners) for k,owners in routes.paths.items() if observed_paths[k]!=len(owners)]
    incomplete_vias=[(k,len(owners)-observed_vias[k],owners) for k,owners in routes.vias.items() if observed_vias[k]!=len(owners)]

    endpoints={};global_names=defaultdict(set);net_stats={};port_not_streamed=[]
    for pin,(net,ports) in routes.ports.items():
        hits=set()
        for layer,b in ports:
            if b not in top_pins[layer]:
                port_not_streamed.append([pin,layer,b])
            for i in graph.index.nearby(layer,b):
                if area(intersect(b,graph.shapes[i].box)):hits.add(i)
        endpoints[('PIN',pin)]=sorted(hits)
    for ep,ls in anchors.items():
        if ep not in routes.pin_net:continue
        ids={i for layer,at in ls for i in graph.anchors(layer,at)}
        endpoints[ep]=sorted(ids)
    no_coverage=[];open_nets=[];suspect_pins=[]
    for net,eps in sorted(routes.ends.items()):
        own_sets=[];global_sets=[];pin_details={}
        for ep in sorted(eps):
            ids=endpoints.get(ep,[])
            own={graph.owned.root(i) for i in ids if graph.shapes[i].owner==net}
            glob={graph.all.root(i) for i in ids}
            if not own:no_coverage.append([net,*ep])
            if len(own)!=1 or len(glob)!=1:
                suspect_pins.append([net,*ep,sorted(own),sorted(glob)])
            for n in glob:global_names[n].add(net)
            own_sets.append(own);global_sets.append(glob)
            pin_details['/'.join(ep)]={'owned':sorted(own),'global':sorted(glob)}
        reached=bool(own_sets) and all(len(v)==1 for v in own_sets) and bool(set.intersection(*own_sets))
        if not reached:open_nets.append(net)
        net_stats[net]={'use':routes.use[net],'endpoints':pin_details,'owner_reaches_all':reached,
                        'owned_groups':sorted(set.union(set(),*own_sets)),'global_groups':sorted(set.union(set(),*global_sets))}
    components={str(k):sorted(v) for k,v in global_names.items() if len(v)>1}
    missing_sides=[dict(layer=s.layer,box_nm=s.box,source=s.source) for i,s in enumerate(graph.shapes) if s.layer in CUTS and graph.via_sides[i]!={s.layer-1,s.layer+1}]
    collisions=[];contacts_other=[];witness=[]
    for k,bs in sorted(graph.contacts.items()):
        a,src,b,dst,l1,l2=k
        row=dict(net_a=a,element_a=src,net_b=b,element_b=dst,layers=[l1,l2],contact_boxes_nm=sorted(set(bs)),overlap_nm2=geometry_union_area(bs))
        if a.startswith('!') or b.startswith('!'):contacts_other.append(row)
        else:collisions.append(row)
        if {a,b}=={'_113_','_134_'} and 'cell/_312_/Y' in (src,dst) and (src.startswith('path/_113_/') or dst.startswith('path/_113_/')):
            witness.append(row)
    open_signals=[net for net in open_nets if routes.use[net] not in ('GROUND','POWER')]
    short_nets=sorted({r[n] for r in collisions for n in ('net_a','net_b')})
    stats={'status':'PHYSICAL_FINDINGS' if open_nets or collisions or contacts_other or components or missing_sides or port_not_streamed or incomplete_paths or incomplete_vias or unexplained or master_warnings or graph.isolated_tangent else 'IMPLEMENTATION_INTERCONNECT_CHECK_PASS',
           'conductive_rectangles':len(graph.shapes),'verified_standard_instances':len(observed_members),'verified_masters':sorted(cellinfo),
           'routed_paths':sum(observed_paths.values()),'via_references':sum(observed_vias.values()),'all_nets':len(routes.ends),
           'regular_signal_and_clock_nets':sum(1 for n in routes.ends if routes.use[n] not in ('GROUND','POWER')),
           'signal_and_clock_endpoint_count':sum(len(e) for n,e in routes.ends.items() if routes.use[n] not in ('GROUND','POWER')),
           'pg_endpoint_count':sum(len(e) for n,e in routes.ends.items() if routes.use[n] in ('GROUND','POWER')),
           'unbound_declared_cell_pins':len(routes.unconnected),'open_signal_nets':open_signals,'open_pg_nets':sorted(set(open_nets)-set(open_signals)),
           'nets_with_unexpected_direct_contacts':short_nets,'unique_direct_net_pairs':len({(r['net_a'],r['net_b']) for r in collisions}),
           'direct_cross_owner_element_pairs':len(collisions),'direct_contacts_to_unassigned_islands':len(contacts_other),'global_mixed_net_components':len(components),
           'uncovered_endpoints':no_coverage,'ambiguous_or_unreachable_endpoints':suspect_pins,'via_side_failures':len(missing_sides),
           'missing_paths':incomplete_paths,'missing_vias':incomplete_vias,'streamed_port_region_mismatch':port_not_streamed,'master_label_warnings':master_warnings,'ambiguous_attribution':unexplained,
           'corner_only_cross_owner_contacts':sum(graph.isolated_tangent.values()),'exact_MUX_witness':witness,
           'power_reachability':{n:dict(net_stats[n],endpoints=len(routes.ends[n])) for n in net_stats if routes.use[n] in ('GROUND','POWER')},
           'limitations':['Mask-level MET1/MET2/MET3 and VIA1/VIA2 connectivity only; device, substrate/well, package and board behavior outside this checker.','A DEF endpoint is anchored by the original cell metal text physically intersecting its named port; unlabelled internal metal is retained and reported on contact. Cell semantics are never inferred through transistors.','The net-owned graph joins drawn conductive surfaces by area or a shared positive-length edge and joins cuts to metal only on positive area. A second all-metal graph also joins corner tangencies conservatively.','Empty or metadata-only DEF nets are reported separately from nets with endpoints.']}
    stats['empty_declared_nets']=sorted(set(routes.use)-set(routes.ends));stats['unbound_pin_names']=sorted(routes.unconnected)
    emit(dir_out/'summary.json',stats);emit(dir_out/'nets.json',net_stats)
    emit(dir_out/'contacts.json',dict(design_nets=collisions,unassigned_cell_islands=contacts_other,mixed_components=components,via_side_failures=missing_sides,corner_touch_pairs=list((list(k),v) for k,v in sorted(graph.isolated_tangent.items()))))
    emit(dir_out/'inputs.json',dict(top=routes.top,inputs={n:{'name':Path(val).name,'bytes':Path(val).stat().st_size,'sha256':sha(val)} for n,val in vars(args).items() if n in ('gds','route_def','cell_lef','cell_gds','odb','netlist','sdc') and val is not None},unbound_control_files=[n for n in ('odb','netlist','sdc') if getattr(args,n,None) is None]))
    return stats,raw,routes,which_path,which_via

def run_control(args,root,baseline):
    stats,lib,routes,paths,vias=baseline
    for pin,(net,port_shapes) in routes.ports.items():
        if routes.use[net] in ('GROUND','POWER') or net in stats['open_signal_nets'] or len(routes.ends[net])!=2:continue
        for candidate,k in paths.get(net,()):
            for layer,box in port_shapes:
                if layer!=candidate.layer or not any(area(intersect(box,b)) for b in rectangles(candidate)):continue
                for at in candidate.xy:
                    if contains(box,at):continue
                    selected=next(((vk,v) for (owner,vk),v in vias.items() if owner==net and vk[1]==at and v.kind==10),None)
                    if not selected:continue
                    vk,ref=selected
                    damaged=root/'removed_terminal_via.gds'
                    with damaged.open('xb') as f:f.write(lib.data[:ref.start]+lib.data[ref.end:])
                    import copy
                    test=copy.copy(args);test.gds=damaged
                    out,*_=analyze(test,root/'negative_readback')
                    if net not in out['open_signal_nets'] or net in stats['open_signal_nets']:
                        raise ValueError('Removing a terminal via did not create a separately detected owned-net open')
                    if not out['missing_vias'] or out['uncovered_endpoints']!=stats['uncovered_endpoints']:
                        raise ValueError('Open detector expected all pins still covered and one removed GDS via')
                    resp={'status':'EXPECTED_OPEN_DETECTED','net':net,'terminal':pin,'removed_via':vk,'removed_GDS_byte_range':[ref.start,ref.end],
                          'source_sha256':sha(args.gds),'damaged_sha256':sha(damaged),'original_open_signal_count':len(stats['open_signal_nets']),
                          'mutated_open_signal_count':len(out['open_signal_nets']),'original_covered_pin_count_unchanged':True}
                    emit(root/'negative_control.json',resp)
                    return resp
    raise ValueError('No two-endpoint port with a removable terminal via')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ('gds','def','cell-lef','cell-gds','out','odb','netlist','sdc'):
        p.add_argument('--'+flag,type=Path,dest='route_def' if flag=='def' else flag.replace('-','_'),required=flag not in ('odb','netlist','sdc'))
    p.add_argument('--negative-control',action='store_true')
    args=p.parse_args();start=time.time();args.out.mkdir(parents=True,exist_ok=False)
    try:
        data=analyze(args,args.out/'baseline')
        if args.negative_control: run_control(args,args.out,data)
        s=data[0];print(json.dumps({k:s[k] for k in ('status','regular_signal_and_clock_nets','signal_and_clock_endpoint_count','unique_direct_net_pairs','open_signal_nets','global_mixed_net_components','routed_paths','via_references')},ensure_ascii=True))
        return int(s['status']!='IMPLEMENTATION_INTERCONNECT_CHECK_PASS')
    finally:
        emit(args.out/'execution.json',{'argv':sys.argv,'cwd':str(Path.cwd()),'python':sys.version,'start_unix':start,'elapsed_s':time.time()-start,'source':{n:sha(Path(__file__).with_name(n)) for n in ('check_signal_geometry.py','route_labels.py','mask_geometry.py')}})

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,RuntimeError,KeyError) as error:
        print(f'GRAPH_INPUT_OR_CHECK_ERROR: {type(error).__name__}: {error}',file=sys.stderr);sys.exit(2)

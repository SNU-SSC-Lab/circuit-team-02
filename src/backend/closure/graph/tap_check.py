"""Mask-level rail/contact/body evidence and conservative tap-distance screening.

No transistors or parasitics are extracted. The distance lower bound uses all
of each active polygon intersecting POLY1; the upper bound uses gate overlap.
The search is restricted to the same connected drawn NWELL. For the p-side
only the complement of drawn NWELL inside the placed region is available.
"""
from pathlib import Path
from collections import defaultdict,Counter
from math import sqrt,ceil,hypot
import argparse,json,time,re
from check_signal_geometry import local_master,sha,emit
from mask_geometry import (Library,rectangles,Grid,Union,intersect,area,contains,
                           point,placements,transform,bounds)
from route_labels import Routes,parse_lef

def raw_polys(cell,layer):
    return [list(rectangles(e)) for e in cell if e.layer==layer and e.typ==0 and e.kind in (8,45,9)]
def rects(cell,layer):return [b for s in raw_polys(cell,layer) for b in s]
def clips(q,shapes):return [b for p in shapes if area(b:=intersect(q,p))]
def difference(q,shapes):
    rows=[q]
    for s in shapes:
        nxt=[]
        for b in rows:
            v=intersect(b,s)
            if not area(v):nxt.append(b);continue
            x,y,X,Y=b;u,w,U,W=v
            nxt.extend(t for t in ((x,y,X,w),(x,W,X,Y),(x,w,u,W),(U,w,X,W)) if area(t))
        rows=nxt
    return rows

def by_master(ref,lef,name):
    cell=ref.cells[name]
    if any(e.kind in (10,11) for e in cell):raise ValueError('Nested device macro unsupported')
    wells=rects(cell,2);pw=rects(cell,3)
    if pw:raise ValueError('Actual explicit PWELL: add qualified PWELL component handling')
    nsd=rects(cell,14);psd=rects(cell,15);poly=rects(cell,12)
    ss,_,_=local_master(name,ref,lef)
    pmetal={pin:[b for layer,b,p,_ in ss if layer==32 and p==pin] for pin in ('VDD','VSS')}
    taps=defaultdict(list);devices=defaultdict(list);gates=defaultdict(list);contacts=defaultdict(list)
    allactive=raw_polys(cell,11)
    for act in allactive:
        gr=[c for q in act for c in clips(q,poly)]
        if gr:
            for side,op in [('N',clips),('P',difference)]:
                active_in_side=[c for q in act for c in op(q,wells)]
                gate_in_side=[c for q in gr for c in op(q,wells)]
                if gate_in_side:
                    devices[side].extend(active_in_side);gates[side].extend(gate_in_side)
        for side,implants,op in [('N',nsd,clips),('P',psd,difference)]:
            taps[side].extend(s for a in act for implanted in clips(a,implants) for s in op(implanted,wells))
    for side,metal in [('N','VDD'),('P','VSS')]:
        for con in rects(cell,31):
            # Count only CONT over the tap's active+implant region, and verify
            # its entire area belongs to that tap and to the expected PG metal.
            if clips(con,taps[side]):
                all_tap=not difference(con,taps[side]);all_rail=not difference(con,pmetal[metal])
                contacts[side].append((con,all_tap,all_rail))
    return dict(wells=wells,pwell_drawn=len(pw),taps=taps,active_devices=devices,gates=gates,contacts=contacts)

class Components:
    def __init__(self,boxes):
        self.grid=Grid(24000);self.uu=Union();self.boxes=boxes
        for i,q in enumerate(boxes):
            self.uu.add()
            for j in self.grid.nearby(0,q):
                hit=intersect(q,boxes[j]);dx=hit[2]-hit[0];dy=hit[3]-hit[1]
                if min(dx,dy)>=0 and max(dx,dy)>0:self.uu.join(i,j)
            self.grid.add(0,q,i)
    def group(self,q):
        ids={self.uu.root(i) for i in self.grid.nearby(0,q) if area(intersect(self.boxes[i],q))}
        if len(ids)!=1:raise ValueError('Ambiguous well region '+str((q,ids)))
        return ids.pop()

class Distance:
    def __init__(self,boxes,regions):
        self.grid=Grid(24000);self.rects=[];self.groups=set()
        for q in boxes:
            component=regions.group(q)
            self.grid.add(component,q,len(self.rects));self.rects.append(q);self.groups.add(component)
    def measure(self,x,y,g):
        if g not in self.groups:return float('inf')
        radius=26000
        while True:
            hits=self.grid.nearby(g,(x-radius,y-radius,x+radius,y+radius))
            ds=[]
            for i in hits:
                b=self.rects[i]
                dx=max(b[0]-x,0,x-b[2]);dy=max(b[1]-y,0,y-b[3]);ds.append(dx*dx+dy*dy)
            if ds and min(ds)<=radius*radius:return sqrt(min(ds))
            radius*=2

def p_domain(box,wells):
    xs0,y0,xs1,y1=box
    ys=sorted({y0,y1,*[max(y0,min(y1,v)) for b in wells for v in (b[1],b[3])]})
    result=[]
    for a,b in zip(ys,ys[1:]):
        occupied=sorted(set((max(xs0,w[0]),min(xs1,w[2])) for w in wells if w[1]<b and w[3]>a and w[2]>xs0 and w[0]<xs1))
        left=xs0
        for edge,end in occupied:
            if edge>left:result.append((left,a,edge,b))
            left=max(left,end)
        if left<xs1:result.append((left,a,xs1,b))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('gds','route-def','cell-gds','cell-lef','graph-report','out'):p.add_argument('--'+n,type=Path,required=True)
    args=p.parse_args();args.out.mkdir(parents=True,exist_ok=False)
    gds=Library(args.gds);ref=Library(args.cell_gds);lef=parse_lef(args.cell_lef);route=Routes(args.route_def,lef)
    graph=json.loads(args.graph_report.read_text())
    proof=json.loads(args.graph_report.with_name('inputs.json').read_text())
    assert proof['inputs']['gds']['sha256']==sha(args.gds) and proof['inputs']['route_def']['sha256']==sha(args.route_def)
    assert all(graph['power_reachability'][n]['owner_reaches_all'] for n in ('VDD','VSS'))
    masters={};wells=set();edges=[];taps={'N':set(),'P':set()};dev={'N':set(),'P':set()};gate={'N':set(),'P':set()};contacts=defaultdict(set);failures=[];per=defaultdict(dict)
    for (name,t),inst in route.members.items():
        if name not in masters:masters[name]=by_master(ref,lef,name)
        d=masters[name];size=lef[name][0];edges.append(transform(t,(0,0,*size)))
        wells.update(transform(t,b) for b in d['wells'])
        for side in ('N','P'):
            for target,source in [(taps,'taps'),(dev,'active_devices'),(gate,'gates')]:
                target[side].update(transform(t,b) for b in d[source][side])
            count=0
            for con,ta,ra in d['contacts'][side]:
                shape=transform(t,con)
                if not ta or not ra:failures.append(dict(inst=inst,side=side,bbox_nm=shape,whole_tap=ta,whole_rail=ra))
                else:contacts[side].add(shape);count+=1
            per[inst][side]=count
    well_rects=sorted(wells);domain=(min(b[0] for b in edges)-3500,min(b[1] for b in edges)-3500,max(b[2] for b in edges)+3500,max(b[3] for b in edges)+3500)
    wp={'N':Components(well_rects),'P':Components(p_domain(domain,well_rects))}
    summary={};all_hotspots=[];start=time.monotonic()
    for side in ('N','P'):
        reg=wp[side];active=Distance(dev[side],reg);geom=Distance(gate[side],reg)
        worst=-1;worst_sample=None;n_ok=0;n_unresolved=0;n_flag=0
        group_bad=[];unknown=0;repeats={}
        # Cover each tap rectangle with <=3um subrectangles. Distance to the
        # nearest gate-covered rectangle is 1-Lipschitz; radius bounds the
        # furthest point in the subrectangle. A center >60um to any complete
        # same-well transistor-bearing active polygon is a lower-bound finding.
        for q in sorted(taps[side]):
            g=reg.group(q)
            n_x=max(1,ceil((q[2]-q[0])/3000));n_y=max(1,ceil((q[3]-q[1])/3000))
            for i in range(n_x):
                for j in range(n_y):
                    x0=q[0]+i*(q[2]-q[0])//n_x;x1=q[0]+(i+1)*(q[2]-q[0])//n_x
                    y0=q[1]+j*(q[3]-q[1])//n_y;y1=q[1]+(j+1)*(q[3]-q[1])//n_y
                    x,y=(x0+x1)//2,(y0+y1)//2;rad=hypot(max(x-x0,x1-x),max(y-y0,y1-y))
                    if (x,y,g) not in repeats:repeats[(x,y,g)]=active.measure(x,y,g),geom.measure(x,y,g)
                    lo,v=repeats[(x,y,g)];hi=v+rad
                    if hi==float('inf'):
                        unknown+=1;continue
                    if lo>worst:worst=lo;worst_sample={'xy_nm':[x,y],'same_well_group':g,'nearest_full_transistor_bearing_active_um':lo/1000,'upper_bound_to_gate_um':hi/1000}
                    if lo>60000:
                        n_flag+=1;all_hotspots.append(dict(side=side,well=g,xy_nm=[x,y],nearest_transistor_active_um=round(lo/1000,5)))
                    elif hi<=60000:n_ok+=1
                    else:n_unresolved+=1
        summary[side]=dict(well_model='drawn NWELL' if side=='N' else 'complement of drawn NWELL within instance domain, PWELL geometry absent',
                           well_groups=len({reg.uu.root(i) for i in range(len(reg.boxes))}),tap_rects=len(taps[side]),unique_tap_contacts_to_correct_pg=len(contacts[side]),
                           midpoint_findings_above_60um_to_any_same_well_transistor_bearing_active=n_flag,subrects_with_60um_gate_upper_bound=n_ok,threshold_ambiguous_subrects=n_unresolved,
                           subrects_without_same_well_gate=unknown,worst_sample=worst_sample)
    result=dict(status='TAP_DISTANCE_SCREEN_FINDINGS' if all_hotspots or failures else 'REVIEW_REQUIRED',gds_sha256=sha(args.gds),def_sha256=sha(args.route_def),
                ground_power_graph_sha256=sha(args.graph_report),master_ids=sorted(masters),instances=len(route.members),zero_local_tap_witnesses=[i for i in per if not per[i]['N'] or not per[i]['P']],
                rail_contact_mismatches=failures,rules=['2.ACT.T1, Page 15, drawing page 16','2.ACT.T2, Page 15, drawing page 16'],by_side=summary,elapsed_s=round(time.monotonic()-start,3),
                limits=['Implementation-level geometry evidence only. No devices, circuit netlist, or parasitics extracted.','Nearest transistor-bearing active bounds use official per-master POLY1 overlap and same connected well. PWELL is a geometric assumption because there is no PWELL mask in these master cells.','Actual foundry/ESD guard-ring, implicit substrate, package, and provider qualification remain outside this screen.'])
    emit(args.out/'WELL.json',result);emit(args.out/'far_tap_samples.json',all_hotspots);emit(args.out/'per_instance_contacts.json',per)
    print(json.dumps(result,ensure_ascii=True)[:1800])
if __name__=='__main__':main()

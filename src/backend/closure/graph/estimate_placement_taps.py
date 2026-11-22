"""Placement-only screening of tap-to-active/gate distances before routing.

Predicts final filling by placing official FILLX4/3/2/1 into all unoccupied
row sites in each gap. Existing functional cells are not moved. No EDA
database is written, and this result cannot substitute for final GDS checks.
"""
from pathlib import Path
from math import ceil,hypot,isfinite
import argparse,collections,json,re,sys
from route_labels import parse_lef,placement,section
from mask_geometry import Library,transform
from check_signal_geometry import sha,emit
from tap_check import by_master,Components,Distance,p_domain

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('def','cell-lef','cell-gds','out'):p.add_argument('--'+k,dest='def_file' if k=='def' else k.replace('-','_'),type=Path,required=True)
    args=p.parse_args();lef=parse_lef(args.cell_lef);lib=Library(args.cell_gds);s=args.def_file.read_text()
    rows={}
    for tag,x,y,orient,count,pitch in re.findall(r'(?m)^ROW\s+(\S+)\s+\S+\s+(-?\d+)\s+(-?\d+)\s+(\w+)\s+DO\s+(\d+)\s+BY 1 STEP\s+(\d+)\s+0\s*;',s):
        if int(y) in rows:raise ValueError('Split/nonuniform rows unsupported')
        rows[int(y)]=(tag,int(x),int(y),orient,int(count),int(pitch),[])
    if not rows:raise ValueError('No standard cell rows')
    placements={};existing_fill=0;invalid=[]
    for inst,record in section(s,'COMPONENTS'):
        master=record.split()[0];wh=lef[master][0]
        m=re.search(r'\+\s+(?:FIXED|PLACED|COVER)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\w+)',record)
        if not m:raise ValueError('Unplaced '+inst)
        x,y=int(m[1]),int(m[2]);ori=m[3]
        if y not in rows:raise ValueError('Off-row '+inst)
        _,xo,_,rowori,count,pitch,occupied=rows[y]
        first=(x-xo)//pitch;sites=wh[0]//pitch
        if (x-xo)%pitch or wh[0]%pitch or first<0 or first+sites>count:invalid.append([inst,'site or bounds'])
        if (ori in ('N','FN'))!=(rowori in ('N','FN')):invalid.append([inst,'rail orientation'])
        occupied.append((first,first+sites));placements[inst]=(master,placement(*wh,(x,y),ori))
        existing_fill+=int(master.startswith('FILL'))
    synthetic=0
    for row,x,y,ori,count,pitch,occupied in rows.values():
        before=0
        for lo,hi in sorted(occupied)+[(count,count)]:
            if lo<before:invalid.append([row,'overlap',lo,before]);continue
            while before<lo:
                width=min(4,lo-before);master='FILLX'+str(width)
                if lef[master][0][0]!=width*pitch:raise ValueError('Unexpected fill pitch')
                placements[f'virtual_{row}_{before}']=(master,placement(*lef[master][0],(x+before*pitch,y),ori))
                before+=width;synthetic+=1
            before=hi
    if invalid:raise ValueError('Placement not legal '+str(invalid[:8]))
    masters={};wells=set();edges=[];taps={'N':set(),'P':set()};active={'N':set(),'P':set()};gates={'N':set(),'P':set()}
    for inst,(m,t) in placements.items():
        if m not in masters:masters[m]=by_master(lib,lef,m)
        data=masters[m];edges.append(transform(t,(0,0,*lef[m][0])))
        wells.update(transform(t,b) for b in data['wells'])
        for side in ('N','P'):
            for coll,key in [(taps,'taps'),(active,'active_devices'),(gates,'gates')]:
                coll[side].update(transform(t,b) for b in data[key][side])
    bbox=(min(b[0] for b in edges)-3500,min(b[1] for b in edges)-3500,max(b[2] for b in edges)+3500,max(b[3] for b in edges)+3500)
    regions={'N':Components(sorted(wells)),'P':Components(p_domain(bbox,sorted(wells)))}
    result={}
    for side in ('N','P'):
        reg=regions[side];ad=Distance(active[side],reg);gd=Distance(gates[side],reg);worst=0.;upper=0.
        count=collections.Counter();perrow={}
        for box in taps[side]:
            group=reg.group(box)
            nx=max(1,ceil((box[2]-box[0])/3000));ny=max(1,ceil((box[3]-box[1])/3000))
            for i in range(nx):
                for j in range(ny):
                    a=box[0]+i*(box[2]-box[0])//nx;c=box[0]+(i+1)*(box[2]-box[0])//nx
                    b=box[1]+j*(box[3]-box[1])//ny;d=box[1]+(j+1)*(box[3]-box[1])//ny
                    x,y=(a+c)//2,(b+d)//2
                    lo=ad.measure(x,y,group);hi=gd.measure(x,y,group)+hypot(max(x-a,c-x),max(y-b,d-y))
                    if not isfinite(hi):count['no_same_well_gate']+=1;continue
                    key='beyond_60um_lower_bound' if lo>60000 else 'within_60um_upper_bound' if hi<=60000 else 'threshold_unresolved'
                    count[key]+=1;worst=max(worst,lo);upper=max(upper,hi)
                    row=round(y/36000)*36
                    if hi>perrow.get(row,{}).get('upper_nm',0):perrow[row]=dict(xy_nm=[x,y],lower_nm=round(lo,2),upper_nm=round(hi,2))
        result[side]=dict(counts=dict(count),worst_lower_um=round(worst/1000,3),worst_upper_um=round(upper/1000,3),worst_by_rail_y_um=perrow)
    status='PREDICTED_COVERED_WITH_MARGIN' if all(set(v['counts'])=={'within_60um_upper_bound'} for v in result.values()) else 'PREDICTED_GAP_OR_UNQUALIFIED'
    output=dict(status=status,stage='DEF_PLACEMENT_ONLY_VIRTUAL_FILL',source_sha256=sha(args.def_file),cell_gds_sha256=sha(args.cell_gds),cell_lef_sha256=sha(args.cell_lef),
                existing_fill=existing_fill,virtual_fill=synthetic,per_side=result,limits=['Future CTS/hold buffering may change site occupancy.','P-side uses connected complement of NWELL since no PWELL is drawn in cell GDS.','Re-run on finalized routed GDS plus supply graph.'])
    args.out.parent.mkdir(parents=True,exist_ok=True);emit(args.out,output)
    print(status,[(k,v['worst_lower_um'],v['worst_upper_um']) for k,v in result.items()])
    return int(status!='PREDICTED_COVERED_WITH_MARGIN')
if __name__=='__main__':sys.exit(main())

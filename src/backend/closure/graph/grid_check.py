"""Audit GDS geometry coordinates, transforms and PATH widths on a 10 nm grid."""
import argparse,json,sys
from collections import Counter,deque
from pathlib import Path
from mask_geometry import Library,placements
from check_signal_geometry import sha,emit

def analyze(path,top,grid):
    lib=Library(path);used=set();todo=[top];violations=[];types=Counter();xy=0;transforms=0
    named_roots=sorted(set(lib.cells)-{e.name for c in lib.cells.values() for e in c if e.kind in (10,11)})
    while todo:
        n=todo.pop()
        if n in used:continue
        used.add(n)
        for e in lib.cells[n]:
            types[e.kind]+=1
            for x,y in e.xy:
                xy+=1
                if x%grid or y%grid:violations.append(dict(cell=n,offset=e.start,reason='element_XY',xy_nm=[x,y]))
            if e.kind in (10,11):
                todo.append(e.name)
                for t in placements(e):
                    transforms+=1
                    if t[4]%grid or t[5]%grid:violations.append(dict(cell=n,offset=e.start,reason='reference_origin_or_array_pitch',xy_nm=t[4:]))
            if e.kind==9:
                for key,value in [('half_path_width',e.width),('begin_extension',2*e.first_ext),('end_extension',2*e.last_ext)]:
                    if value%(2*grid):violations.append(dict(cell=n,offset=e.start,reason=key,twice_length_nm=value))
    return dict(status='GDS_INTEGER_GRID_CLEAR' if not violations else 'OFF_GRID_FOUND',source_sha256=sha(path),top=top,roots=named_roots,
                dbu_nm=1,manufacturing_grid_nm=grid,reachable_cells=len(used),unreachable_cells=sorted(set(lib.cells)-used),
                sheet_coordinates_checked=xy,reference_placements_checked=transforms,type_counts=dict(types),findings=violations,
                scope='All stored elements recursively reachable from the named top, including labels, references, path half-widths and end extensions. No full process rule deck.')
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--gds',type=Path,required=True);p.add_argument('--top',default='t2_top');p.add_argument('--out',type=Path,required=True);p.add_argument('--negative-control',action='store_true')
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False);out=analyze(a.gds,a.top,10);emit(a.out/'GRID.json',out)
    if a.negative_control:
        import struct
        lb=Library(a.gds);one=next(e for e in lb.cells[a.top] if e.kind==10);data=bytearray(lb.data);pos=one.start
        while pos<one.end:
            size,tag,_=struct.unpack_from('>HBB',data,pos)
            if tag==16:
                x=struct.unpack_from('>i',data,pos+4)[0];struct.pack_into('>i',data,pos+4,x+1);break
            pos+=size
        else:raise ValueError('SREF has no XY')
        damaged=a.out/'grid_bad_1nm.gds';damaged.write_bytes(data)
        bad=analyze(damaged,a.top,10);emit(a.out/'NEGATIVE_GRID.json',bad)
        assert any(v['offset']==one.start and v['reason']=='element_XY' for v in bad['findings'])
        assert bad['source_sha256']!=out['source_sha256']
    print(out['status'],out['sheet_coordinates_checked'],out['reference_placements_checked'],len(out['findings']));return int(bool(out['findings']))
if __name__=='__main__':sys.exit(main())

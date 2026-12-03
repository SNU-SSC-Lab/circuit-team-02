"""Independent implementation mask checks for NSPL VIA1/2 size and 0.6um metal enclosure.

This reads actual streamed conductors including cell GDS under every transform.
Each required enclosure must be covered by the union of real metal at that layer.
Continuity and cross-net ownership remain separate tests.
"""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mask_geometry import Library,Grid,area,intersect
from check_signal_geometry import sha,emit
from tap_check import difference
from stream_builder import cell,box,write

def inspect(fname,top):
    lib=Library(fname);rr,_=lib.flattened(top);metals={k:[] for k in (32,34,36)};cuts={k:[] for k in (33,35)}
    grid=Grid()
    for lay,b in rr:
        if lay in metals:grid.add(lay,b,len(metals[lay]));metals[lay].append(b)
        elif lay in cuts:cuts[lay].append(b)
    if not all(cuts.values()):raise ValueError('Both VIA1 and VIA2 must be present')
    violations=[];sizes=[]
    for l,bs in cuts.items():
        for i,b in enumerate(bs):
            if (b[2]-b[0],b[3]-b[1])!=(800,800):sizes.append(dict(layer=l,ordinal=i,bbox_nm=b))
            wanted=(b[0]-600,b[1]-600,b[2]+600,b[3]+600)
            for lay in (l-1,l+1):
                nearby=[metals[lay][n] for n in grid.nearby(lay,wanted)]
                missed=difference(wanted,nearby)
                if missed:violations.append(dict(cut_layer=l,metal_layer=lay,ordinal=i,cut_nm=b,wanted_nm=wanted,missing_nm=list(missed),missing_nm2=sum(area(x) for x in missed)))
    return dict(status='LIMITED_SIZE_ENCLOSURE_CLEAR' if not violations and not sizes else 'FINDINGS',source_sha256=sha(fname),top=top,
                dimensions_nm=[800,800],enclosure_nm=600,counts={k:len(v) for k,v in cuts.items()},size_findings=sizes,enclosure_findings=violations,
                scope='Two named via sizes and four adjacent metal layers for 9.VIA1.E1-E4 / 11.VIA2.E1-E4 only. Independent implementation mask check, no official verification.')
def fixture(dest,delta,side):
    elems=[]
    for l,x in [(33,5000),(35,15000)]:
        elems.append(box(l,(x-400,9600,x+400,10400)))
        for m in (l-1,l+1):
            right=x+1000+(-delta if side==(l,m) else 0)
            elems.append(box(m,(x-1000,9000,right,11000)))
    write(dest,[cell('via_probe',elems)])
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--gds',type=Path);p.add_argument('--top',default='t2_top');p.add_argument('--out',type=Path,required=True);p.add_argument('--fixtures',action='store_true')
    a=p.parse_args()
    if a.fixtures:
        a.out.mkdir(parents=True,exist_ok=False);cases={}
        for l,m,delta in [(33,32,0),(33,32,1),(33,34,1),(35,34,1),(35,36,1)]:
            key=f'{l}_{m}_short_by_{delta}nm'
            src=a.out/(key+'.gds');fixture(src,delta,(l,m));r=inspect(src,'via_probe')
            assert len(r['enclosure_findings'])==bool(delta) and not r['size_findings']
            if delta:
                assert r['enclosure_findings'][0]['missing_nm2']==2000
            cases[key]=r
        emit(a.out/'enclosure_canaries.json',cases);print('Verified boundary plus all four 1 nm short enclosure controls');return 0
    r=inspect(a.gds,a.top);emit(a.out,r);print(r['status'],r['counts'],len(r['enclosure_findings']),len(r['size_findings']));return int(r['status']=='FINDINGS')
if __name__=='__main__':sys.exit(main())

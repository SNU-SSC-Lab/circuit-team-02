"""Plan fixed, grid-snapped pin escapes against the source abstract in integer nm.

A candidate comprises its actual MET1 wire, VIA1 enclosure and an optional MET2
landing extension. No source macro geometry or obstruction is deleted in silicon.
"""
import itertools
import re
from decimal import Decimal

def nm(v):
    return int(Decimal(v)*1000)

def rects(text):
    layer=None
    for line in text.splitlines():
        match=re.match(r'\s*LAYER\s+(\w+)',line)
        if match:
            layer=match[1]
        match=re.match(r'\s*RECT\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*;',line)
        if match:
            yield layer,tuple(nm(v) for v in match.groups())

def macros(data):
    result={}
    for m in re.finditer(r'(?ms)^MACRO (\w+)\s*\n(.*?)^END \1\s*$',data):
        name,block=m.groups()
        ports={};blocks={};power=set()
        for pin in re.finditer(r'(?ms)^  PIN (\w+)\s*\n(.*?)^  END \1\s*$',block):
            pn,pb=pin.groups()
            ports[pn]=[r for layer,r in rects(pb) if layer=='MET1']
            blocks[pn]=pin.group()
            if re.search(r'USE (?:POWER|GROUND)',pb):power.add(pn)
        obs=block.split('  OBS\n',1)
        ob=list(rects(obs[1].split('  END',1)[0])) if len(obs)>1 else []
        size=re.search(r'SIZE ([.\d]+) BY ([.\d]+)',block)
        result[name]=dict(name=name,body=block,pins=ports,blocks=blocks,power=power,obs=ob,w=nm(size[1]),h=nm(size[2]))
    return result

def distance2(a,b):
    dx=max(a[0]-b[2],b[0]-a[2],0)
    dy=max(a[1]-b[3],b[1]-a[3],0)
    return dx*dx+dy*dy

def rectangle(x,y,half):
    return x-half,y-half,x+half,y+half

def stroke(x1,y1,x2,y2,half=500):
    assert x1==x2 or y1==y2
    return min(x1,x2)-half,min(y1,y2)-half,max(x1,x2)+half,max(y1,y2)+half

def clear(shape,obstacles,gap):
    x1,y1,x2,y2=shape
    for a,b,c,d in obstacles:
        if a>=x2+gap or c<=x1-gap or b>=y2+gap or d<=y1-gap:continue
        if distance2(shape,(a,b,c,d))<gap*gap:return False
    return True

def narrow_slots(metal,width=1000):
    """Find transverse same-net slots in a union of closed rectangles."""
    for swap in (False,True):
        polys=[(b,a,d,c) if swap else (a,b,c,d) for a,b,c,d in metal]
        edges=sorted({v for a,b,c,d in polys for v in (a,c)})
        for left,right in zip(edges,edges[1:]):
            intervals=sorted((b,d) for a,b,c,d in polys if a<right and c>left)
            if not intervals:continue
            end=intervals[0][1]
            for low,high in intervals[1:]:
                if 0<low-end<width:yield (left,end,right,low) if not swap else (end,left,low,right)
                end=max(end,high)

def candidate_points(master,pin,step=200,cut_gap=600,keep_out=(),avoid_notches=False):
    key=master['pins'][pin]
    if not key:return []
    other=[r for n,rs in master['pins'].items() if n!=pin for r in rs]
    other.extend(r for l,r in master['obs'] if l=='MET1')
    contacts=[r for l,r in master['obs'] if l=='VIA1']
    m2=[r for l,r in master['obs'] if l=='MET2']
    options={}
    # The centre must have a genuine 2x2 um landing. Nearby cell boundaries
    # are guarded independently of the particular neighbouring cell.
    width=master['w'];height=master['h']
    for x in range(1400,width-1399,step):
        nearest=sorted(range(1600,width,3200),key=lambda t:abs(t-x))[:3]
        for y in range(2400,height-2399,step):
            v=rectangle(x,y,400); landing=rectangle(x,y,1000)
            if not clear(v,contacts,cut_gap) or not clear(landing,other,1000):continue
            if any(distance2(landing,box)<1000**2 for box in keep_out):continue
            choices=[]
            for a,b,c,d in key:
                px=min(max(x,min(a+500,(a+c)//2)),max(c-500,(a+c)//2))
                py=min(max(y,min(b+500,(b+d)//2)),max(d-500,(b+d)//2))
                length=abs(px-x)+abs(py-y)
                if length>5600:continue
                if px==x or py==y:
                    walks=[[(px,py),(x,y)]]
                else:
                    walks=[[(px,py),(x,py),(x,y)],[(px,py),(px,y),(x,y)]]
                for walk in walks:
                    metal=[stroke(*i,*j) for i,j in zip(walk,walk[1:]) if i!=j]
                    if all(clear(z,other,1000) for z in metal):
                        choices.append((length,walk,metal))
            if not choices:continue
            length,walk,metal=min(choices,key=lambda q:q[0])
            if avoid_notches and any(narrow_slots([*key,landing,*metal])):continue
            for tx in nearest:
                if abs(tx-x)>4500:continue
                m2_shapes=[landing]
                if tx!=x:m2_shapes.append(stroke(x,y,tx,y))
                if not all(clear(s,m2,1200) for s in m2_shapes):continue
                # Keep only legal pin geometry. Rank short stubs and actual
                # M2-track access before exploring more distant options.
                score=length*2+abs(x-tx)+abs((y%3000)-500)//9
                slot=(tx,y//600)
                val=dict(x=x,y=y,tx=tx,walk=walk,m1=[landing,*metal],m2=m2_shapes,score=score)
                if slot not in options or score<options[slot]['score']:options[slot]=val
    return sorted(options.values(),key=lambda v:v['score'])

def translated(box,ix,iy,m,orient):
    a,b,c,d=box
    if orient in ('FN','S'):a,c=m['w']-c,m['w']-a
    if orient in ('FS','S'):b,d=m['h']-d,m['h']-b
    assert orient in ('N','FS','FN','S')
    return (a+ix,b+iy,c+ix,d+iy)

def place_access(master,lib_options,ix,iy,orient,pg_m2,all_m1=None):
    choices={}
    for pin,opts in lib_options.items():
        allowed=[]
        for opt in opts:
            if all_m1 is not None and any(not clear(translated(s,ix,iy,master,orient),all_m1,1000) for s in opt['m1']):continue
            if all(clear(translated(s,ix,iy,master,orient),pg_m2,1200) for s in opt['m2']):
                allowed.append(opt)
        choices[pin]=allowed
    order=sorted(choices,key=lambda n:len(choices[n]));selection={};budget=4000
    def visit(k):
        nonlocal budget
        if k==len(order):return True
        name=order[k]
        for option in choices[name]:
            if budget<=0:return False
            budget-=1
            if any(not clear(a,b['m1'],1000) for b in selection.values() for a in option['m1']):continue
            if any(not clear(a,b['m2'],1200) for b in selection.values() for a in option['m2']):continue
            if any(distance2(rectangle(option['x'],option['y'],400),rectangle(b['x'],b['y'],400))<800**2 for b in selection.values()):continue
            selection[name]=option
            if visit(k+1):return True
            del selection[name]
        return False
    if visit(0):return selection
    # Preserve any pin that has no verified escape as a regular original pin.
    selection.clear()
    for n in order:
        for o in choices[n]:
            if all(clear(a,b['m1'],1000) for b in selection.values() for a in o['m1']) and all(clear(a,b['m2'],1200) for b in selection.values() for a in o['m2']):
                selection[n]=o;break
    return selection

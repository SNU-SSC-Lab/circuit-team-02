"""Integer geometry for the metal-only implementation connectivity check (nm).

The GDS reader supports orthogonal 1:1 SREF, AREF, Manhattan boundaries and
orthogonal paths. Unsupported conductive geometry raises an error.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
import struct

METALS = (32, 34, 36)
CUTS = (33, 35)
CONDUCTORS = METALS + CUTS
LABEL_METAL = {42: 32, 44: 34, 46: 36}
IDENTITY = (1, 0, 0, 1, 0, 0)

def real8(b):
    if not any(b):
        return Decimal(0)
    return Decimal(-1 if b[0] & 128 else 1) * int.from_bytes(b[1:], 'big') * Decimal(16) ** ((b[0] & 127)-64) / 2**56

def compose(a, b):
    i,j,k,l,x,y = a
    m,n,o,p,u,v = b
    return i*m+j*o, i*n+j*p, k*m+l*o, k*n+l*p, i*u+j*v+x, k*u+l*v+y

def point(t, p):
    i,j,k,l,x,y = t
    return i*p[0]+j*p[1]+x, k*p[0]+l*p[1]+y

def bounds(coords):
    xs,ys = zip(*coords)
    return min(xs),min(ys),max(xs),max(ys)

def transform(t, box):
    return bounds([point(t,box[:2]),point(t,box[2:])])

def intersect(a,b):
    return max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])

def area(b):
    return max(0,b[2]-b[0])*max(0,b[3]-b[1])

def contains(box, pt):
    return box[0]<=pt[0]<=box[2] and box[1]<=pt[1]<=box[3]

@dataclass
class Element:
    kind: int
    start: int
    end: int = 0
    layer: int = -1
    typ: int = 0
    xy: tuple = ()
    name: str = ''
    text: str = ''
    width: int = 0
    path_type: int = 0
    first_ext: int = 0
    last_ext: int = 0
    reflection: bool = False
    angle: int = 0
    mag: Decimal = Decimal(1)
    abs_transform: bool = False
    array: tuple = (1,1)

class Library:
    def __init__(self, path):
        self.data = Path(path).read_bytes()
        self.cells = {}
        pos=0
        cell=None
        elem=None
        ended=False
        nm=None
        while pos < len(self.data):
            if ended:
                if any(self.data[pos:]):
                    raise ValueError('Unexpected data after ENDLIB')
                break
            size,tag,_=struct.unpack_from('>HBB',self.data,pos)
            if size<4 or size%2 or pos+size>len(self.data):
                raise ValueError('Invalid GDS record')
            body=self.data[pos+4:pos+size]
            if tag==3:
                nm=real8(body[8:])*Decimal(10**9)
            elif tag==6:
                cell=body.rstrip(b'\0').decode('ascii')
                if cell in self.cells:
                    raise ValueError('Duplicate cell '+cell)
                self.cells[cell]=[]
            elif tag==7:
                cell=None
            elif tag in (8,9,10,11,12,20,21,45):
                if elem is not None or cell is None:
                    raise ValueError('Malformed GDS hierarchy')
                elem=Element(tag,pos)
            elif tag==17:
                if elem is None:
                    raise ValueError('ENDEL without an element')
                elem.end=pos+size
                self.cells[cell].append(elem)
                elem=None
            elif elem is not None:
                if tag==13: elem.layer=int.from_bytes(body,'big')
                elif tag in (14,22,46): elem.typ=int.from_bytes(body,'big')
                elif tag==16:
                    flat=struct.unpack('>'+'i'*(len(body)//4),body)
                    elem.xy=tuple(zip(flat[::2],flat[1::2]))
                elif tag==18: elem.name=body.rstrip(b'\0').decode('ascii')
                elif tag==25: elem.text=body.rstrip(b'\0').decode('ascii')
                elif tag==15: elem.width=int.from_bytes(body,'big',signed=True)
                elif tag==26:
                    mask=int.from_bytes(body,'big')
                    elem.reflection=bool(mask & 0x8000)
                    elem.abs_transform=bool(mask & 6)
                elif tag==27: elem.mag=real8(body)
                elif tag==28:
                    a=real8(body)
                    if a!=a.to_integral_value(): raise ValueError('Noninteger reference angle')
                    elem.angle=int(a)
                elif tag==19: elem.array=struct.unpack('>HH',body)
                elif tag==33: elem.path_type=int.from_bytes(body,'big')
                elif tag==48: elem.first_ext=int.from_bytes(body,'big',signed=True)
                elif tag==49: elem.last_ext=int.from_bytes(body,'big',signed=True)
            elif tag==4: ended=True
            pos+=size
        if not ended or cell is not None or elem is not None or nm is None or abs(nm-1)>Decimal('0.000000001'):
            raise ValueError('Expected complete GDS with 1 nm DBU')
        missing={e.name for elements in self.cells.values() for e in elements if e.kind in (10,11) and e.name not in self.cells}
        if missing: raise ValueError('Unresolved SREFs '+str(missing))
        self.cache={}

    def flattened(self,name,stack=()):
        if name in self.cache: return self.cache[name]
        if name in stack: raise ValueError('Cyclic cell hierarchy')
        shapes=[]
        labels=[]
        for e in self.cells[name]:
            if e.kind in (10,11):
                ss,ll=self.flattened(e.name,stack+(name,))
                for t in placements(e):
                    shapes.extend((l,transform(t,b)) for l,b in ss)
                    labels.extend((l,pin,point(t,at)) for l,pin,at in ll)
            elif e.kind==12 and e.layer in LABEL_METAL and e.typ==0:
                labels.append((LABEL_METAL[e.layer],e.text,e.xy[0]))
            elif e.layer in CONDUCTORS and e.typ==0:
                shapes.extend((e.layer,box) for box in rectangles(e))
        self.cache[name]=shapes,labels
        return self.cache[name]

def placements(e):
    if e.abs_transform or e.mag!=1 or e.angle%90:
        raise ValueError('Only orthogonal unit GDS references supported')
    matrices=((1,0,0,1),(0,-1,1,0),(-1,0,0,-1),(0,1,-1,0))
    i,j,k,l=matrices[e.angle//90%4]
    if e.reflection: j,l=-j,-l
    x,y=e.xy[0]
    if e.kind==10:
        yield i,j,k,l,x,y
        return
    cols,rows=e.array
    if not cols or not rows or len(e.xy)!=3: raise ValueError('Malformed AREF')
    cx,cy=e.xy[1][0]-x,e.xy[1][1]-y
    rx,ry=e.xy[2][0]-x,e.xy[2][1]-y
    if cx%cols or cy%cols or rx%rows or ry%rows: raise ValueError('Subgrid AREF')
    for c in range(cols):
        for r in range(rows):
            yield i,j,k,l,x+(cx//cols)*c+(rx//rows)*r,y+(cy//cols)*c+(ry//rows)*r

def rectangles(e):
    if e.kind==9:
        if e.width<=0 or e.width%2 or e.path_type not in (0,2,4) or len(e.xy)<2:
            raise ValueError('Unsupported GDS path')
        half=e.width//2
        start,end={0:(0,0),2:(half,half),4:(e.first_ext,e.last_ext)}[e.path_type]
        for n,(a,b) in enumerate(zip(e.xy,e.xy[1:])):
            h,v=b[0]-a[0],b[1]-a[1]
            if (h==0)==(v==0): raise ValueError('Non-Manhattan or zero-length GDS path')
            before=start if n==0 else half
            after=end if n==len(e.xy)-2 else half
            direction=1 if h+v>0 else -1
            if h:
                u,w=sorted((a[0]-direction*before,b[0]+direction*after))
                yield u,a[1]-half,w,a[1]+half
            else:
                u,w=sorted((a[1]-direction*before,b[1]+direction*after))
                yield a[0]-half,u,a[0]+half,w
        return
    if e.kind not in (8,45) or e.xy[0]!=e.xy[-1]:
        raise ValueError('Unsupported conductive GDS element')
    edges=list(zip(e.xy,e.xy[1:]))
    if any(a[0]!=b[0] and a[1]!=b[1] for a,b in edges):
        raise ValueError('Non-Manhattan conductive polygon')
    levels=sorted({p[1] for p in e.xy})
    prior={}
    for lo,hi in zip(levels,levels[1:]):
        xs=sorted(a[0] for a,b in edges if a[0]==b[0] and 2*min(a[1],b[1])<lo+hi<2*max(a[1],b[1]))
        if len(xs)%2: raise ValueError('Unclosed polygon scanline')
        row=set((x,y) for x,y in zip(xs[::2],xs[1::2]) if x<y)
        for segment in set(prior)-row:
            x,y=segment
            yield x,prior.pop(segment),y,lo
        for segment in row: prior.setdefault(segment,lo)
    for (x,y),lo in prior.items(): yield x,lo,y,levels[-1]

class Union:
    def __init__(self): self.parent=[]
    def add(self):
        n=len(self.parent);self.parent.append(n);return n
    def root(self,n):
        while self.parent[n]!=n:
            self.parent[n]=self.parent[self.parent[n]];n=self.parent[n]
        return n
    def join(self,a,b):
        a,b=self.root(a),self.root(b)
        if a!=b: self.parent[b]=a

class Grid:
    def __init__(self,step=12000):
        self.step=step
        self.by=defaultdict(list)
    def keys(self,layer,b):
        for x in range(b[0]//self.step,b[2]//self.step+1):
            for y in range(b[1]//self.step,b[3]//self.step+1):
                yield layer,x,y
    def nearby(self,layer,b):
        return {i for k in self.keys(layer,b) for i in self.by.get(k,())}
    def add(self,layer,b,n):
        for k in self.keys(layer,b): self.by[k].append(n)

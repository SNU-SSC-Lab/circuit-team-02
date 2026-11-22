"""Small independent GDS fixture writer, 1 nm DBU, no PDK cell data."""
import struct
from pathlib import Path
from decimal import Decimal

def raw(tag,typ,data=b''):
    if len(data)%2:data+=b'\0'
    return struct.pack('>HBB',4+len(data),tag,typ)+data
def i2(*v):return struct.pack('>'+'h'*len(v),*v)
def i4(*v):return struct.pack('>'+'i'*len(v),*v)
def real(value):
    x=Decimal(str(value))
    if x==0:return bytes(8)
    si=128 if x<0 else 0;x=abs(x);e=64
    while x>=1:x/=16;e+=1
    while x<Decimal(1)/16:x*=16;e-=1
    return bytes([si|e])+int(x*(1<<56)).to_bytes(7,'big')
def boundary(layer,coords,typ=0):
    return raw(8,0)+raw(13,2,i2(layer))+raw(14,2,i2(typ))+raw(16,3,i4(*(v for pt in coords for v in pt)))+raw(17,0)
def box(layer,rect,typ=0):
    a,b,c,d=rect
    return boundary(layer,[(a,b),(c,b),(c,d),(a,d),(a,b)],typ)
def ref(name,xy,angle=0,mirror=False,array=None):
    elem=raw(10 if array is None else 11,0)+raw(18,6,name.encode())
    if angle or mirror:
        elem+=raw(26,1,bytes((128 if mirror else 0,0)))
        if angle:elem+=raw(28,5,real(angle))
    if array is not None:elem+=raw(19,2,i2(*array))
    return elem+raw(16,3,i4(*(v for pt in xy for v in pt)))+raw(17,0)
def cell(name,elements):
    return raw(5,2,i2(*([2026,11,22,0,0,0]*2)))+raw(6,6,name.encode())+b''.join(elements)+raw(7,0)
def write(path,cells):
    path=Path(path)
    with path.open('xb') as f:
        f.write(raw(0,2,i2(600))+raw(1,2,i2(*([2026,11,22,0,0,0]*2)))+raw(2,6,b'RULE_FIXTURES')+raw(3,5,real('0.001')+real('1e-9'))+b''.join(cells)+raw(4,0))

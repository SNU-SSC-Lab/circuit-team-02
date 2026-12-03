"""Read OpenROAD DEF ownership and compare every segment/via to GDS geometry."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import re
from mask_geometry import bounds,point

LAYERS={'MET1':32,'MET2':34,'MET3':36}
ORIENT={
    'N':(1,0,0,1), 'S':(-1,0,0,-1), 'E':(0,1,-1,0), 'W':(0,-1,1,0),
    'FN':(-1,0,0,1), 'FS':(1,0,0,-1), 'FE':(0,-1,-1,0), 'FW':(0,1,1,0)
}

def section(text,name,required=True):
    m=re.search(r'(?ms)^'+name+r'\s+(\d+)\s*;(.*?)^END '+name+r'\b',text)
    if not m:
        if required: raise ValueError('Expected DEF section '+name)
        return []
    rows=re.findall(r'(?ms)^\s*-\s+(\S+)\s+(.*?);',m[2])
    if len(rows)!=int(m[1]): raise ValueError('DEF section count '+name)
    return rows

def parse_lef(path):
    data=Path(path).read_text()
    result={}
    for name,description in re.findall(r'(?ms)^MACRO\s+(\S+)\s*\n(.*?)^END\s+\1\s*$',data):
        size=re.search(r'\bSIZE\s+(\S+)\s+BY\s+(\S+)\s*;',description)
        origin=re.search(r'\bORIGIN\s+(\S+)\s+(\S+)\s*;',description)
        def nm(s):
            n=Decimal(s)*1000
            if n!=int(n): raise ValueError('Sub-nm LEF coordinate')
            return int(n)
        if origin and any(nm(s) for s in origin.groups()): raise ValueError('Non-zero macro ORIGIN '+name)
        pins={}
        for pin,port in re.findall(r'(?ms)^\s*PIN\s+(\S+)\s*\n(.*?)^\s*END\s+\1\s*$',description):
            shapes=[]
            layer=None
            for ln in port.splitlines():
                w=ln.split()
                if not w: continue
                if w[0]=='LAYER': layer=LAYERS.get(w[1])
                if w[0]=='POLYGON': raise ValueError('Unqualified polygon LEF terminal '+name+'/'+pin)
                if w[0]=='RECT' and layer is not None: shapes.append((layer,tuple(map(nm,w[1:5]))))
            if not shapes: raise ValueError('No metal terminal rectangle '+name+'/'+pin)
            pins[pin]=shapes
        result[name]=(tuple(nm(t) for t in size.groups()),pins)
    if not result: raise ValueError('Empty LEF library')
    return result

def placement(width,height,pos,orientation):
    i,j,k,l=ORIENT[orientation]
    ox,oy,_,_=bounds(point((i,j,k,l,0,0),p) for p in [(0,0),(0,height),(width,0),(width,height)])
    return i,j,k,l,pos[0]-ox,pos[1]-oy

def path_key(layer,pts):
    if len(pts)<2: raise ValueError('No path endpoints')
    pts=tuple(pts)
    return layer,min(pts,tuple(reversed(pts)))

class Routes:
    def __init__(self,path,lef):
        txt=Path(path).read_text()
        if not re.search(r'(?m)^UNITS DISTANCE MICRONS 1000\s*;',txt):
            raise ValueError('Expected a 1000 DBU/um DEF')
        self.top=re.search(r'(?m)^DESIGN\s+(\S+)\s*;',txt)[1]
        self.members={};self.ports={};self.ends=defaultdict(set);self.pin_net={}
        self.paths=defaultdict(list);self.vias=defaultdict(list);self.use={}
        self.unconnected=set();self.wildcards=[];self.components={}
        for inst,row in section(txt,'COMPONENTS'):
            master=row.split()[0]
            m=re.search(r'\+\s+(?:FIXED|PLACED|COVER)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\w+)',row)
            if m is None: raise ValueError('Unplaced instance '+inst)
            wh=lef[master][0];t=placement(*wh,(int(m[1]),int(m[2])),m[3])
            key=master,t
            if key in self.members: raise ValueError('Duplicate occupied placement '+inst)
            self.members[key]=inst;self.components[inst]=master
        for pin,row in section(txt,'PINS'):
            m=re.search(r'\+\s+(?:FIXED|PLACED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\w+)',row)
            if not m: raise ValueError('Unlocated BTerm '+pin)
            t=(*ORIENT[m[3]],int(m[1]),int(m[2]))
            port=[]
            for layer,x1,y1,x2,y2 in re.findall(r'\+\s+LAYER\s+(\w+)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)',row):
                port.append((LAYERS[layer],bounds([point(t,(int(x1),int(y1))),point(t,(int(x2),int(y2)))])))
            if not port or len(port)!=len(re.findall(r'\+\s+LAYER\s+',row)): raise ValueError('Unsupported BTerm '+pin)
            self.ports[pin]=(re.search(r'\+\s+NET\s+(\S+)',row)[1],port)
        for section_name in ('NETS','SPECIALNETS'):
            for net,row in section(txt,section_name,required=section_name=='NETS'):
                before=row.split('+',1)[0]
                self.use[net]=(m[1] if (m:=re.search(r'\+\s+USE\s+(\w+)',row)) else 'SIGNAL')
                for inst,pin in re.findall(r'\(\s*(\S+)\s+(\S+)\s*\)',before):
                    if inst=='*':
                        self.wildcards.append((pin,net));continue
                    self.set_endpoint(net,(inst,pin))
                for ln in row.splitlines():
                    if re.search(r'(?:\+\s+(?:FIXED|COVER|SHIELD)|\bVIRTUAL|\bMASK\s+\d+|\bRECT\b)',ln):
                        raise ValueError('Unqualified net routing form: '+ln)
                    m=re.search(r'(?:\+\s+ROUTED|\bNEW)\s+(MET[123])\b',ln)
                    if not m: continue
                    pts=[]; ext=[]
                    for point_words in re.findall(r'\(\s*([^()]*)\s*\)',ln[m.end():]):
                        w=point_words.split()
                        if len(w) not in (2,3): raise ValueError('Malformed routed point '+ln)
                        coords=tuple(pts[-1][i] if v=='*' else int(v) for i,v in enumerate(w[:2]))
                        pts.append(coords);ext.append(w[2:])
                    if not pts: raise ValueError('Missing route coordinates: '+ln)
                    suffix=ln.rsplit(')',1)[1].strip().strip(' ;')
                    if len(pts)>=2: self.paths[path_key(LAYERS[m[1]],pts)].append(net)
                    if suffix:
                        if len(suffix.split())!=1: raise ValueError('Unsupported via array/transform '+ln)
                        self.vias[(suffix,pts[-1])].append(net)
                    elif len(pts)==1: raise ValueError('Single point without via '+ln)
        for pin,net in self.wildcards:
            for inst,master in self.components.items():
                if pin in lef[master][1]: self.set_endpoint(net,(inst,pin))
        for pin,(net,_) in self.ports.items():
            if self.pin_net.get(('PIN',pin))!=net: raise ValueError('BTerm net mismatch '+pin)
        for inst,master in self.components.items():
            for pin in lef[master][1]:
                if (inst,pin) not in self.pin_net: self.unconnected.add((inst,pin))

    def set_endpoint(self,net,p):
        prior=self.pin_net.get(p)
        if prior is not None and prior!=net: raise ValueError('Conflicting DEF endpoint '+str(p))
        self.pin_net[p]=net;self.ends[net].add(p)

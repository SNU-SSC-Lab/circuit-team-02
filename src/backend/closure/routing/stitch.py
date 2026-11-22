"""Replace private access abstractions with original macro names and explicit net metal."""
from pathlib import Path
import collections,json,re,sys

def transform(v,x,y):
    if v['orient'] in ('FN','S'):x=v['w']-x
    if v['orient'] in ('FS','S'):y=v['h']-y
    return (x+v['x'],y+v['y'])

def line(layer,p,q):
    return '      NEW '+layer+' ( %d %d ) ( %d %d )'%(*p,*q)

def restore(d):
    data=(d/'abstract_routed.def').read_text()
    instances=json.loads((d/'escapes.json').read_text())
    via=next(n for n in re.findall(r'(?m)^    - (\S+) \+ VIARULE V12 ',data))
    for a,b in {v['alias']:v['master'] for v in instances.values()}.items():
        data=re.sub(r'(?m)^(    - \S+ )'+re.escape(a)+r'( \+)',lambda m:m[1]+b+m[2],data)
    assert not re.search(r'(?m)^    - \S+ \w+_RC[0-9a-f]+ ',data)
    header=re.search(r'(?ms)^NETS (\d+) ;(.*?)^END NETS',data);parts=header[2]
    assignments={};added=0
    def fix(match):
        nonlocal added
        name,body=match.groups();nets=[]
        endpoints=body.split('+')[0]
        for inst,pin in re.findall(r'\( (\S+) (\S+) \)',endpoints):
            v=instances.get(inst)
            if not v or pin not in v['escapes']:continue
            a=v['escapes'][pin];key=inst+'/'+pin;assert key not in assignments;assignments[key]=name
            walk=[transform(v,*p) for p in a['walk']]
            for p,q in zip(walk,walk[1:]):
                if p!=q:nets.append(line('MET1',p,q))
            center=transform(v,a['x'],a['y'])
            nets.append('      NEW MET1 ( %d %d ) %s'%(*center,via))
            tip=transform(v,a['tx'],a['y'])
            if tip!=center:nets.append(line('MET2',center,tip))
        if nets and '+ ROUTED' not in body:
            nets[0]=nets[0].replace('NEW ','+ ROUTED ',1)
        added+=len(nets)
        return '    - '+name+body.rstrip()+'\n'+'\n'.join(nets)+' ;'
    modified=re.sub(r'(?ms)^    - (\S+)( .*?) ;',fix,parts)
    assert len(re.findall(r'(?m)^    - ',parts))==int(header[1]) and added
    data=data[:header.start(2)]+modified+data[header.end(2):]
    (d/'restored.def').write_text(data)
    (d/'stitched.json').write_text(json.dumps(dict(connected_escapes=len(assignments),added_routes=added,assignments=assignments),indent=2))
    return len(assignments)
if __name__=='__main__':print(restore(Path(sys.argv[1])))

"""KLayout batch implementation mask comparison, using independent expected composition."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import pya


def read(path):
    ly = pya.Layout()
    ly.read(str(path))
    if ly.dbu != 0.001:
        raise ValueError('Expected nanometre database units')
    return ly


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def direct(cell):
    result = Counter()
    for inst in cell.each_inst():
        orient = inst.cplx_trans
        na, nb = (inst.na, inst.nb) if inst.is_regular_array() else (1, 1)
        for a in range(na):
            for b in range(nb):
                x = orient.disp.x + a*inst.a.x + b*inst.b.x
                y = orient.disp.y + a*inst.a.y + b*inst.b.y
                result[(inst.cell.name,orient.mag,orient.angle,orient.is_mirror(),x,y)] += 1
    return result


def count_direct_refs(cell):
    out = Counter()
    for entry, count in direct(cell).items():
        out[entry[0]] += count
    return out


def all_refs(root):
    cells = {}
    todo = [root]
    while todo:
        cur = todo.pop()
        if cur.name in cells:
            continue
        cells[cur.name] = cur
        todo.extend(i.cell for i in cur.each_inst())
    return cells


def shapes(cell, ly, pair):
    li = ly.find_layer(*pair)
    if li is None:
        return pya.Region()
    return pya.Region(cell.begin_shapes_rec(li))


def compare(source, source_ly, dest, dest_ly):
    src = {(i.layer,i.datatype) for i in source_ly.layer_infos()}
    dst = {(i.layer,i.datatype) for i in dest_ly.layer_infos()}
    delta = {}
    for pair in sorted(src | dst):
        area = (shapes(source,source_ly,pair) ^ shapes(dest,dest_ly,pair)).area()
        if area:
            delta[f'{pair[0]}/{pair[1]}'] = area
    before, after = all_refs(source), all_refs(dest)
    changed = sorted(name for name in before.keys() & after.keys()
                     if direct(before[name]) != direct(after[name]))
    return dict(mask_xor_nm2=delta,layer_union_size=len(src | dst),
                destination_only_layers=[f'{l}/{d}' for l,d in sorted(dst-src)],
                missing_hierarchy=sorted(before.keys()-after.keys()),extra_hierarchy=sorted(after.keys()-before.keys()),
                changed_direct_reference_transforms=changed,source_reachable_master_count=len(before))


def check(cfg):
    contract = json.loads(Path(cfg['contract']).read_text())
    source = {}
    for key in ('gpio','template','core_gds'):
        fname = cfg['sources'][key]
        if sha(fname) != contract['source_sha256'][key]:
            raise ValueError('Input source/hash mismatch: ' + key)
        source[key] = read(fname)
    dst = read(cfg['gds'])
    problems = []
    top, fabric, core = (dst.cell(contract[k]) for k in ('top','fabric','core'))
    if len(dst.top_cells()) != 1 or top is None or dst.top_cell() != top:
        raise ValueError('Missing/ambiguous design root')
    if fabric is None or core is None:
        raise ValueError('Fabric or core missing')
    if count_direct_refs(top) != Counter([fabric.name,core.name]):
        problems.append('wrong_top_composition')
    actual = count_direct_refs(fabric)
    expected = Counter(contract['fabric_instances'])
    if actual != expected:
        problems.append('fabric_instance_counts')
    actual_core = count_direct_refs(core)
    if any(actual_core[n] != count for n,count in contract['core_def_instances'].items()):
        problems.append('core_def_instance_counts')
    comparisons = {}
    for key, spec in contract['source_roles'].items():
        lib = source[spec['source']]
        cell = lib.cell(spec['name'])
        dst_cell = dst.cell(spec['name'])
        if cell is None or dst_cell is None:
            comparisons[key] = {'source_present':cell is not None,'destination_present':dst_cell is not None}
            problems.append('missing_source_or_destination:'+key)
            continue
        cmp = compare(cell,lib,dst_cell,dst)
        comparisons[key] = cmp
        if any(cmp[n] for n in ('mask_xor_nm2','missing_hierarchy','extra_hierarchy','changed_direct_reference_transforms')):
            problems.append('source_or_hierarchy_difference:'+key)
    if set(comparisons) != set(contract['expected_masters']):
        raise ValueError('Incomplete source contract')
    return dict(schema='t2-native-master-mask-2',status='FINDINGS' if problems else 'CLEAR',
                source_contract_sha256=sha(cfg['contract']),chip_sha256=sha(cfg['gds']),
                comparison='All polygonal masks on the union of numeric layers/datatype, including destination-only layers. TEXT annotations handled separately.',
                expected_fabric_references=sum(expected.values()),actual_fabric_references=sum(actual.values()),
                expected_fabric_masters=dict(expected),actual_fabric_masters=dict(actual),expected_core_instances=sum(contract['core_def_instances'].values()),
                comparisons=comparisons,findings=problems)


def control(cfg):
    layout = read(cfg['gds'])
    contract = json.loads(Path(cfg['contract']).read_text())
    target = next(n for n,c in sorted(contract['fabric_instances'].items()) if c and contract['source_roles'][n]['source']=='gpio')
    master = layout.cell(target)
    if master is None:
        raise ValueError('Control target absent')
    if cfg['mode'] == 'destination_layer':
        pair = next((layer,15) for layer in range(250,1,-1) if layout.find_layer(layer,15) is None)
        lower = master.bbox().p1
        box = pya.Box(lower.x,lower.y,lower.x+20,lower.y+30)
        master.shapes(layout.layer(*pair)).insert(box)
        change = dict(master=target,added_layer=list(pair),area_nm2=box.area())
    elif cfg['mode'] == 'missing_master':
        new = 'QA_SOURCE_MASTER_MISSING'
        if layout.cell(new) is not None:
            raise ValueError('Negative fixture master name is occupied')
        master.name = new
        change = dict(master=target,renamed=new)
    else:
        raise ValueError('Unsupported physical control mode')
    dest = Path(cfg['changed_gds'])
    if dest.exists():
        raise ValueError('Refusing to replace existing control GDS')
    layout.write(str(dest))
    return dict(schema='t2-physical-source-control-1',input_sha256=sha(cfg['gds']),changed_sha256=sha(dest),change=change)


config = json.loads(Path(os.environ['READINESS_COMPARE_CONFIG']).read_text())
result = check(config) if config['mode']=='compare' else control(config)
with Path(config['report']).open('x',encoding='utf8') as stream:
    json.dump(result,stream,indent=2)
    stream.write('\n')
print(result.get('status','CONTROL_WRITTEN'),result.get('findings',result.get('change')))
if result.get('findings'):
    raise RuntimeError('Physical master comparison rejected the GDS. See the stored report.')

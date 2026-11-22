"""Validate the implementation geometry reports, actual GDS controls and construction witnesses."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from chip_report_gate import assess
from geometry_contract import digest, write_new


def read(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def checked_file(root, name):
    root = root.resolve()
    if not isinstance(name,str) or Path(name).name != name or not name:
        raise ValueError('A plain control basename is required')
    candidate = root / name
    if candidate.is_symlink() or not candidate.is_file() or candidate.resolve().parent != root:
        raise ValueError('Missing/unconfined control file: ' + name)
    return candidate


def reconcile(graph, witnesses, name, findings):
    items = graph['probes']
    observed = {row['endpoint']:row for row in items}
    if len(observed) != len(items) or set(observed) != set(witnesses):
        raise ValueError(name + ': terminal identity set differs from construction')
    owners = defaultdict(set)
    nets = defaultdict(set)
    for endpoint, known in witnesses.items():
        row = observed[endpoint]
        if any(row.get(key) != known[key] for key in ('net','group','layer','xy')):
            raise ValueError(name + ': terminal descriptor differs from construction: ' + endpoint)
        components = row['components']
        if len(components) != 1 or any(type(c) is not int or c < 0 for c in components):
            findings.add(name+'.ambiguous_components:'+endpoint)
            continue
        ident = components[0]
        owners[ident].add(known['net'])
        nets[known['net']].add(ident)
    if any(len(s)>1 for s in owners.values()):
        findings.add(name+'.witnessed_short')
    if any(len(s)>1 for s in nets.values()):
        findings.add(name+'.witnessed_open')


def evaluate(report, interface, native, controls_readback, contract, contract_sha, gds_hash, data_dir):
    result = assess(report,interface,gds_hash=gds_hash,
                    expected_masters=set(contract['expected_masters']),top=contract['top'])
    findings = set(result['findings'])
    witnesses = contract['expected_probes']
    if not witnesses or dict(Counter(v['group'] for v in witnesses.values())) != contract['groups']:
        raise ValueError('Construction witness groups disagree')
    for name in ('package_graph','assembled_graph'):
        reconcile(report[name],witnesses,name,findings)
    if interface['added_rectangles'] != contract['added_rectangles']:
        raise ValueError('Interface shape population differs from construction')
    if native.get('schema')!='t2-native-master-mask-2' or native['chip_sha256']!=gds_hash or native['source_contract_sha256']!=contract_sha:
        raise ValueError('Native source mask comparison belongs to different inputs')
    if set(native['comparisons'])!=set(contract['expected_masters']):
        raise ValueError('Source mask comparisons omit a required master')
    if native['actual_fabric_masters']!=contract['fabric_instances']:
        findings.add('source.fabric_reference_count')
    if native['actual_fabric_references']!=sum(contract['fabric_instances'].values()):
        findings.add('source.fabric_reference_total')
    if native['findings'] or native['status']!='CLEAR':
        findings.add('source.native_mask_or_hierarchy')
    for key,row in native['comparisons'].items():
        if not isinstance(row.get('layer_union_size'),int) or row['layer_union_size'] <= 0:
            raise ValueError('No native layer-union coverage for '+key)
        if any(row.get(k) != v for k,v in (('mask_xor_nm2',{}),('changed_direct_reference_transforms',[]),
                                          ('extra_hierarchy',[]),('missing_hierarchy',[]))):
            findings.add('source.mask_or_reference:'+key)
    calculated = {}
    if controls_readback['nominal_sha256']!=gds_hash or set(controls_readback['native_reexecution'])!={'removed_segment','added_short'}:
        raise ValueError('Independent control readback does not identify these nominal bytes')
    for mode in ('removed_segment','added_short'):
        rec = report['controls'][mode]
        path = checked_file(data_dir,rec['file'])
        observed = digest(path)
        if observed != rec['file_sha256'] or observed == gds_hash or observed in calculated.values():
            raise ValueError('Changed-layout bytes do not match the distinct physical control: '+mode)
        calculated[mode] = observed
        outcome = rec['outcome']
        readback = controls_readback['native_reexecution'][mode]
        if readback['gds_sha256']!=observed or set(readback['checked'])!={'assembled','package'}:
            raise ValueError('Control readback missed the changed GDS or one graph')
        for check in readback['checked'].values():
            if check['unhit'] or check['malformed_placements'] or check['witnesses']!=len(witnesses):
                findings.add('control.incomplete_reopened_graph:'+mode)
            if set(check['opens'])!=set(outcome['opens']) or sorted(map(sorted,check['shorts']))!=sorted(map(sorted,outcome['shorts'])):
                findings.add('control.report_disagrees_with_actual_readback:'+mode)
        if not isinstance(outcome.get('unhit'),list) or not isinstance(outcome.get('malformed_cut_centers'),dict):
            raise ValueError('Missing detailed control result')
        if outcome['unhit'] or outcome['malformed_cut_centers']:
            findings.add('control.unrelated_findings:'+mode)
        if mode=='removed_segment':
            groups = outcome['opens'].get('CLK',[])
            if (set(outcome['opens']) != {'CLK'} or len(set(groups)) < 2 or outcome['shorts']):
                findings.add('control.unexpected_open_witness')
        else:
            groups = outcome['shorts']
            if not groups or not all(isinstance(item,list) and len(set(item)) >= 2 for item in groups):
                findings.add('control.unexpected_short_witness')
            elif outcome['opens'] or not any('CLK' in item for item in groups):
                findings.add('control.wrong_short_ownership')
    for level in ('fabric','chip'):
        block = report['cut_checks'][level]
        if any(block['unique'][k] > v for k,v in block['raw'].items()):
            raise ValueError('Unique cut count exceeds raw population')
        lpath = checked_file(data_dir,block['list_file'])
        if digest(lpath)!=block['sha256']:
            raise ValueError('Cut evidence file hash mismatch')
        with lpath.open(encoding='utf8') as stream:
            counts = Counter()
            for line in stream:
                lower,upper,*rest = json.loads(line)
                counts[f'{upper}-{lower}'] += 1
        if any(counts[k]!=v['pairs'] for k,v in block['pairs'].items()) or set(counts)-set(block['pairs']):
            raise ValueError('Cut evidence file contradicts the reported pair count')
    return dict(schema='t2-chip-geometry-evidence-2',
                status='IMPLEMENTATION_GEOMETRY_FINDINGS' if findings else 'IMPLEMENTATION_GEOMETRY_CLEAR',
                chip_sha256=gds_hash,source_contract_sha256=contract_sha,findings=sorted(findings),
                witnesses_per_graph=len(witnesses),witness_groups=contract['groups'],changed_layout_sha256=calculated,
                source_masters=sorted(native['comparisons']),source_reference_check='effective instance transforms and polygonal mask XOR',
                limits='Metal witnesses, selected cut pairs, source geometry, grid, and interface only. Foundry rules, devices, ESD, bonded assembly and signoff remain separate.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for field in ('report','interface','source-mask','control-readback','contract','gds','controls-dir','out'):
        p.add_argument('--'+field,type=Path,required=True)
    a = p.parse_args()
    result = evaluate(read(a.report),read(a.interface),read(a.source_mask),read(a.control_readback),read(a.contract),
                      digest(a.contract),digest(a.gds),a.controls_dir)
    result['input_sha256'] = {k:digest(getattr(a,k)) for k in ('gds','report','interface','source_mask','control_readback','contract')}
    write_new(a.out,result)
    print(result['status'],result['witnesses_per_graph'],len(result['source_masters']),result['findings'])
    return int(bool(result['findings']))


if __name__=='__main__':
    try:
        sys.exit(main())
    except (OSError,KeyError,ValueError,TypeError) as err:
        print('INPUT_OR_REPORT_ERROR:',err,file=sys.stderr)
        sys.exit(2)

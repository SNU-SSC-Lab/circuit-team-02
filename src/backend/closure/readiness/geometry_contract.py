"""Build a private chip geometry contract from construction inputs, before reading any result."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_new(path, data):
    with Path(path).open('x', encoding='utf8') as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write('\n')


def components(path):
    source = Path(path).read_text(encoding='utf8')
    block = re.search(r'(?ms)^COMPONENTS\s+(\d+)\s*;(.*?)^END COMPONENTS\b', source)
    if not block:
        raise ValueError('No components in DEF')
    rows = re.findall(r'(?m)^\s*-\s+(\S+)\s+(\S+)\s+', block[2])
    if len(rows) != int(block[1]) or len(dict(rows)) != len(rows):
        raise ValueError('Invalid DEF component inventory')
    return dict(rows)


def declare_witnesses(pinmap):
    expected = {}
    seen_pads = set()
    for pad in pinmap:
        i = int(pad['provisional_sop_pin'])
        if i in seen_pads:
            raise ValueError('Repeated pad identifier')
        seen_pads.add(i)
        prefix = f'p{i}_'
        master, name = pad['gpio_master'], pad['logical_function']
        if master == 'IOFILLER':
            if name != 'NC_GROUNDED':
                raise ValueError('Missing intended passive pad tie')
            expected[prefix+'passive_land'] = ('VSS','unused',36)
            continue
        signal = master in ('PIC','POB4')
        if not signal and (name not in ('VDD','VSS') or master != 'P'+name):
            raise ValueError('Unsupported pad role')
        leaf_pin = ('Y' if master == 'PIC' else 'A') if signal else name
        expected[prefix+'bond'] = (('BOND_'+name) if signal else name,'bond',36)
        expected[prefix+leaf_pin] = (name,'gpio_terminal',34)
        for supply in ('VDD','VSS'):
            for rail in range(2):
                expected[f'{prefix}{supply}_rail{rail}'] = (supply,'rail',36)
        endpoint = 'core_'+name if signal else f'core_{name}_feed{i}'
        if endpoint in expected:
            raise ValueError('Repeated core endpoint in package map')
        expected[endpoint] = (name,'core_signal' if signal else 'core_pg',36)
    if len(seen_pads) != 28 or len(expected) != 130:
        raise ValueError('Incomplete source pad / witness specification')
    return expected


def derive(build, package_def, core_def, pinmap, fabric, core_abstract):
    meta = json.loads(Path(build).read_text(encoding='utf8'))
    with Path(pinmap).open(encoding='utf8', newline='') as src:
        pad_table = list(csv.DictReader(src))
    expected = declare_witnesses(pad_table)
    witness = {}
    for item in meta['probes']:
        name = item['endpoint']
        if name in witness or name not in expected:
            raise ValueError('Unexpected or duplicated construction witness: ' + name)
        if (item['net'], item['group'], item['layer']) != expected[name]:
            raise ValueError('Endpoint contract disagrees with independent pin map: ' + name)
        xy = item['xy']
        if not isinstance(xy,list) or len(xy) != 2 or any(type(v) is not int for v in xy):
            raise ValueError('Invalid witness coordinates: ' + name)
        witness[name] = dict(net=item['net'],group=item['group'],layer=item['layer'],xy=xy)
    if set(witness) != set(expected):
        raise ValueError('Source assembly omitted declared endpoints')
    pkg = Counter(components(package_def).values())
    if pkg.pop(core_abstract, 0) != 1:
        raise ValueError('Need one core reference in package placement')
    pkg_count = Counter()
    for label, count in pkg.items():
        found = re.fullmatch(r'PKG_(.+)_R(?:0|90|180|270)', label)
        if not found:
            raise ValueError('Unknown package DEF abstraction: ' + label)
        pkg_count[found[1]] += count
    if not pkg_count or not meta['core_name']:
        raise ValueError('Empty source master coverage')
    core_counts = Counter(components(core_def).values())
    if not core_counts:
        raise ValueError('Empty routed core DEF')
    roles = {n:{'source':'template' if n=='PAD80' else 'gpio','name':n} for n in sorted(pkg_count)}
    roles['core'] = {'source':'core_gds','name':meta['core_name']}
    return dict(schema='t2-chip-report-contract-1',top=meta['top_name'],fabric=fabric,core=meta['core_name'],
                expected_masters=sorted(roles),source_roles=roles,fabric_instances=dict(sorted(pkg_count.items())),
                core_def_instances=dict(sorted(core_counts.items())),
                expected_probes=dict(sorted(witness.items())),groups=dict(Counter(s[1] for s in expected.values())),
                added_rectangles=len(meta['drawn']),source_sha256={k:v['sha256'] for k,v in meta['sources'].items()},
                inputs={key:digest(path) for key,path in (('build',build),('package_def',package_def),('core_def',core_def),('pinmap',pinmap))})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('build','package-def','core-def','pinmap','out'):
        p.add_argument('--'+arg, type=Path, required=True)
    p.add_argument('--fabric', required=True)
    p.add_argument('--core-abstract', required=True)
    a = p.parse_args()
    result = derive(a.build,a.package_def,a.core_def,a.pinmap,a.fabric,a.core_abstract)
    write_new(a.out,result)
    print('SOURCE_CONTRACT',len(result['expected_masters']),len(result['expected_probes']),result['groups'])


if __name__ == '__main__':
    main()

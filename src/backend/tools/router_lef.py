"""Derive one private TritonRoute input from the pinned, read-only technology LEF."""
import hashlib
import re
from pathlib import Path

def stage_router_lef(source: Path, destination: Path):
    raw = source.read_bytes()
    text = raw.decode('ascii')
    pattern = r'(?ms)^VIARULE V01 GENERATE DEFAULT\s*\n.*?^END V01\s*\n'
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise ValueError('Expected exactly one non-routing POLY1 contact rule')
    rule = matches[0].group(0)
    if re.findall(r'\bLAYER\s+(\w+)\s*;', rule) != ['POLY1', 'MET1', 'CONT']:
        raise ValueError('V01 no longer matches the reviewed contact stack')
    for name in ('V12','V23'):
        if text.count('VIARULE '+name+' GENERATE DEFAULT') != 1:
            raise ValueError('Missing official metal routing via '+name)
    # This release registers the last masterslice as the accessible base
    # contact layer. Keep both complete declarations and the V01 via rule.
    poly = [re.search(r'(?m)^LAYER '+n+r'\s*\n  TYPE MASTERSLICE ;\s*\nEND '+n+r'\b',text) for n in ('POLY1','POLY2')]
    if not all(poly) or text[poly[0].end():poly[1].start()].strip():
        raise ValueError('Unexpected polysilicon declarations')
    a,b = poly
    compatible = text[:a.start()]+b.group()+text[a.end():b.start()]+a.group()+text[b.end():]
    destination.write_bytes(compatible.encode('ascii'))
    return {'original_sha256':hashlib.sha256(raw).hexdigest(),
            'router_sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),
            'changed_representation':'Swapped complete POLY1/POLY2 masterslice declaration order for the routing reader. Physical stack from original ITF.',
            'all_via_rules_preserved':['V01','V12','V23']}

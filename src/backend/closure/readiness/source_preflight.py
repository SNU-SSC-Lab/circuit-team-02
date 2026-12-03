"""Read-only CDL/SPICE circuit hierarchy preflight. Does NOT perform LVS.

Supported circuit syntax: .SUBCKT/.ENDS, relative .INCLUDE, X calls, 4-terminal
M devices, 2-terminal R/C/D. Parameters on instance lines must be key=value.
Simulator controls, behavioral devices, encrypted decks, parameterized subcircuits
and unsupported dialects are rejected rather than silently certified. Model names
are a separate, explicitly reviewed contract; parameter fidelity is NOT checked.
"""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
import shlex
import sys
from common import load_json, real_path, sha256, write_new

NAME = re.compile(r'[^\s=]+\Z')
VALUE = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?(?:meg|mil|[tgkmunpf])?\Z', re.I)


@dataclass
class Cell:
    name: str
    pins: list[str]
    location: str
    devices: list[tuple[str, list[str], str, str]] = field(default_factory=list)
    calls: list[tuple[str, list[str], str, str]] = field(default_factory=list)
    instances: set[str] = field(default_factory=set)


def statements(text: str):
    pending = None
    start = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('*'):
            continue
        if '\x00' in line or '$' in line or ';' in line:
            raise ValueError(f'Unsupported inline syntax on line {number}')
        if line.startswith('+'):
            if pending is None:
                raise ValueError('Orphan continuation')
            pending += ' ' + line[1:].strip()
        else:
            if pending is not None:
                yield start, pending
            pending, start = line, number
    if pending is not None:
        yield start, pending


def check(root: Path, entry: str, contract: dict) -> dict:
    if contract.get('schema') != 't2-source-contract-1':
        raise ValueError('Wrong source contract schema')
    top = contract.get('top')
    pins = contract.get('ports')
    models = contract.get('device_models')
    empty = contract.get('physical_only_empty_cells', {})
    if not isinstance(top, str) or not top or not isinstance(pins, list) or not pins:
        raise ValueError('Top/ports must be specified')
    if any(not isinstance(x, str) or not NAME.fullmatch(x) for x in pins):
        raise ValueError('Bad port')
    if len({x.lower() for x in pins}) != len(pins):
        raise ValueError('Duplicate expected port')
    if not isinstance(models, list) or any(not isinstance(x, str) or not x for x in models):
        raise ValueError('Explicit model names required')
    if len({x.lower() for x in models}) != len(models):
        raise ValueError('Duplicate model name')
    if not isinstance(empty, dict) or any(not isinstance(v, str) or not v.strip() for v in empty.values()):
        raise ValueError('Every empty physical-only cell requires a documented reason')
    empty = {k.lower(): v for k, v in empty.items()}
    known_models = {x.lower() for x in models}
    cells: dict[str, Cell] = {}
    inputs: dict[str, str] = {}
    stack: list[str] = []

    def read(name: str):
        if name in stack:
            raise ValueError('Include cycle: ' + ' -> '.join(stack + [name]))
        if name in inputs:
            raise ValueError('File included more than once: ' + name)
        path = real_path(root, name)
        stack.append(name)
        inputs[name] = sha256(path)
        current = None
        for line_no, line in statements(path.read_text(encoding='utf-8')):
            loc = f'{name}:{line_no}'
            tokens = shlex.split(line, posix=True)
            if not tokens:
                continue
            verb = tokens[0].upper()
            if verb == '.INCLUDE':
                if current is not None or len(tokens) != 2:
                    raise ValueError('Invalid .INCLUDE at ' + loc)
                include = Path(tokens[1])
                if include.is_absolute() or any(p in ('..', '.') for p in include.parts) or '\\' in tokens[1]:
                    raise ValueError('Unsafe include at ' + loc)
                read((Path(name).parent / include).as_posix())
            elif verb == '.SUBCKT':
                if current is not None or len(tokens) < 3 or any('=' in t or t.upper() == 'PARAMS:' for t in tokens):
                    raise ValueError('Unsupported .SUBCKT at ' + loc)
                key = tokens[1].lower()
                if key in cells:
                    raise ValueError('Duplicate subcircuit at ' + loc)
                p = tokens[2:]
                if len({x.lower() for x in p}) != len(p):
                    raise ValueError('Duplicate cell port at ' + loc)
                current = Cell(tokens[1], p, loc)
                cells[key] = current
            elif verb == '.ENDS':
                if current is None or len(tokens) > 2 or (len(tokens) == 2 and tokens[1].lower() != current.name.lower()):
                    raise ValueError('Mismatched .ENDS at ' + loc)
                current = None
            elif verb == '.END':
                if current is not None or len(tokens) != 1:
                    raise ValueError('Invalid .END at ' + loc)
                # A circuit source file, not a simulator testbench: don't allow
                # data after .END; a second statement would be ambiguous.
                raise ValueError('Remove simulation .END from circuit source: ' + loc)
            elif verb.startswith('.') or current is None:
                raise ValueError('Unsupported/outside-cell statement at ' + loc)
            else:
                instance = tokens[0].lower()
                if instance in current.instances:
                    raise ValueError('Duplicate instance at ' + loc)
                current.instances.add(instance)
                prefix = verb[0]
                if prefix == 'X':
                    body = tokens[1:]
                    positional = []
                    in_params = False
                    for token in body:
                        if '=' in token:
                            if token.startswith('=') or token.endswith('='):
                                raise ValueError('Split parameter unsupported at ' + loc)
                            in_params = True
                        elif in_params:
                            raise ValueError('Positional token after parameter at ' + loc)
                        else:
                            positional.append(token)
                    if len(positional) < 2:
                        raise ValueError('Bad subcircuit call at ' + loc)
                    current.calls.append((tokens[0], positional[:-1], positional[-1], loc))
                elif prefix in 'MRCD':
                    nn = 4 if prefix == 'M' else 2
                    if len(tokens) < nn + 2:
                        raise ValueError('Too few device terminals at ' + loc)
                    nodes = tokens[1:nn+1]
                    model = tokens[nn+1]
                    if any('=' in t for t in nodes + [model]):
                        raise ValueError('Bad device signature at ' + loc)
                    if any('=' not in t or t.startswith('=') or t.endswith('=') for t in tokens[nn+2:]):
                        raise ValueError('Unsupported device parameter syntax at ' + loc)
                    current.devices.append((prefix, nodes, model, loc))
                else:
                    raise ValueError('Unsupported device ' + prefix + ' at ' + loc)
        if current is not None:
            raise ValueError('Unclosed subcircuit: ' + current.name)
        stack.pop()

    read(entry)
    if top.lower() not in cells:
        raise ValueError('Top subcircuit not defined')
    if [x.lower() for x in cells[top.lower()].pins] != [x.lower() for x in pins]:
        raise ValueError('Top ordered port signature differs from contract')
    for cell in cells.values():
        if not cell.devices and not cell.calls and cell.name.lower() not in empty:
            raise ValueError('Undeclared empty/blackbox cell: ' + cell.name)
        for _, nodes, target, loc in cell.calls:
            if target.lower() not in cells:
                raise ValueError('Unresolved cell ' + target + ' at ' + loc)
            if len(nodes) != len(cells[target.lower()].pins):
                raise ValueError('Port-count mismatch for ' + target + ' at ' + loc)
        for kind, _, model, loc in cell.devices:
            if kind in 'RC' and VALUE.fullmatch(model):
                continue
            if model.lower() not in known_models:
                raise ValueError('Unreviewed device model ' + model + ' at ' + loc)
    visiting: set[str] = set()
    visited: set[str] = set()
    def walk(name: str):
        if name in visiting:
            raise ValueError('Recursive circuit hierarchy: ' + name)
        if name in visited:
            return
        visiting.add(name)
        for _, _, target, _ in cells[name].calls:
            walk(target.lower())
        visiting.remove(name)
        visited.add(name)
    # Reject cycles even in a library cell not reachable from selected top.
    for name in cells:
        walk(name)
    reachable: set[str] = set()
    def reach(name: str):
        if name in reachable:
            return
        reachable.add(name)
        for _, _, target, _ in cells[name].calls:
            reach(target.lower())
    reach(top.lower())
    return {
        'schema': 't2-source-signature-preflight-1',
        'status': 'STRUCTURAL_REFERENCE_CLEAR',
        'top': top, 'ports': cells[top.lower()].pins,
        'input_sha256': inputs,
        'defined_subcircuits': len(cells), 'reachable_subcircuits': sorted(reachable),
        'declared_empty_physical_cells': empty,
        'primitive_definitions': dict(Counter(d[0] for c in cells.values() for d in c.devices)),
        'scope': 'Circuit-source syntax, hierarchy, arity and named model references ONLY. Not numerical model validation, physical connectivity, LVS, electrical timing or approval.',
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--entry', required=True)
    p.add_argument('--contract', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    result = check(a.root, a.entry, load_json(a.contract))
    result['contract_sha256'] = sha256(a.contract)
    write_new(a.out, result)
    print(result['status'])
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print('SOURCE_PREFLIGHT_ERROR: ' + str(exc), file=sys.stderr)
        sys.exit(2)

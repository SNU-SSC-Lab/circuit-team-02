"""Admit an explicitly supplied native GPIO export for further top binding.

This is an intake / source syntax check, NOT native export, device extraction,
LVS, PEX, silicon qualification, a license grant or supplier approval.
Reuses the existing sibling source_preflight parser; unsupported dialects fail
closed and original source files are never rewritten.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any
from role_checks import selected_instances, verify_roles

HASH = re.compile(r'[0-9a-f]{64}\Z')
CELLS = {'PIC', 'POB4', 'PVDD', 'PVSS'}
EVIDENCE = ('effective_cdf_receipt', 'provider_pg_bulk_mapping_evidence', 'native_export_log')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def read(path: Path) -> Any:
    def invalid(s):
        raise ValueError('Non-finite JSON: ' + s)
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique,
                      parse_constant=invalid)


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def confined(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('Expected a relative POSIX file path')
    raw = name.split('/')
    if any(x in ('', '.', '..') for x in raw) or PurePosixPath(name).is_absolute():
        raise ValueError('Unsafe source path: ' + name)
    path = root
    for component in raw:
        path = path / component
        if path.is_symlink():
            raise ValueError('Symlink forbidden in evidence path: ' + name)
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError('Missing/unconfined file: ' + name)
    return path


def bound(root: Path, rec: dict) -> Path:
    if not isinstance(rec, dict) or not isinstance(rec.get('sha256'), str) or not HASH.fullmatch(rec['sha256']):
        raise ValueError('An explicit file hash is required')
    path = confined(root, rec.get('path'))
    if digest(path) != rec['sha256']:
        raise ValueError('Changed supplied file: ' + rec['path'])
    if path.stat().st_size == 0:
        raise ValueError('Empty source/evidence file: ' + rec['path'])
    return path


def load_structural():
    folder = Path(__file__).resolve().parent.parent
    source = folder / 'source_preflight.py'
    if not source.is_file():
        raise ValueError('Existing readiness/source_preflight.py is required; do not replace it')
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location('t2_native_structural', source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module, source


def assess(root: Path, intent_path: Path, missing_path: Path) -> dict:
    root = root.resolve(strict=True)
    manifest_path = confined(root, 'provider_binding.json')
    manifest = read(manifest_path)
    intent, missing = read(intent_path), read(missing_path)
    if set(missing) != CELLS:
        raise ValueError('Expected exactly the four previously missing GPIO masters')
    if manifest.get('source') != 'NATIVE_SCHEMATIC_EXPORT' or manifest.get('reviewed') is not True:
        raise ValueError('Native export review not recorded; never auto-set reviewed=true')
    authority = manifest.get('authorization')
    if not isinstance(authority, dict) or authority.get('use_scope') != 'PRIVATE_TEAM_NATIVE_SOURCE':
        raise ValueError('Explicit permitted source-use scope and evidence are required')
    auth_path = bound(root, authority.get('evidence'))
    evidence_files = {key: bound(root, manifest.get(key)) for key in EVIDENCE}
    evidence_files['authorization'] = auth_path
    records = manifest.get('circuit_files')
    if not isinstance(records, list) or not records:
        raise ValueError('No device-bearing circuit sources supplied')
    files = {}
    for rec in records:
        path = bound(root, rec)
        name = path.relative_to(root).as_posix()
        if name in files:
            raise ValueError('Duplicate circuit file: ' + name)
        files[name] = rec['sha256']
    entry = bound(root, manifest.get('native_entry')).relative_to(root).as_posix()
    if entry not in files:
        raise ValueError('Native entry is absent from circuit_files')
    cells = manifest.get('cells')
    if not isinstance(cells, dict) or set(cells) != CELLS:
        raise ValueError('Exactly four native root-cell records are required')
    models = manifest.get('device_models')
    if not isinstance(models, list) or not models or any(not isinstance(x, str) or not x for x in models):
        raise ValueError('Explicit provider device-model name inventory is required')
    structural, parser_path = load_structural()
    results = {}
    for name in sorted(CELLS):
        cell = cells[name]
        if cell.get('oa_schematic_sha256') != missing[name]['oa_schematic']['sha256']:
            raise ValueError('Native OA release mismatch: ' + name)
        order = cell.get('native_term_order')
        if not isinstance(order, list) or not order or any(not isinstance(x, str) for x in order):
            raise ValueError('Missing native port order: ' + name)
        if len({x.casefold() for x in order}) != len(order):
            raise ValueError('Duplicate native formal: ' + name)
        contract = {'schema': 't2-source-contract-1', 'top': name, 'ports': order,
                    'device_models': models, 'physical_only_empty_cells': {}}
        result = structural.check(root, entry, contract)
        if result['input_sha256'] != files:
            raise ValueError('Declared circuit hashes do not exactly cover source include closure')
        if not result['primitive_definitions']:
            raise ValueError('No transistor/passive device definitions in supplied circuits')
        instances = selected_instances(name, intent['gpio_instances'], missing[name])
        for inst in instances.values():
            verify_roles(name, order, cell.get('formal_to_design_role'), inst['named_design_intent'],
                         missing[name], cell.get('terminal_alias_evidence', {}), lambda rec: bound(root, rec))
        results[name] = result
    return {'schema': 't2-native-intake-1', 'status': 'NATIVE_PACKAGE_STRUCTURALLY_ADMISSIBLE',
            'ready_for_named_top_binding': True, 'whole_chip_source_complete': False,
            'manifest_sha256': digest(manifest_path),
            'intent_sha256': digest(intent_path), 'missing_contract_sha256': digest(missing_path),
            'structural_parser_sha256': digest(parser_path), 'circuit_sha256': files,
            'evidence_sha256': {key: digest(path) for key, path in evidence_files.items()},
            'cells': results, 'native_execution_here': 'NOT_EXECUTED',
            'limits': 'Input integrity, declared provenance, recursive syntax, pin arity and permitted role coverage only. '
                      'Recorded review/authority is evidence to examine, not machine-authenticated permission. '
                      'Perform native source-name/device/PG review, named top binding, independent connectivity comparison '
                      'and authorized native elaboration before claiming whole-chip source ready. No physical verification performed.'}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'intent', 'missing', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = assess(args.root, args.intent, args.missing)
        code = 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        report = {'schema': 't2-native-intake-1', 'status': 'BLOCKED_NATIVE_INTAKE',
                  'ready_for_named_top_binding': False, 'whole_chip_source_complete': False,
                  'reason': str(exc), 'formal_DRC_LVS_PEX': 'NOT_EXECUTED'}
        code = 2
    # Evidence never written into the supplied vendor tree and never overwritten.
    root = args.root.resolve()
    destination = args.out.resolve()
    if destination.is_relative_to(root):
        raise ValueError('Write the report outside the supplied native source directory')
    if args.out.is_symlink() or args.out.exists():
        raise ValueError('Report destination must be a new file')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    print(report['status'])
    return code


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print('INTAKE_IO_ERROR:', exc, file=sys.stderr)
        raise SystemExit(2)

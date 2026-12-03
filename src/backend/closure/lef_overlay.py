"""Prepare a PRIVATE conservative cross-cut technology overlay, not an approval.

Adds only explicit cross-layer 0.6 um spacing. Never changes standardcell OBS,
manufactured polygons, existing widths, same-layer spacings or via definitions.
Do not add STACK: it permits aligned same-net stacking, contrary to this PDK.
A successful read_lef is NOT evidence that the router implements either rule.
Require positive/negative routing canaries + final independent GDS cutcheck.
"""
from __future__ import annotations
import argparse
import difflib
from pathlib import Path
import re
from io_utils import sha256, write_new

RULES = (('VIA1', 'CONT', '9.VIA1.S', 24), ('VIA2', 'VIA1', '11.VIA2.S', 26))


def conservative_overlay(text: str) -> tuple[str, list[dict]]:
    if re.search(r'(?m)^\s*MACRO\s', text):
        raise ValueError('Technology file only; never edit cell OBS here')
    work = text
    edits = []
    for layer, lower, rule, page in RULES:
        # Top-level LAYER declarations are independent of nested via LAYER statements.
        pat = re.compile(r'(?ms)^LAYER\s+' + re.escape(layer) + r'\s*\n(.*?)^END\s+' + re.escape(layer) + r'\s*$')
        matches = list(pat.finditer(work))
        if len(matches) != 1:
            raise ValueError('Need one top-level cut layer definition for ' + layer)
        m = matches[0]
        body = m.group(1)
        if not re.search(r'(?m)^\s*TYPE\s+CUT\s*;', body):
            raise ValueError(layer + ' is not CUT')
        if not re.search(r'(?m)^LAYER\s+' + re.escape(lower) + r'\s*$', work[:m.start()]):
            raise ValueError('Lower layer must already be defined: ' + lower)
        if re.search(r'\bSPACING\b[^;]*\bLAYER\s+' + re.escape(lower) + r'\b', body):
            raise ValueError('Existing cross-cut rule requires explicit review; do not duplicate/override')
        new = ('  # T2 PRIVATE RULE-COVERAGE PROBE: NSPL v1.1 p' + str(page) + ' ' + rule + '\n'
               '  SPACING 0.6 LAYER ' + lower + ' ;\n')
        end = m.start(1) + len(body)
        work = work[:end] + new + work[end:]
        edits.append({'layer': layer, 'lower': lower, 'rule': rule, 'page': page, 'inserted_text': new})
    reconstructed = work
    for edit in edits:
        if reconstructed.count(edit['inserted_text']) != 1:
            raise ValueError('Ambiguous overlay reconstruction')
        reconstructed = reconstructed.replace(edit['inserted_text'], '', 1)
    if reconstructed != text:
        raise ValueError('Unexpected edit outside added constraints')
    return work, edits


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--tech', type=Path, required=True)
    ap.add_argument('--expected-tech-sha256', required=True)
    ap.add_argument('--cells', type=Path, required=True)
    ap.add_argument('--expected-cells-sha256', required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--receipt', type=Path, required=True)
    args = ap.parse_args()
    if sha256(args.tech) != args.expected_tech_sha256 or sha256(args.cells) != args.expected_cells_sha256:
        raise ValueError('Input identity mismatch')
    if args.out.resolve() in (args.tech.resolve(), args.cells.resolve()):
        raise ValueError('Cannot overwrite input')
    # Refuse to place PDK-derived data inside any Git worktree discovered via ancestors.
    if any((p / '.git').exists() for p in [args.out.parent, *args.out.parent.parents]):
        raise ValueError('Derived PDK data must be outside Git')
    source = args.tech.read_bytes().decode('ascii')
    result, edits = conservative_overlay(source)
    if args.out.exists() or args.receipt.exists():
        raise FileExistsError('Do not overwrite a prior trial')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('xb') as stream:
        stream.write(result.encode('ascii'))
    write_new(args.receipt, {'status': 'UNQUALIFIED_CONSERVATIVE_PROBE',
            'input_tech_sha256': args.expected_tech_sha256, 'output_tech_sha256': sha256(args.out),
            'unchanged_cells_sha256': sha256(args.cells), 'changes': edits,
            'diff': ''.join(difflib.unified_diff(source.splitlines(True), result.splitlines(True), 'input-tech', 'private-derived-tech')),
            'router_parse_test': 'NOT_EXECUTED', 'negative_rule_canaries': 'NOT_EXECUTED',
            'foundry_approval': 'NOT_CLAIMED',
            'requirement': 'Preserve raw cell OBS; verify both cut rules on final physical GDS, including PG/same-net.'})
    print('UNQUALIFIED_CONSERVATIVE_PROBE')

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, UnicodeError) as exc:
        print('OVERLAY_REFUSED:', exc)
        raise SystemExit(2)

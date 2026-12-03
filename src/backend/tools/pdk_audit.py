"""Extract a small allowlist of local official PDK views. Never edit the archive."""
from __future__ import annotations
import argparse
import io
import re
import tarfile
from pathlib import Path, PurePosixPath
import zipfile
from common import check_runtime, require, sha256, write_json

PDK_SHA = '319377c5e77c568c4dd46414a51ea19746c5ec2a8112ead221d7efa76cbd2953'
ROOT = 'NSPL_05CMOS_PDK_260820'
LIBBASE = 'NSPL_0p5um_Digital_CMOS_2P3M_5V_V1p1_12T'
BASE = ROOT + '/' + LIBBASE + '_PnR/'
MEMBERS = {
 'library.lib': BASE + 'LIB/' + LIBBASE + '_std_tt.lib',
 'tech.lef': BASE + 'LEF/' + LIBBASE + '_tech.lef',
 'cells.lef': BASE + 'LEF/' + LIBBASE + '_std.lef',
 'official_cells.v': BASE + 'VERILOG/' + LIBBASE + '_std.v',
 'cells.cdl': BASE + 'CDL/' + LIBBASE + '_std.cdl',
 'cells.gds': BASE + 'GDS/' + LIBBASE + '_std.gds',
 'layers.layermap': BASE + 'MAP/' + LIBBASE + '_std.layermap',
 'stack.itf': BASE + 'TECH/' + LIBBASE + '_std.itf',
 'reference_start.tcl': BASE + 'Util/icc2_start_cmd.tcl',
 'reference_finish.tcl': BASE + 'Util/icc2_fin_cmd.tcl',
 'gpio.gds': ROOT + '/ETRI_NSPL_GPIO_250610.gds',
 'pad_template.gds': ROOT + '/MPW_PAD_28pin.gds',
}

def balanced(text: str, start: int) -> str:
    """Return a balanced Liberty group; ignore comments and quoted braces."""
    first = text.find('{', start)
    require(first >= 0, 'Group body missing')
    depth, quoted, escaped, comment = 0, False, False, False
    i = first
    while i < len(text):
        c = text[i]
        if comment:
            if text[i:i+2] == '*/':
                comment = False; i += 2; continue
        elif quoted:
            if escaped: escaped = False
            elif c == '\\': escaped = True
            elif c == '"': quoted = False
        elif text[i:i+2] == '/*':
            comment = True; i += 2; continue
        elif c == '"': quoted = True
        elif c == '{': depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0: return text[first:i+1]
        i += 1
    raise ValueError('Unbalanced Liberty group')

def liberty_cells(text: str) -> dict:
    found = {}
    for match in re.finditer(r'(?m)^\s*cell\s*\(\s*([A-Za-z0-9_]+)\s*\)', text):
        name = match.group(1)
        require(name not in found, 'Duplicate Liberty cell')
        group = balanced(text, match.start())
        area = re.search(r'\barea\s*:\s*([0-9.eE+-]+)\s*;', group)
        found[name] = {'area_um2': float(area.group(1)) if area else None,
                       'pins': sorted(re.findall(r'\bpin\s*\(\s*(\w+)\s*\)', group)),
                       'sequential': bool(re.search(r'\b(?:ff|latch)\s*\(', group))}
    require(bool(found), 'No Liberty cells found')
    return found

def inspect_views(directory: Path) -> dict:
    lib = (directory / 'library.lib').read_text()
    tech = (directory / 'tech.lef').read_text()
    cells = (directory / 'cells.lef').read_text()
    verilog = (directory / 'official_cells.v').read_text()
    names = liberty_cells(lib)
    macros = sorted(re.findall(r'^MACRO\s+(\S+)', cells, re.M))
    modules = sorted(re.findall(r'^module\s+(\w+)\s*\(', verilog, re.M))
    layers = {}
    for match in re.finditer(r'^LAYER\s+(\w+)\s*$', tech, re.M):
        name = match.group(1)
        end = re.search(r'^END\s+'+re.escape(name)+r'\s*$', tech[match.end():], re.M)
        require(end is not None, 'Unclosed layer')
        body = tech[match.end():match.end()+end.start()]
        if re.search(r'TYPE\s+ROUTING\s*;', body):
            values = {}
            for key in ('DIRECTION','PITCH','WIDTH','OFFSET'):
                v = re.search(r'\b'+key+r'\s+([^;]+);', body)
                if v: values[key.lower()] = v.group(1).strip()
            layers[name] = values
    dff = re.search(r'module\s+DFFPOSX1\b(.*?)endmodule', verilog, re.S)
    return {'liberty_cells': names, 'lef_macros': macros, 'verilog_modules': modules,
            'missing_lef': sorted(set(names)-set(macros)),
            'missing_verilog': sorted(set(names)-set(modules)),
            'routing_layers': layers, 'site': 'core', 'site_um': [3.2,36.0],
            'corner': {'process': 'TT', 'voltage_V':5.0, 'temperature_C':25.0},
            'time_unit': 'ns', 'capacitance_unit': 'pF',
            'tech_lef_has_rc': bool(re.search(r'\b(?:RESISTANCE|CAPACITANCE)\b', tech)),
            'official_dff_two_edge_model': bool(dff and 'negedge CLK' in dff.group(1) and 'posedge CLK' in dff.group(1)),
            'compatibility': 'OPENROAD_IMPORT_NOT_EXECUTED',
            'findings': [
                'Official FF simulation model requires explicit semantic review; do not shift TB stimulus to hide it.',
                'LATCHX1 CLK/G and TBUFX1/2 EN/E differ across Liberty and Verilog; avoid unused risky cells.',
                'Missing FILL* Verilog modules are physical-only candidates, not automatically missing logic.',
                'Tech LEF has no wire RC; do not use a different PDK RC or present zero-wire timing as final.',
                'MET3 offset differs between tech LEF and ICC2 example: document chosen tracks.',
                'Macro width/site, PG rail abutment, VIA1 OBS geometry, tap strategy and parser diagnostics need review.',
                'GDS/LEF presence alone does not establish a working OpenROAD platform.']}

def extract(pdk_zip: Path, destination: Path) -> dict:
    require(not destination.exists(), 'PDK staging destination already exists')
    require(sha256(pdk_zip) == PDK_SHA, 'Official ZIP hash mismatch: reconcile version; do not bypass')
    destination.mkdir(parents=True)
    index = {}
    with zipfile.ZipFile(pdk_zip) as outer:
        candidates = [x for x in outer.infolist() if x.filename.endswith('/NSPL_05CMOS_PDK_260820.tar.gz') or x.filename == 'NSPL_05CMOS_PDK_260820.tar.gz']
        require(len(candidates) == 1, 'Expected one inner PDK archive')
        require(candidates[0].file_size < 200_000_000, 'Unexpected inner archive size')
        with outer.open(candidates[0]) as packed:
            with tarfile.open(fileobj=packed, mode='r|gz') as tar:
                wanted = {v:k for k,v in MEMBERS.items()}
                for member in tar:
                    name = member.name.removeprefix('./')
                    if name not in wanted: continue
                    require(member.isfile() and not member.issym() and not member.islnk(), 'Unsafe selected archive member')
                    require('..' not in PurePosixPath(name).parts and not name.startswith('/'), 'Unsafe archive name')
                    require(0 <= member.size < 5_000_000, 'Unexpected selected file size')
                    output = destination / wanted[name]
                    require(not output.exists(), 'Duplicate selected member')
                    stream = tar.extractfile(member)
                    require(stream is not None, 'Missing member stream')
                    with output.open('xb') as handle: handle.write(stream.read())
                    index[output.name] = {'source_member': name, 'sha256': sha256(output), 'bytes': output.stat().st_size}
    require(set(index) == set(MEMBERS), 'Required PDK view missing')
    report = inspect_views(destination)
    report['pdk_zip_sha256'] = PDK_SHA
    report['selected_views'] = index
    write_json(destination / 'inventory.json', report)
    return report

def main():
    check_runtime()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pdk-zip', type=Path, required=True)
    p.add_argument('--private-out', type=Path, required=True)
    a = p.parse_args()
    report = extract(a.pdk_zip, a.private_out)
    print('PDK_STATIC_INVENTORY_COMPLETED; not an import, mapping or sign-off PASS')
    print('cells=',len(report['liberty_cells']), 'lef=',len(report['lef_macros']))

if __name__ == '__main__': main()

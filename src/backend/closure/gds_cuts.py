"""Strict, deliberately limited GDSII cut exporter, no EDA dependency.

Supports rectangular BOUNDARY/BOX cuts and unit-magnification orthogonal SREFs.
Rejects AREF, nonrectangular cuts, fractional-nm grids, absolute or arbitrary-angle
transforms. It never silently skips an unsupported hierarchy/shape and reports PASS.
For a different format use and independently qualify export_cuts_klayout.py.
This reader is NOT a layout extractor for LVS, PEX, or full manufacturing DRC.
"""
from __future__ import annotations
import argparse
import math
from pathlib import Path
import struct
from io_utils import sha256, write_new

LAYERS = {31: 'CONT', 33: 'VIA1', 35: 'VIA2'}


def real8(data: bytes) -> float:
    if len(data) != 8:
        raise ValueError('Invalid GDS real length')
    if not any(data):
        return 0.0
    return (-1 if data[0] & 128 else 1) * (int.from_bytes(data[1:], 'big') / (1 << 56)) * 16.0 ** ((data[0] & 127)-64)


def read_stream(path: Path) -> tuple[float, dict[str, list[dict]]]:
    raw = Path(path).read_bytes()
    position = 0
    cells = {}
    cell = None
    element = None
    scale = None
    ended = False
    while position < len(raw):
        if ended:
            if any(raw[position:]):
                raise ValueError('Nonzero bytes after ENDLIB')
            break
        if position + 4 > len(raw):
            raise ValueError('Truncated GDS header')
        size, tag, dtype = struct.unpack_from('>HBB', raw, position)
        if size < 4 or size % 2 or position + size > len(raw):
            raise ValueError('Invalid/truncated GDS record')
        body = raw[position+4:position+size]
        position += size
        if tag == 3:
            if scale is not None or len(body) != 16:
                raise ValueError('Invalid/duplicate UNITS')
            scale = real8(body[8:]) * 1e9
        elif tag == 6:
            if cell is not None:
                raise ValueError('Nested STRNAME')
            cell = body.rstrip(b'\0').decode('ascii')
            if cell in cells:
                raise ValueError('Duplicate structure name')
            cells[cell] = []
        elif tag == 7:
            if cell is None or element is not None:
                raise ValueError('Invalid ENDSTR')
            cell = None
        elif tag == 4:
            if cell is not None or element is not None:
                raise ValueError('Unclosed structure before ENDLIB')
            ended = True
        elif tag in (8, 9, 10, 11, 12, 21, 45):
            if cell is None or element is not None:
                raise ValueError('Invalid element nesting')
            element = {'kind': tag}
        elif tag == 17:
            if element is None or cell is None:
                raise ValueError('Orphan ENDEL')
            cells[cell].append(element)
            element = None
        elif element is not None:
            if tag in (13, 14, 22, 46):
                if len(body) != 2:
                    raise ValueError('Invalid layer/datatype')
                element[{13: 'layer', 14: 'datatype', 22: 'texttype', 46: 'boxtype'}[tag]] = struct.unpack('>h', body)[0]
            elif tag == 16:
                if len(body) % 8:
                    raise ValueError('Invalid XY coordinates')
                values = struct.unpack('>' + 'i' * (len(body)//4), body)
                element['xy'] = list(zip(values[::2], values[1::2]))
            elif tag == 18:
                element['sname'] = body.rstrip(b'\0').decode('ascii')
            elif tag == 26:
                if len(body) != 2:
                    raise ValueError('Invalid STRANS')
                element['strans'] = int.from_bytes(body, 'big')
            elif tag in (27, 28):
                element['mag' if tag == 27 else 'angle'] = real8(body)
    if not ended or not cells or scale is None or not math.isfinite(scale) or scale <= 0:
        raise ValueError('Incomplete GDS library')
    if not math.isclose(scale, round(scale), abs_tol=1e-7) or round(scale) <= 0:
        raise ValueError('Fractional nanometre DBU unsupported; use qualified KLayout exporter')
    return int(round(scale)), cells


def rectangle(points: list[tuple[int, int]]) -> list[int]:
    if len(points) < 5 or points[0] != points[-1]:
        raise ValueError('Unclosed/degenerate cut polygon')
    xs, ys = zip(*points)
    b = [min(xs), min(ys), max(xs), max(ys)]
    area2 = 0
    for (x, y), (u, v) in zip(points, points[1:]):
        if x != u and y != v:
            raise ValueError('Nonrectilinear cut')
        area2 += x*v-u*y
    if b[0] == b[2] or b[1] == b[3] or abs(area2) != 2*(b[2]-b[0])*(b[3]-b[1]):
        raise ValueError('Nonrectangular cut; no bounding-box approximation')
    return b


def combine(a: tuple, b: tuple) -> tuple:
    return (a[0]*b[0]+a[1]*b[2], a[0]*b[1]+a[1]*b[3],
            a[2]*b[0]+a[3]*b[2], a[2]*b[1]+a[3]*b[3],
            a[0]*b[4]+a[1]*b[5]+a[4], a[2]*b[4]+a[3]*b[5]+a[5])


def ref_transform(el: dict, nm_per_dbu: int) -> tuple:
    if el.get('kind') != 10 or len(el.get('xy', [])) != 1:
        raise ValueError('AREF/unknown reference not supported')
    if el.get('strans', 0) & ~0x8000 or el.get('mag', 1) != 1:
        raise ValueError('Absolute/nonunit SREF transformation not supported')
    angle = el.get('angle', 0)
    if not math.isfinite(angle) or not math.isclose(angle % 90, 0, abs_tol=1e-8):
        raise ValueError('Nonorthogonal rotation')
    rotation = int(round(angle/90)) % 4
    co, si = ((1, 0), (0, 1), (-1, 0), (0, -1))[rotation]
    fy = -1 if el.get('strans', 0) & 0x8000 else 1
    x, y = el['xy'][0]
    return (co, -si*fy, si, co*fy, x*nm_per_dbu, y*nm_per_dbu)


def export(path: Path, top: str) -> dict:
    unit, cells = read_stream(path)
    if top not in cells:
        raise ValueError('Requested top is missing')
    records = []
    def walk(name, transform, parents, lineage):
        if name in parents:
            raise ValueError('Cyclic GDS hierarchy')
        if name not in cells:
            raise ValueError('Missing referenced cell: ' + name)
        for i, el in enumerate(cells[name]):
            ident = lineage + '/' + str(i)
            if el['kind'] in (10, 11):
                if 'sname' not in el:
                    raise ValueError('Reference without SNAME')
                walk(el['sname'], combine(transform, ref_transform(el, unit)), parents+(name,), ident)
            elif el.get('layer') in LAYERS and el['kind'] != 12:
                if el['kind'] not in (8, 45):
                    raise ValueError('Nonpolygon cut shape')
                if el.get('datatype', el.get('boxtype', 0)) != 0:
                    raise ValueError('Unexpected cut datatype; validate layer mapping')
                points = []
                for x, y in el.get('xy', []):
                    x, y = x*unit, y*unit
                    points.append((transform[0]*x+transform[1]*y+transform[4],
                                   transform[2]*x+transform[3]*y+transform[5]))
                records.append({'id': ident, 'layer': LAYERS[el['layer']], 'bbox_nm': rectangle(points)})
    walk(top, (1, 0, 0, 1, 0, 0), (), top)
    return {'schema': 't2-cut-rectangles-1', 'units': 'nm', 'gds_sha256': sha256(path),
            'top': top, 'coverage': 'ALL_HIERARCHY_ALL_CUTS', 'unsupported_shapes': 0,
            'exporter': 'gds_cuts.py strict orthogonal subset', 'rectangles': records}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--gds', type=Path, required=True)
    ap.add_argument('--top', required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    data = export(args.gds, args.top)
    write_new(args.out, data)
    print('EXPORTED_RECTANGLES', len(data['rectangles']))

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, UnicodeError, struct.error) as exc:
        print('INCOMPLETE_EVIDENCE:', exc)
        raise SystemExit(2)

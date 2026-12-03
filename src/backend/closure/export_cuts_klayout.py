"""KLayout batch alternative for the strict GDS reader, requires local qualification.

WSL Bash example (from closure directory):
klayout -b -r export_cuts_klayout.py -rd input=/private/chip.gds \
  -rd top_name=t2_chip_top -rd output=/private/new_cuts.json

The exact command/API has NOT been run in the GPT build environment. Codex must
cross-check this exporter against gds_cuts.py on the supplied old GDS, synthetic
SREF/AREF/rotations and deliberately unsupported cut shapes before relying on it.
"""
from pathlib import Path
import math
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from io_utils import sha256, write_new
import pya


def run(source, selected_top, dest):
    layout = pya.Layout()
    layout.read(str(source))
    top = layout.cell(selected_top)
    if top is None:
        raise ValueError('Missing requested top')
    factor = layout.dbu * 1000.0
    records = []
    for layer, name in ((31, 'CONT'), (33, 'VIA1'), (35, 'VIA2')):
        # Do not silently discard a different datatype on a required cut layer.
        for index in layout.layer_indices():
            li = layout.get_info(index)
            if li.layer == layer and li.datatype != 0:
                it = top.begin_shapes_rec(index)
                while not it.at_end():
                    if not it.shape().is_text():
                        raise ValueError('Unexpected cut datatype')
                    it.next()
        index = layout.find_layer(pya.LayerInfo(layer, 0))
        if index is None or index < 0:
            raise ValueError('Missing cut layer: ' + name)
        iterator = top.begin_shapes_rec(index)
        ordinal = 0
        while not iterator.at_end():
            shape = iterator.shape()
            if shape.is_text():
                iterator.next()
                continue
            if not (shape.is_box() or shape.is_polygon() or shape.is_simple_polygon()):
                raise ValueError('Unsupported cut shape: ' + name)
            polygon = shape.polygon.transformed(iterator.trans())
            box = polygon.bbox()
            if polygon.area() != box.area() or box.area() <= 0:
                raise ValueError('Nonrectangular cut; no bbox approximation')
            values = [box.left * factor, box.bottom * factor, box.right * factor, box.top * factor]
            if any(not math.isclose(v, round(v), abs_tol=1e-6) for v in values):
                raise ValueError('Fractional nanometre coordinates')
            records.append({'id': name + ':' + str(ordinal), 'layer': name,
                            'bbox_nm': [int(round(v)) for v in values]})
            ordinal += 1
            iterator.next()
    data = {'schema': 't2-cut-rectangles-1', 'units': 'nm', 'gds_sha256': sha256(Path(source)),
            'top': selected_top, 'coverage': 'ALL_HIERARCHY_ALL_CUTS', 'unsupported_shapes': 0,
            'exporter': 'KLayout recursive shapes; local version qualification required', 'rectangles': records}
    write_new(Path(dest), data)
    print('EXPORTED_RECTANGLES', len(records))

if __name__ == '__main__':
    try:
        run(Path(input), top_name, Path(output))
    except Exception as exc:
        print('INCOMPLETE_EVIDENCE:', exc)
        raise

"""Independent synthetic regressions for routed metal geometry. Run directly."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from check_signal_geometry import Graph, analyze, geometry_union_area
from mask_geometry import Element, area, rectangles, transform
from route_labels import placement
from rules.stream_builder import cell, write


class MetalTests(unittest.TestCase):
    def test_concave_manhattan_boundary(self):
        polygon = Element(8, 0, xy=((0, 0), (6, 0), (6, 2), (2, 2),
                                   (2, 5), (0, 5), (0, 0)))
        boxes = list(rectangles(polygon))
        self.assertEqual(18, sum(map(area, boxes)))
        self.assertEqual(18, geometry_union_area(boxes))
        self.assertEqual(20, geometry_union_area([*boxes, (1, 2, 3, 4)]))

    def test_reverse_path_direction_with_asymmetric_extensions(self):
        path = Element(9, 0, xy=((15, 5), (5, 5)), width=4,
                       path_type=4, first_ext=3, last_ext=1)
        self.assertEqual([(4, 3, 18, 7)], list(rectangles(path)))
        path.xy = ((3, 5), (3, -5))
        self.assertEqual([(1, -6, 5, 8)], list(rectangles(path)))

    def test_endpoint_adjacency_and_tangency(self):
        graph = Graph()
        first = graph.add(32, (0, 0, 10, 10), 'A', 'first')
        edge = graph.add(32, (10, 2, 20, 8), 'A', 'shared edge')
        corner = graph.add(32, (20, 8, 30, 18), 'A', 'corner')
        alien = graph.add(32, (-10, -10, 0, 0), 'B', 'alien corner')
        self.assertEqual(graph.owned.root(first), graph.owned.root(edge))
        self.assertNotEqual(graph.owned.root(first), graph.owned.root(corner))
        self.assertEqual(graph.all.root(first), graph.all.root(alien))
        self.assertEqual(1, sum(graph.isolated_tangent.values()))

    def test_via_landing_requires_positive_area(self):
        graph = Graph()
        graph.add(32, (0, 0, 10, 10), 'A', 'bottom')
        cut = graph.add(33, (0, 0, 5, 5), 'A', 'cut')
        graph.add(34, (5, 0, 10, 5), 'A', 'tangent top')
        self.assertEqual({32}, graph.via_sides[cut])
        top = graph.add(34, (4, 0, 12, 6), 'A', 'landing top')
        self.assertEqual({32, 34}, graph.via_sides[cut])
        self.assertEqual(graph.owned.root(cut), graph.owned.root(top))

    def test_anti_diagonal_and_main_diagonal_orientations(self):
        fe = placement(16_000, 36_000, (0, 0), 'FE')
        fw = placement(16_000, 36_000, (0, 0), 'FW')
        self.assertEqual((0, -1, -1, 0, 36_000, 16_000), fe)
        self.assertEqual((0, 1, 1, 0, 0, 0), fw)
        self.assertNotEqual(transform(fe, (500, 700, 800, 1000)),
                            transform(fw, (500, 700, 800, 1000)))

    def test_empty_core_stops(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(gds=root/'empty.gds', cell_gds=root/'cells.gds',
                                   cell_lef=root/'cells.lef', route_def=root/'empty.def')
            write(args.gds, [cell('top', [])])
            write(args.cell_gds, [cell('toy', [])])
            args.cell_lef.write_text('MACRO toy\n  SIZE 1 BY 1 ;\nEND toy\n')
            args.route_def.write_text('DESIGN top ;\nUNITS DISTANCE MICRONS 1000 ;\n'
                                      'COMPONENTS 0 ;\nEND COMPONENTS\n'
                                      'PINS 0 ;\nEND PINS\nNETS 0 ;\nEND NETS\n')
            with self.assertRaisesRegex(ValueError, 'multipin'):
                analyze(args, root/'report')


if __name__ == '__main__':
    unittest.main(verbosity=2)

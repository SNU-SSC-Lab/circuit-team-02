from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from route_quality import evaluate

class RouteQuality(unittest.TestCase):
    def test_saved_db_still_fails_if_evidence_reports_findings(self):
        with tempfile.TemporaryDirectory() as temp:
            work=Path(temp)
            for name in ('route.odb','route.def','route.v'): (work/name).write_bytes(b'fixture')
            (work/'stage_done.txt').write_text('route\n')
            (work/'logs').mkdir()
            (work/'logs/detail.stdout.txt').write_text('Number of violations = 0.\n')
            (work/'router_internal_violations.rpt').write_text('')
            (work/'db_inventory.rpt').write_text('UNPLACED 0\nMULTIPIN_NET_WITHOUT_DBWIRE 0\nUNCONNECTED_PG 0\nWRONG_PG_NET 0\nPG_ITERM_COUNT 8\n')
            (work/'reopen_checks.rpt').write_text('PLACEMENT PASS\nVDD PASS\nVSS PASS\n')
            self.assertEqual(evaluate(work,work)[1],0)
            (work/'router_internal_violations.rpt').write_text('violation type: Short\n')
            self.assertEqual(evaluate(work,work)[1],1)
            (work/'router_internal_violations.rpt').write_text('')
            (work/'reopen_checks.rpt').write_text('PLACEMENT FAIL\nVDD PASS\nVSS PASS\n')
            self.assertEqual(evaluate(work,work)[1],1)
            (work/'reopen_checks.rpt').write_text('PLACEMENT PASS\nVDD PASS\n')
            with self.assertRaises(ValueError):
                evaluate(work,work)

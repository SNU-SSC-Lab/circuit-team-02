"""Regressions for full probe coverage and independent observed connectivity."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from chip_geometry_evidence import checked_file, reconcile
from geometry_contract import components, declare_witnesses


def source_map():
    data=[]
    for idx in range(1,29):
        if idx<=13:
            master = 'PIC' if idx<=7 else 'POB4'
            signal = f'fixture_{idx}'
        elif idx<=17:
            signal = 'VDD' if idx%2 else 'VSS'
            master = 'P'+signal
        else:
            master,signal='IOFILLER','NC_GROUNDED'
        data.append(dict(provisional_sop_pin=str(idx),gpio_master=master,logical_function=signal))
    return data


def graph_fixture():
    source={}
    rows=[]
    for i,(key,args) in enumerate(sorted(declare_witnesses(source_map()).items())):
        net,group,layer=args
        entry=dict(net=net,group=group,layer=layer,xy=[i,i+1])
        source[key]=entry
        rows.append(dict(entry,endpoint=key))
    owners={net:i for i,net in enumerate(sorted({r['net'] for r in rows}))}
    return source,{'probes':[dict(row,components=[owners[row['net']]]) for row in rows]}


class GeometryEvidence(unittest.TestCase):
    def test_complete_coverage(self):
        witness,graph=graph_fixture()
        findings=set()
        reconcile(graph,witness,'package',findings)
        self.assertEqual(130,len(witness))
        self.assertEqual(set(),findings)

    def test_discarding_all_but_core_signals_fails(self):
        witness,graph=graph_fixture()
        graph['probes']=[r for r in graph['probes'] if r['group']=='core_signal']
        self.assertEqual(13,len(graph['probes']))
        with self.assertRaisesRegex(ValueError,'identity'):
            reconcile(graph,witness,'assembled',set())

    def test_reported_pin_movement_fails(self):
        witness,graph=graph_fixture()
        graph=deepcopy(graph)
        graph['probes'][0]['xy'][0]+=1
        with self.assertRaisesRegex(ValueError,'descriptor'):
            reconcile(graph,witness,'assembled',set())

    def test_open_without_reported_finding(self):
        witness,graph=graph_fixture()
        next(r for r in graph['probes'] if r['group']=='rail')['components']=[2000]
        findings=set()
        reconcile(graph,witness,'package',findings)
        self.assertEqual({'package.witnessed_open'},findings)

    def test_short_without_reported_finding(self):
        witness,graph=graph_fixture()
        row=next(r for r in graph['probes'] if r['group']=='bond')
        other=next(r for r in graph['probes'] if r['net']!=row['net'])
        row['components']=other['components']
        findings=set()
        reconcile(graph,witness,'assembled',findings)
        self.assertIn('assembled.witnessed_short',findings)

    def test_missing_physical_control_does_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'Missing'):
                checked_file(Path(tmp),'absent.gds')

    def test_relative_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'basename'):
                checked_file(Path(tmp),'../control.gds')

    def test_duplicate_def_placement_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.def'
            path.write_text('COMPONENTS 2 ;\n- repeated gate + FIXED ;\n- repeated gate + FIXED ;\nEND COMPONENTS\n')
            with self.assertRaisesRegex(ValueError,'inventory'):
                components(path)

    def test_missing_provisional_pad(self):
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            declare_witnesses(source_map()[:-1])


if __name__=='__main__':
    unittest.main()

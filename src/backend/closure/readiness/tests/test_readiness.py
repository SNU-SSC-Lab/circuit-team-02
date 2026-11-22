from __future__ import annotations
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chip_report_gate import assess, SIGNALS
from common import load_json, real_path, write_new
from source_preflight import check
from gds_port_inventory import inspect

H = 'a'*64

def fixture():
    probes = [dict(endpoint='core_'+x, net=x, group='core_signal', components=[i]) for i,x in enumerate(sorted(SIGNALS))]
    graph = dict(metal_components={'32':1,'34':1,'36':1}, opens={}, shorts=[], unhit_or_ambiguous=[], via_center_without_exactly_one_landing={}, probes=probes)
    cut = dict(raw={'31':2,'33':2,'35':2}, unique={'31':1,'33':1,'35':1}, pairs={'33-31':{'pairs':0,'overlap':0}, '35-33':{'pairs':0,'overlap':0}})
    r = dict(chip_sha256=H, single_top='v_match4_top', dbu_um=0.001,chip_bounds=[0,0,1900000,1900000],bond_centres_verified=28,
             registration=dict(original_outline_xor_area=0, all_28_original_pad_openings_xor_area=0,package_owner_bond_map_ratified=False),
             source_geometry_xor_area_by_layer={'device':{}},package_graph=graph,assembled_graph=copy.deepcopy(graph),
             grid={'points':3,'offgrid_total':0,'breakdown':{}},cut_checks={'fabric':cut,'chip':copy.deepcopy(cut)},
             controls={'removed_segment':{'detected':True,'file_sha256':'b'*64,'outcome':{'opens':{'CLK':[1,2]}}},
                       'added_short':{'detected':True,'file_sha256':'c'*64,'outcome':{'shorts':[['CLK','OUT[0]']]}}})
    i = dict(chip_sha256=H,added_rectangles=236,unhit_original_probes=[],unexpected_direct_new_to_original_owner=[],
             proximity_to_other_original_islands=[],spacing_between_new_different_net_shapes=[],
             preexisting_source_overlaps_confirmed_by_net={s:1 for s in SIGNALS|{'VDD','VSS'}})
    return r,i

class GateTests(unittest.TestCase):
    def test_baseline_not_global_pass(self):
        r,i=fixture(); q=assess(r,i,gds_hash=H,expected_masters={'device'})
        self.assertEqual(q['status'],'REPORTED_GEOMETRY_CLEAR')
        self.assertFalse(q['package_owner_bond_map_ratified'])
    def test_changed_gds_rejected(self):
        r,i=fixture()
        with self.assertRaises(ValueError): assess(r,i,gds_hash='f'*64,expected_masters={'device'})
    def test_missing_master_rejected(self):
        r,i=fixture()
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device','gpio'})
    def test_missing_probe_rejected(self):
        r,i=fixture(); r['assembled_graph']['probes'].pop()
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_duplicate_probe_rejected(self):
        r,i=fixture(); r['assembled_graph']['probes'].append(r['assembled_graph']['probes'][0])
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_missing_assembly_rejected(self):
        r,i=fixture(); del r['assembled_graph']
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_no_alias_control(self):
        r,i=fixture(); r['controls']['added_short']['file_sha256']=H
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_zero_coverage_rejected(self):
        r,i=fixture(); r['grid']['points']=0
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_bool_count_rejected(self):
        r,i=fixture(); r['grid']['points']=True
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_interface_hash(self):
        r,i=fixture(); i['chip_sha256']='d'*64
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})
    def test_grid_count_mismatch(self):
        r,i=fixture(); r['grid']['offgrid_total']=1
        with self.assertRaises(ValueError): assess(r,i,gds_hash=H,expected_masters={'device'})

# Each distinct field contributes a separate visible test count.
def _gate_case(path, value):
    def run(self):
        r,i=fixture(); target=i if path[0]=='interface' else r
        for k in path[1:-1]: target=target[k]
        target[path[-1]]=value
        q=assess(r,i,gds_hash=H,expected_masters={'device'})
        self.assertTrue(q['findings'])
    return run
for graph in ('package_graph','assembled_graph'):
    for field, bad in [('opens',{'CLK':[1,2]}),('shorts',[['CLK','RST_N']]),('unhit_or_ambiguous',['miss']),('via_center_without_exactly_one_landing',{'33':[[1,2]]})]:
        setattr(GateTests,'test_'+graph+'_'+field,_gate_case(['report',graph,field],bad))
for level in ('fabric','chip'):
    for rule in ('33-31','35-33'):
        setattr(GateTests,'test_cut_'+level+'_'+rule.replace('-','_'),_gate_case(['report','cut_checks',level,'pairs',rule,'pairs'],1))
for key in ('unhit_original_probes','unexpected_direct_new_to_original_owner','proximity_to_other_original_islands','spacing_between_new_different_net_shapes'):
    setattr(GateTests,'test_interface_'+key,_gate_case(['interface',key],['bad']))
setattr(GateTests,'test_source_delta',_gate_case(['report','source_geometry_xor_area_by_layer','device'],{'32':1}))
setattr(GateTests,'test_control_not_detected',_gate_case(['report','controls','added_short','detected'],False))

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.contract={'schema':'t2-source-contract-1','top':'INV','ports':['A','Y','VDD','VSS'],'device_models':['pmos4','nmos4'],'physical_only_empty_cells':{}}
    def tearDown(self): self.tmp.cleanup()
    def run_source(self,text, files=None, contract=None):
        (self.root/'entry.cdl').write_text(text)
        for name,value in (files or {}).items(): (self.root/name).write_text(value)
        return check(self.root,'entry.cdl',contract or self.contract)
    def test_device_ok(self):
        r=self.run_source('.SUBCKT INV A Y VDD VSS\nM1 Y A VDD VDD pmos4 W=1u L=0.5u\nM2 Y A VSS VSS nmos4 W=1u L=0.5u\n.ENDS INV')
        self.assertEqual(r['primitive_definitions'],{'M':2})
    def test_hierarchy_ok(self):
        r=self.run_source('.include "lib.cdl"\n.subckt INV A Y VDD VSS\nX1 A Y VDD VSS leaf\n.ends INV',{'lib.cdl':'.subckt leaf A Y VP VN\nM1 Y A VP VP pmos4\n.ends leaf'})
        self.assertEqual(r['reachable_subcircuits'],['inv','leaf'])
    def test_case_insensitive(self):
        r=self.run_source('.subckt inv a y vdd vss\nM1 y a vdd vdd PMOS4\n.ends INV')
        self.assertEqual(r['defined_subcircuits'],1)
    def test_continuation(self):
        r=self.run_source('.subckt INV A Y VDD VSS\nM1 Y A VDD VDD pmos4\n+ W=2u L=0.5u\n.ends INV')
        self.assertEqual(r['primitive_definitions'],{'M':1})
    def test_explicit_empty_physical(self):
        c=copy.deepcopy(self.contract); c['physical_only_empty_cells']={'INV':'test fixture: physical-only, not a logic cell'}
        r=self.run_source('.subckt INV A Y VDD VSS\n.ends INV',contract=c)
        self.assertIn('inv',r['declared_empty_physical_cells'])
    def test_include_escape(self):
        with self.assertRaises(ValueError): self.run_source('.include ../other.cdl')
    def test_include_cycle(self):
        with self.assertRaises(ValueError): self.run_source('.include lib.cdl',{'lib.cdl':'.include entry.cdl'})
    def test_symlink_escape(self):
        (self.root/'evil.cdl').symlink_to('/etc/passwd')
        with self.assertRaises(ValueError): self.run_source('.include evil.cdl')
    def test_no_verilog_model(self):
        with self.assertRaises(ValueError): self.run_source('module INV(input A); endmodule')
    def test_wrong_order(self):
        with self.assertRaises(ValueError): self.run_source('.subckt INV Y A VDD VSS\nM1 Y A VDD VDD pmos4\n.ends INV')

_source_bads={
 'unresolved_cell':'.subckt INV A Y VDD VSS\nX1 A Y VDD VSS PIC\n.ends INV',
 'unresolved_model':'.subckt INV A Y VDD VSS\nM1 Y A VDD VDD unknown\n.ends INV',
 'duplicate_instance':'.subckt INV A Y VDD VSS\nM1 Y A VDD VDD pmos4\nm1 Y A VSS VSS nmos4\n.ends INV',
 'wrong_arity':'.subckt leaf A Y\nR1 A Y 1k\n.ends leaf\n.subckt INV A Y VDD VSS\nX1 A Y VDD leaf\n.ends INV',
 'recursive':'.subckt INV A Y VDD VSS\nX1 A Y VDD VSS INV\n.ends INV',
 'empty_blackbox':'.subckt INV A Y VDD VSS\n.ends INV',
 'mismatched_end':'.subckt INV A Y VDD VSS\nM1 Y A VDD VDD pmos4\n.ends OTHER',
 'unclosed':'.subckt INV A Y VDD VSS\nM1 Y A VDD VDD pmos4',
 'orphan_cont':'+ nope',
 'unsupported_ideal_source':'.subckt INV A Y VDD VSS\nE1 Y VSS A VSS 1\n.ends INV',
 'unsupported_control':'.control\nrun\n.endc',
 'duplicate_cell':'.subckt INV A Y VDD VSS\nM1 Y A VDD VDD pmos4\n.ends\n.subckt inv A Y VDD VSS\nM2 Y A VSS VSS nmos4\n.ends',
 'duplicate_pin':'.subckt INV A A VDD VSS\nM1 Y A VDD VDD pmos4\n.ends',
 'bad_mos_signature':'.subckt INV A Y VDD VSS\nM1 Y A VDD W=1\n.ends',
}
def _source_case(text):
    def run(self):
        with self.assertRaises(ValueError): self.run_source(text)
    return run
for name,text in _source_bads.items(): setattr(SourceTests,'test_'+name,_source_case(text))

def rec(kind, dtype=0, payload=b''):
    payload += b'\x00'*(len(payload)%2)
    return struct.pack('>HBB',4+len(payload),kind,dtype)+payload

def gds(label=b'CLK',ref=None):
    b=rec(0x00,2,struct.pack('>h',600))+rec(0x01,2,b'\0'*24)+rec(0x02,6,b'L')
    b+=rec(0x05,2,b'\0'*24)+rec(0x06,6,b'TOP')
    if label is not None: b+=rec(0x0C)+rec(0x0D,2,struct.pack('>h',47))+rec(0x16,2,struct.pack('>h',0))+rec(0x10,3,struct.pack('>ii',0,0))+rec(0x19,6,label)+rec(0x11)
    if ref: b+=rec(0x0A)+rec(0x12,6,ref)+rec(0x10,3,struct.pack('>ii',0,0))+rec(0x11)
    return b+rec(0x07)+rec(0x04)

class GdsTests(unittest.TestCase):
    def run_gds(self, data, nets=None):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.gds';p.write_bytes(data)
            return inspect(p,'TOP',nets)
    def test_inventory(self): self.assertEqual(self.run_gds(gds())['top_direct_labels'][0]['string'],'CLK')
    def test_name_only_not_connectivity(self): self.assertEqual(self.run_gds(gds(),['CLK'])['status'],'LABEL_NAMES_PRESENT_ONLY')
    def test_missing_name(self): self.assertEqual(self.run_gds(gds(),['RST_N'])['status'],'MISSING_DIRECT_LABELS')
    def test_no_labels(self): self.assertEqual(self.run_gds(gds(None))['top_direct_labels'],[])
    def test_missing_reference(self):
        with self.assertRaises(ValueError): self.run_gds(gds(ref=b'NO_SUCH_CELL'))
    def test_truncation(self):
        with self.assertRaises(ValueError): self.run_gds(gds()[:-1])
    def test_trailing(self):
        with self.assertRaises(ValueError): self.run_gds(gds()+b'\0\0')
    def test_duplicate_expected(self):
        with self.assertRaises(ValueError): self.run_gds(gds(),['CLK','CLK'])

class CommonTests(unittest.TestCase):
    def test_duplicate_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_text('{"a":1,"a":2}')
            with self.assertRaises(ValueError): load_json(p)
    def test_nan_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_text('{"a":NaN}')
            with self.assertRaises(ValueError): load_json(p)
    def test_exclusive_output(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';write_new(p,{'a':1})
            with self.assertRaises(FileExistsError): write_new(p,{'a':2})
    def test_safe_relative(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): real_path(Path(d),'../other')

if __name__=='__main__': unittest.main()

from pathlib import Path
import copy
import json
import math
import random
import struct
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from io_utils import load_json, write_new, sha256
from triage import parse_markers, parse_components, summarize
from cutcheck import pair_distance, find_pairs, analyze
from gds_cuts import rectangle, ref_transform, combine, export, read_stream
from lef_overlay import conservative_overlay
from gate import evaluate, snapshot, DESIGN, CHECKS, CHIP_CHECKS, EXCLUDED

MARKER = 'violation type: Short\n srcs: net:a net:b\n bbox = (0.0, 1.0) - (2.0, 3.0) on Layer MET1\n'
TECH = 'VERSION 5.7 ;\nLAYER CONT\n TYPE CUT ;\n SPACING 0.8 ;\nEND CONT\nLAYER VIA1\n TYPE CUT ;\n SPACING 0.8 ;\nEND VIA1\nLAYER VIA2\n TYPE CUT ;\n SPACING 0.8 ;\nEND VIA2\nEND LIBRARY\n'


def cut_data():
    return {'schema': 't2-cut-rectangles-1', 'units': 'nm', 'gds_sha256': '0'*64,
            'top': 'T', 'coverage': 'ALL_HIERARCHY_ALL_CUTS', 'unsupported_shapes': 0,
            'rectangles': [{'id': 'c', 'layer': 'CONT', 'bbox_nm': [0,0,600,600]},
                           {'id': 'v1', 'layer': 'VIA1', 'bbox_nm': [1200,0,2000,800]},
                           {'id': 'v2', 'layer': 'VIA2', 'bbox_nm': [2600,0,3400,800]}]}


def rec(tag, dtype, body=b''):
    if len(body) % 2: body += b'\0'
    return struct.pack('>HBB',len(body)+4,tag,dtype)+body


def real(x):
    if x == 0:return bytes(8)
    exponent=64
    while x < 1/16: x*=16; exponent-=1
    while x >= 1: x/=16; exponent+=1
    return bytes([exponent])+int(round(x*(1<<56))).to_bytes(7,'big')


def synthetic_gds():
    out=rec(0,2,struct.pack('>h',600))+rec(1,2,bytes(24))+rec(2,6,b'test')
    out+=rec(3,5,real(.001)+real(1e-9))
    out+=rec(5,2,bytes(24))+rec(6,6,b'T')
    for layer,x in ((31,0),(33,1200),(35,2600)):
        pts=[(x,0),(x+600,0),(x+600,600),(x,600),(x,0)]
        out+=rec(8,0)+rec(13,2,struct.pack('>h',layer))+rec(14,2,struct.pack('>h',0))
        out+=rec(16,3,struct.pack('>10i',*[n for p in pts for n in p]))+rec(17,0)
    return out+rec(7,0)+rec(4,0)


class IOTests(unittest.TestCase):
    def test_duplicate_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_text('{"x":1,"x":2}')
            with self.assertRaises(ValueError):load_json(p)
    def test_nonfinite_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_text('{"x":NaN}')
            with self.assertRaises(ValueError):load_json(p)
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';write_new(p,{'x':1})
            with self.assertRaises(FileExistsError):write_new(p,{'x':2})


class TriageTests(unittest.TestCase):
    def test_marker(self):self.assertEqual(parse_markers(MARKER,1)[0]['layer'],'MET1')
    def test_no_silent_dedup(self):self.assertEqual(len(parse_markers(MARKER*2,2)),2)
    def test_count(self):
        with self.assertRaises(ValueError):parse_markers(MARKER,0)
    def test_truncation(self):
        with self.assertRaises(ValueError):parse_markers('violation type: Short',1)
    def test_unknown_source(self):
        with self.assertRaises(ValueError):parse_markers(MARKER.replace('net:a','other:a'),1)
    def test_nan(self):
        with self.assertRaises(ValueError):parse_markers(MARKER.replace('0.0','NaN'),1)
    def test_empty_with_zero(self):self.assertEqual(parse_markers('',0),[])
    def test_empty_with_one(self):
        with self.assertRaises(ValueError):parse_markers('',1)
    def test_components(self):
        self.assertEqual(parse_components('COMPONENTS 1 ;\n- c M + PLACED ( 0 0 ) N ;\nEND COMPONENTS\n'),{'c':'M'})
    def test_component_count(self):
        with self.assertRaises(ValueError):parse_components('COMPONENTS 2 ;\n- c M + PLACED ( 0 0 ) N ;\nEND COMPONENTS\n')
    def test_master_occurrences(self):
        r=parse_markers(MARKER.replace('net:b','inst:c')*2,2)
        self.assertEqual(summarize(r,{'c':'MUX'})['instance_reference_occurrences_by_master'],{'MUX':2})


class CutTests(unittest.TestCase):
    def test_equal_gap_legal(self):self.assertEqual(analyze(cut_data())['status'],'LIMITED_PRECHECK_CLEAR')
    def test_599_illegal(self):
        d=cut_data();d['rectangles'][1]['bbox_nm'][0]=1199
        self.assertEqual(analyze(d)['rules'][0]['pair_count'],1)
    def test_overlap(self):
        d=cut_data();d['rectangles'][2]['bbox_nm']=[1200,0,2000,800]
        self.assertEqual(analyze(d)['rules'][1]['direct_overlap_pairs'],1)
    def test_touch_not_positive_overlap(self):
        self.assertEqual(pair_distance([0,0,10,10],[10,0,20,10]),(0,0))
    def test_diagonal_distance(self):self.assertEqual(pair_distance([0,0,10,10],[13,14,20,20])[0],25)
    def test_unknown_layer(self):
        d=cut_data();d['rectangles'][0]['layer']='VIA0'
        with self.assertRaises(ValueError):analyze(d)
    def test_empty_layer(self):
        d=cut_data();d['rectangles'].pop()
        with self.assertRaises(ValueError):analyze(d)
    def test_no_identity(self):
        d=cut_data();d['gds_sha256']=''
        with self.assertRaises(ValueError):analyze(d)
    def test_noninteger(self):
        d=cut_data();d['rectangles'][0]['bbox_nm'][0]=0.5
        with self.assertRaises(ValueError):analyze(d)
    def test_duplicate_ids(self):
        d=cut_data();d['rectangles'][1]['id']='c'
        with self.assertRaises(ValueError):analyze(d)
    def test_incomplete(self):
        d=cut_data();d['unsupported_shapes']=1
        with self.assertRaises(ValueError):analyze(d)
    def test_bucket_matches_bruteforce(self):
        rng=random.Random(12026)
        def rows(n):
            result=[]
            for i in range(n):
                x,y=rng.randrange(-8000,8000),rng.randrange(-8000,8000)
                result.append({'id':str(i),'bbox_nm':[x,y,x+800,y+800]})
            return result
        a,b=rows(200),rows(300)
        actual={(r['a_id'],r['b_id']) for r in find_pairs(a,b)}
        expected={(x['id'],y['id']) for x in a for y in b if pair_distance(x['bbox_nm'],y['bbox_nm'])[0]<600**2}
        self.assertEqual(actual,expected)


class GdsTests(unittest.TestCase):
    def test_rect(self):self.assertEqual(rectangle([(0,0),(5,0),(5,7),(0,7),(0,0)]),[0,0,5,7])
    def test_triangle_rejected(self):
        with self.assertRaises(ValueError):rectangle([(0,0),(5,0),(5,7),(0,0)])
    def test_l_shape_rejected(self):
        with self.assertRaises(ValueError):rectangle([(0,0),(5,0),(5,3),(3,3),(3,7),(0,7),(0,0)])
    def test_reflection(self):
        self.assertEqual(ref_transform({'kind':10,'xy':[(10,20)],'strans':32768},1),(1,0,0,-1,10,20))
    def test_rotation(self):
        self.assertEqual(ref_transform({'kind':10,'xy':[(10,20)],'angle':90},1),(0,-1,1,0,10,20))
    def test_arbitrary_angle_rejected(self):
        with self.assertRaises(ValueError):ref_transform({'kind':10,'xy':[(0,0)],'angle':45},1)
    def test_array_rejected(self):
        with self.assertRaises(ValueError):ref_transform({'kind':11,'xy':[(0,0)]},1)
    def test_absolute_transform_rejected(self):
        with self.assertRaises(ValueError):ref_transform({'kind':10,'xy':[(0,0)],'strans':2},1)
    def test_magnification_rejected(self):
        with self.assertRaises(ValueError):ref_transform({'kind':10,'xy':[(0,0)],'mag':2},1)
    def test_compose(self):self.assertEqual(combine((0,-1,1,0,10,20),(1,0,0,1,3,4)),(0,-1,1,0,6,23))
    def test_synthetic_stream(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.gds';p.write_bytes(synthetic_gds())
            data=export(p,'T');self.assertEqual(len(data['rectangles']),3)
            self.assertEqual(analyze(data)['status'],'LIMITED_PRECHECK_CLEAR')
    def test_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.gds';p.write_bytes(synthetic_gds()[:-4])
            with self.assertRaises(ValueError):read_stream(p)
    def test_bad_top(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.gds';p.write_bytes(synthetic_gds())
            with self.assertRaises(ValueError):export(p,'MISSING')


class OverlayTests(unittest.TestCase):
    def test_conservative(self):
        out,edits=conservative_overlay(TECH)
        self.assertIn('SPACING 0.6 LAYER CONT ;',out)
        self.assertIn('SPACING 0.6 LAYER VIA1 ;',out)
        self.assertNotIn('STACK',out)
        for e in edits:out=out.replace(e['inserted_text'],'',1)
        self.assertEqual(out,TECH)
    def test_missing_layer(self):
        with self.assertRaises(ValueError):conservative_overlay(TECH.replace('LAYER VIA2','LAYER X'))
    def test_existing_rule(self):
        with self.assertRaises(ValueError):conservative_overlay(TECH.replace('END VIA1','SPACING 0.6 LAYER CONT STACK ;\nEND VIA1'))
    def test_wrong_type(self):
        with self.assertRaises(ValueError):conservative_overlay(TECH.replace('TYPE CUT','TYPE ROUTING'))
    def test_cell_file_rejected(self):
        with self.assertRaises(ValueError):conservative_overlay(TECH+'\nMACRO A\nEND A\n')


def gate_fixture(root):
    art={}
    def add(key,text):
        p=root/key;p.write_text(text,encoding='utf-8');art[key]={'path':key,'sha256':sha256(p)}
    for key in DESIGN:add(key,'synthetic '+key)
    add('router_report','');add('router_log','Number of violations = 0\n')
    cut=analyze(cut_data());cut['gds_sha256']=art['gds']['sha256']
    add('cuts_report',json.dumps(cut));add('proof','synthetic fixture only')
    bind=snapshot(art)
    checks={k:{'status':'PASS','snapshot_id':bind,'evidence_artifacts':['proof']} for k in CHECKS+CHIP_CHECKS}
    checks['signal_continuity'].update(method='GEOMETRIC_ROUTED_GRAPH',negative_control_detected=True)
    return {'schema':'t2-pre-signoff-closure-1','level':'CORE','artifacts':art,'snapshot_id':bind,
            'executed_excluded_stages':{x:False for x in EXCLUDED},'raw_cells_preserved':True,
            'raw_gds_cells_preserved':True,'obstruction_reclassification':False,'checks':checks,
            'cell_model_resolution':{'status':'QUALIFIED_FOR_IMPLEMENTATION','evidence_artifacts':['proof']}}


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=gate_fixture(self.root)
    def tearDown(self):self.tmp.cleanup()
    def test_synthetic_positive(self):self.assertEqual(evaluate(self.root,self.data)[1],0)
    def test_missing_check(self):
        del self.data['checks']['placement']
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_failed_check(self):
        self.data['checks']['placement']['status']='FAIL';self.assertEqual(evaluate(self.root,self.data)[1],1)
    def test_stale_snapshot(self):
        self.data['checks']['placement']['snapshot_id']='x'
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_modified_file(self):
        (self.root/'gds').write_text('changed')
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_wire_presence_not_enough(self):
        self.data['checks']['signal_continuity']['method']='DBWIRE_EXISTS';self.assertEqual(evaluate(self.root,self.data)[1],1)
    def test_pending_model(self):
        self.data['cell_model_resolution']['status']='UNRESOLVED';self.assertEqual(evaluate(self.root,self.data)[1],1)
    def test_chip_pinmap(self):
        self.data['level']='CHIP_TOP';self.assertEqual(evaluate(self.root,self.data)[1],1)
        self.data['pinmap_status']='TEAM_RATIFIED';self.assertEqual(evaluate(self.root,self.data)[1],0)
    def test_obstacle_removed(self):
        self.data['obstruction_reclassification']=True
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_no_scope_silence(self):
        del self.data['executed_excluded_stages']['lvs']
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_scope_violation(self):
        self.data['executed_excluded_stages']['pex']=True
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_cut_wrong_gds(self):
        p=self.root/'cuts_report';v=json.loads(p.read_text());v['gds_sha256']='1'*64;p.write_text(json.dumps(v))
        self.data['artifacts']['cuts_report']['sha256']=sha256(p)
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_empty_cut_counts(self):
        p=self.root/'cuts_report';v=json.loads(p.read_text());v['counts']['VIA1']=0;p.write_text(json.dumps(v))
        self.data['artifacts']['cuts_report']['sha256']=sha256(p)
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_missing_cut_counts(self):
        p=self.root/'cuts_report';v=json.loads(p.read_text());del v['counts'];p.write_text(json.dumps(v))
        self.data['artifacts']['cuts_report']['sha256']=sha256(p)
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_path_escape(self):
        self.data['artifacts']['proof']['path']='../outside'
        with self.assertRaises(ValueError):evaluate(self.root,self.data)
    def test_router_marker(self):
        (self.root/'router_report').write_text(MARKER);(self.root/'router_log').write_text('Number of violations = 1\n')
        for k in ('router_report','router_log'):self.data['artifacts'][k]['sha256']=sha256(self.root/k)
        self.assertEqual(evaluate(self.root,self.data)[1],1)

if __name__=='__main__':unittest.main()

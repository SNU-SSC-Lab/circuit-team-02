from __future__ import annotations
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS=Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
from common import GateError, run_command, completed, sha256, write_json, verify_hashes
from backend import marker_check, validate_profile, mapped_check, yosys_quote
from git_guard import allowed
from pdk_audit import balanced, liberty_cells

class HelperTests(unittest.TestCase):
    def test_good_marker(self):marker_check('PASS : 16631 results checked\n','',16631)
    def test_wrong_count(self):
        with self.assertRaises(GateError):marker_check('PASS : 2 results checked\n','',3)
    def test_duplicate_marker(self):
        with self.assertRaises(GateError):marker_check('PASS : 2 results checked\n'*2,'',2)
    def test_missing_marker(self):
        with self.assertRaises(GateError):marker_check('','',2)
    def test_error_even_with_pass(self):
        with self.assertRaises(GateError):marker_check('PASS : 2 results checked\n','FATAL: failed',2)
    def test_exit_zero_captured_not_product_pass(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);r=run_command([sys.executable,'-c','print("hello")'],p,p/'logs','test',10)
            completed(r);self.assertEqual(r['status'],'TOOL_EXIT_0_PENDING_REVIEW')
    def test_nonzero_captured(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);r=run_command([sys.executable,'-c','import sys;sys.exit(7)'],p,p/'logs','test',10)
            self.assertEqual(r['returncode'],7)
            with self.assertRaises(GateError):completed(r)
    def test_timeout(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);r=run_command([sys.executable,'-c','import time;time.sleep(5)'],p,p/'logs','test',1)
            self.assertEqual(r['status'],'TIMEOUT')
    def test_unavailable(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);r=run_command(['/nonexistent/t2tool'],p,p/'logs','test',1)
            self.assertEqual(r['status'],'TOOL_UNAVAILABLE')
    def test_evidence_no_overwrite(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);write_json(p/'r.json',{'a':1})
            with self.assertRaises(FileExistsError):write_json(p/'r.json',{})
    def test_hash_change(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);(p/'a').write_text('a');h=sha256(p/'a');(p/'a').write_text('b')
            with self.assertRaises(GateError):verify_hashes(p,{'a':h})
    def test_hash_traversal(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(GateError):verify_hashes(Path(t),{'../escape':'0'*64})
    def test_no_root_add(self):self.assertFalse(allowed('backend/new.py'))
    def test_no_source_edit(self):self.assertFalse(allowed('src/rtl/t2_top.v'))
    def test_no_workflow_edit(self):self.assertFalse(allowed('.github/workflows/pdk.yml'))
    def test_allowed_new_code(self):self.assertTrue(allowed('src/backend/tools/new.py'))
    def test_keep_synth_private(self):self.assertFalse(allowed('mychip/1-synth/t2_top.v'))
    def test_no_spef(self):self.assertFalse(allowed('mychip/2-pnr/t2_top.spef'))
    def test_no_gds(self):self.assertFalse(allowed('mychip/2-pnr/t2_top.gds'))
    def test_no_signoff(self):self.assertFalse(allowed('mychip/3-signoff/drc.rpt'))
    def test_no_traversal(self):self.assertFalse(allowed('src/backend/../../hack.py'))
    def test_balanced_quotes(self):self.assertEqual(balanced('cell(X) { f:"}"; /* } */ a:{b:1;} }',0),' { f:"}"; /* } */ a:{b:1;} }'.lstrip())
    def test_liberty_parser(self):
        c=liberty_cells('cell(X) { area: 3.2; pin(A) {direction: input;} pin(Y){function:"A";} }')
        self.assertEqual(c['X']['pins'],['A','Y'])
    def synthetic_profile(self):
        # Geometry/RC here are only unit-test fixtures, NEVER design defaults.
        p=json.loads((TOOLS.parent/'config/profile.example.json').read_text())
        p['review']={k:('UNIT_TEST_ONLY' if k!='platform_import_reviewed' else True) for k in p['review']}
        p['geometry']['die_um']=[0,0,128,144]
        p['geometry']['core_um']=[0,0,128,144]
        p['timing']['input_transition_ns']=1.0
        p['timing']['output_load_pf']=1.0
        p['timing']['assumption_note']='UNIT_TEST_ONLY_NOT_PDK_DATA'
        p['pdn']={k:1.0 for k in p['pdn']}
        p['wire_rc']={k:(True if k=='units_verified' else 'UNIT_TEST_ONLY' if k=='source_note' else 1.0) for k in p['wire_rc']}
        p['routing_layer_rc']={m:{'res_ohm_per_um':1.0,'cap_pf_per_um':1.0,'source_note':'UNIT_TEST_ONLY'} for m in ('MET1','MET2','MET3')}
        p['via_rc_note']='UNIT_TEST_ONLY_NO_PHYSICAL_VALIDITY'
        return p
    def test_route_requires_layer_rc(self):
        p=self.synthetic_profile();p['routing_layer_rc']['MET2']['cap_pf_per_um']=None
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_route_requires_via_scope_note(self):
        p=self.synthetic_profile();p['via_rc_note']=''
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_profile_floorplan_structure(self):validate_profile(self.synthetic_profile(),'floorplan')
    def test_profile_route_structure(self):validate_profile(self.synthetic_profile(),'route')
    def test_route_requires_rc(self):
        p=self.synthetic_profile();p['wire_rc']['signal_cap_pf_per_um']=None
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_route_rejects_zero_rc(self):
        p=self.synthetic_profile();p['wire_rc']['signal_res_ohm_per_um']=0
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_clock_not_relaxed(self):
        p=self.synthetic_profile();p['timing']['clock_period_ns']=200
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_no_nonfinite_profile(self):
        p=self.synthetic_profile();p['timing']['output_load_pf']=float('nan')
        with self.assertRaises(GateError):validate_profile(p,'route')
    def test_site_alignment(self):
        p=self.synthetic_profile();p['geometry']['core_um'][2]=127.99
        with self.assertRaises(GateError):validate_profile(p,'floorplan')
    def test_tcl_changes_units_before_constraints(self):
        s=(TOOLS.parent/'tcl/flow.tcl').read_text()
        self.assertIn('set_cmd_units -time ns -resistance ohm -capacitance pF',s)
        self.assertLess(s.index('set_cmd_units -time'),s.index('source constraints.tcl'))
        self.assertNotIn('\nset_units ',s)
    def test_no_official_signoff_command(self):
        s=(TOOLS.parent/'tcl/flow.tcl').read_text()
        forbidden={'extract_parasitics','write_spef','read_spef','write_sdf','check_lvs','rcOut'}
        for line in s.splitlines():
            line=line.strip()
            if line and not line.startswith('#'):self.assertNotIn(line.split()[0],forbidden)
    def test_missing_profile_rejected(self):
        profile=json.loads((TOOLS.parent/'config/profile.example.json').read_text())
        with self.assertRaises(GateError):validate_profile(profile,'route')
    def test_quote_spaces(self):self.assertEqual(yosys_quote('a b'), '"a b"')
    def test_optimization_rejected(self):
        r=subprocess.run([sys.executable,'-O',str(TOOLS/'backend.py'),'--help'],capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0);self.assertIn('Optimized Python',r.stderr)
    def test_mapped_unknown_cell_rejected(self):
        ports={'CLK':('input',1),'RST_N':('input',1),'IN':('input',4),'IN_VALID':('input',1),'IN_READY':('output',1),'OUT':('output',4),'OUT_VALID':('output',1)}
        d={'modules':{'t2_top':{'ports':{k:{'direction':v[0],'bits':list(range(v[1]))} for k,v in ports.items()},'cells':{'bad':{'type':'$_DFF_P_','connections':{}}}}}}
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'net.json';write_json(p,d)
            with self.assertRaises(GateError):mapped_check(p,{'liberty_cells':{}})

if __name__=='__main__':unittest.main(verbosity=2)

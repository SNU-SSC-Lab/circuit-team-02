import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from role_checks import selected_instances, verify_roles


class RoleChecks(unittest.TestCase):
    def check(self, mapping, evidence=None, roles=('PAD', 'VDD', 'VSS'), check_file=None):
        verify_roles('io', list(mapping), mapping, dict.fromkeys(roles), {'logical_formals': list(roles)},
                     evidence or {}, check_file or self.fail)

    def test_one_to_one(self):
        self.check({'PAD':'PAD','vdd':'VDD','GND':'VSS'})

    def test_supply_swap(self):
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.check({'PAD':'PAD','VSS':'VDD','VDD':'VSS'})

    def test_extra_pin_without_counterpart(self):
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.check({'PAD':'PAD','VDD':'VDD','VSS':'VSS','OE':'VDD'})

    def test_supported_alias_checks_both_evidence_records(self):
        seen=[]
        alias={'OE':dict(role='VDD', physical_counterpart='reviewed same rail',
                         circuit_evidence='circuit record',layout_evidence='physical record')}
        self.check({'PAD':'PAD','VDD':'VDD','VSS':'VSS','OE':'VDD'},alias,check_file=seen.append)
        self.assertEqual(seen,['circuit record','physical record'])

    def test_wrong_alias_target(self):
        alias={'OE':dict(role='VSS',physical_counterpart='reviewed')}
        with self.assertRaisesRegex(ValueError,'counterpart'):
            self.check({'PAD':'PAD','VDD':'VDD','VSS':'VSS','OE':'VDD'},alias)

    def test_instance_loss(self):
        with self.assertRaisesRegex(ValueError,'identities'):
            selected_instances('io',{'i1':{'cell':'io'}},{'instances':['i1','i2']})

    def test_intent_role_loss(self):
        with self.assertRaisesRegex(ValueError,'roles'):
            verify_roles('io',['A'],{'A':'A'},{'A':1},{'logical_formals':['A','Y']},{},self.fail)

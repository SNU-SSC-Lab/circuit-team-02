"""The pre-layout integration branch and the older DUT branch must both bind to Git."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from common import GateError
from intake import SOURCES, inspect

class SourceBinding(unittest.TestCase):
    def test_dual_layout_and_dirty_input(self):
        for prefix in ('src/',''):
            with self.subTest(prefix=prefix), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp).resolve()
                def git(*args):
                    return subprocess.check_output(['git','-C',str(root),*args]).decode().strip()
                git('init','-q')
                for rel in SOURCES:
                    dst=root/(prefix+rel.removeprefix('src/'))
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    dst.write_bytes(rel.encode())
                    git('add','--',dst.relative_to(root).as_posix())
                git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
                head=git('rev-parse','HEAD')
                record=inspect(root,head)
                for rel in SOURCES:
                    self.assertEqual(record['source_sha256'][rel],hashlib.sha256(rel.encode()).hexdigest())
                with self.assertRaises(GateError):
                    inspect(root,'0'*40)
                (root/record['git_source_paths'][SOURCES[0]]).write_bytes(b'different')
                with self.assertRaises(GateError):
                    inspect(root,head)

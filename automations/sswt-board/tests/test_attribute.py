"""Attribution never treats a root checkout on main as a work item."""
import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
spec = importlib.util.spec_from_file_location("attribute", HERE.parent / "attribute.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

class Attribute(unittest.TestCase):
    def test_workspace_first_and_root_never_falls_back_to_main(self):
        target = {"id": "wt", "workspace_id": "wt", "kind": "sswt", "branch": "feature"}
        targets, link = A.resolve({"workspace_id": "wt"}, [target])
        self.assertEqual(targets, [target])
        self.assertEqual(link["confidence"], "certain")
        self.assertEqual(A.resolve({"workspace_id": "root", "branch": "main"}, [target])[0], [])

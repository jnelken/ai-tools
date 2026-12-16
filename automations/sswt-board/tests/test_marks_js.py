"""static/marks.js: the Priority controls one-click rule, run in plain node."""
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "marks_logic.cjs"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class MarksJs(unittest.TestCase):
    def test_marks_logic(self):
        done = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()

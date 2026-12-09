"""static/sections.js: the pane's reply sections and their fold state, run in plain node."""
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "sections_logic.cjs"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SectionsJs(unittest.TestCase):
    def test_sections_logic(self):
        done = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()

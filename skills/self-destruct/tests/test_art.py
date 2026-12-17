"""Check the sign-off artwork's footprint and installed selector."""

import ast
import importlib.util
import io
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "assets" / "art"
SPEC = importlib.util.spec_from_file_location("random_art", ROOT / "scripts" / "random-art.py")
random_art = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(random_art)


class ArtTest(unittest.TestCase):
    def test_all_art_fits_the_original_bomb_canvas(self):
        files = sorted(ART.glob("*.txt"))
        self.assertGreaterEqual(len(files), 64)
        self.assertEqual(len({path.read_text() for path in files}), len(files))
        for path in files:
            with self.subTest(path=path.name):
                lines = path.read_text().splitlines()
                self.assertEqual(len(lines), 21)
                self.assertLessEqual(max(map(len, lines)), 41)
                self.assertTrue(all(not line.strip() or len(line) - len(line.lstrip()) >= 10 for line in lines))
                self.assertTrue(all(line.isascii() for line in lines))

    def test_selector_prints_the_randomly_selected_art(self):
        files = sorted(ART.glob("*.txt"))
        for selected in files:
            with self.subTest(path=selected.name), patch.object(random_art, "choice", return_value=selected) as choose:
                output = io.StringIO()
                with redirect_stdout(output):
                    random_art.main()
                choose.assert_called_once_with(files)
                self.assertEqual(output.getvalue(), selected.read_text())

    def test_gallery_includes_every_named_artwork(self):
        gallery = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts" / "art-gallery.py")], text=True
        )
        for path in sorted(ART.glob("*.txt")):
            with self.subTest(path=path.name):
                self.assertIn(f"## {path.stem}\n\n```text\n{path.read_text()}```", gallery)

    def test_handoff_marker_matches_the_reaper_contract(self):
        repo = ROOT.parents[1]
        tree = ast.parse((repo / "automations/reap-sswts/reap.py").read_text())
        values = [node.value.value for node in tree.body
                  if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "HANDOFF_SIGNOFF"
                          for target in node.targets)
                  and isinstance(node.value, ast.Constant)]
        self.assertEqual(len(values), 1)
        self.assertIn(f"`{values[0]}`", (ROOT / "SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main()

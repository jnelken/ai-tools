"""Verify contact sheets preserve the source text for visual review."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "render.py"


class RenderTest(unittest.TestCase):
    def test_svg_preserves_spaces_and_special_characters(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            art = base / "art"
            art.mkdir()
            (art / "example.txt").write_text("  /\\\n < & >\n\n")
            output = base / "output"
            subprocess.run([sys.executable, str(SCRIPT), str(art), str(output)], check=True, capture_output=True)
            root = ET.parse(output / "page-01.svg").getroot()
            texts = root.findall("{http://www.w3.org/2000/svg}text")
            self.assertEqual([text.text or "" for text in texts], ["example", "  /\\", " < & >", ""])
            self.assertTrue(all(text.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
                                for text in texts[1:]))


if __name__ == "__main__":
    unittest.main()

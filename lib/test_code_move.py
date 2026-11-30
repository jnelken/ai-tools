"""Tests for the pure helpers in lib/code_move.py.

Run from repo root: python3 -m unittest discover -s lib -p 'test_*.py'
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import code_move as cm  # noqa: E402


class ProjectKey(unittest.TestCase):
    def test_matches_claude_naming(self):
        self.assertEqual(cm.project_key("/Users/jake/Dropbox/code/koan-master"),
                         "-Users-jake-Dropbox-code-koan-master")
        self.assertEqual(cm.project_key("/Users/jake/.paradev/x"), "-Users-jake--paradev-x")


class RetargetJson(unittest.TestCase):
    def test_exact_and_nested_move_but_sibling_prefix_does_not(self):
        data = {"projects": {"/a/koan": 1, "/a/koan/sub": 2, "/a/koan-two": 3}}
        self.assertEqual(cm.retarget_json_projects(data, "/a/koan", "/b/koan"), 2)
        self.assertEqual(set(data["projects"]), {"/b/koan", "/b/koan/sub", "/a/koan-two"})

    def test_never_overwrites_existing_target(self):
        data = {"projects": {"/a/koan": 1, "/b/koan": 2}}
        self.assertEqual(cm.retarget_json_projects(data, "/a/koan", "/b/koan"), 0)
        self.assertEqual(data["projects"], {"/a/koan": 1, "/b/koan": 2})

    def test_missing_projects_key_is_a_noop(self):
        self.assertEqual(cm.retarget_json_projects({}, "/a", "/b"), 0)


class RetargetToml(unittest.TestCase):
    def test_rewrites_table_header_and_values_only_at_path_boundaries(self):
        text = '[projects."/a/koan"]\ntrust = "x"\n[projects."/a/koan-two"]\nroot = "/a/koan/sub"\n'
        out, n = cm.retarget_toml_text(text, "/a/koan", "/b/koan")
        self.assertEqual(n, 2)
        self.assertIn('[projects."/b/koan"]', out)
        self.assertIn('[projects."/a/koan-two"]', out)
        self.assertIn('root = "/b/koan/sub"', out)


if __name__ == "__main__":
    unittest.main()

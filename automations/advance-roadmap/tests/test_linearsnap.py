import json
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import linearsnap


def page(*ids, cursor=None):
    return CompletedProcess([], 0, json.dumps({"data": {"issues": {
        "nodes": [{"identifier": issue_id} for issue_id in ids],
        "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor},
    }}}), "")


class LinearSnapshotTests(unittest.TestCase):
    def snapshot(self, *responses):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "snapshot.json"
            with patch.object(linearsnap.subprocess, "run", side_effect=responses) as run, \
                    patch.object(linearsnap, "flatten", side_effect=lambda node: {"id": node["identifier"]}), \
                    patch.object(sys, "argv", ["linearsnap.py", "--out", str(output)]):
                self.assertEqual(linearsnap.main(), 0)
            return json.loads(output.read_text()), [call.args[0][-1] for call in run.call_args_list]

    def test_pages_both_collections_and_deduplicates(self):
        snapshot, queries = self.snapshot(
            page("DEV-1", cursor="active"), page("DEV-2"),
            page("DEV-3", cursor="closed"), page("DEV-2", "DEV-4"),
        )
        self.assertTrue(snapshot["ok"])
        self.assertFalse(snapshot["truncated"])
        self.assertEqual([issue["id"] for issue in snapshot["issues"]],
                         ["DEV-1", "DEV-2", "DEV-3", "DEV-4"])
        self.assertNotIn("after:", queries[0])
        self.assertIn('after: "active"', queries[1])
        self.assertNotIn("after:", queries[2])
        self.assertIn('after: "closed"', queries[3])
        self.assertIn('updatedAt: { gt: "-P180D" }', queries[3])

    def test_failed_later_page_exposes_no_partial_snapshot(self):
        snapshot, _ = self.snapshot(page("DEV-1"), page("DEV-2", cursor="closed"),
                                    CompletedProcess([], 1, "", "fetch failed"))
        self.assertFalse(snapshot["ok"])
        self.assertEqual(snapshot["issues"], [])
        self.assertIn("fetch failed", snapshot["error"])

    def test_repeated_cursor_fails_instead_of_looping(self):
        snapshot, _ = self.snapshot(page("DEV-1", cursor="same"), page("DEV-2", cursor="same"))
        self.assertFalse(snapshot["ok"])
        self.assertIn("repeated cursor", snapshot["error"])

"""Preview links: the incremental transcript scan, the per-card pick, and the Preview action."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import collect as C  # noqa: E402
import stages as S  # noqa: E402

PREVIEW = "https://deploy-preview-2179--woodrow.netlify.app"
BRANCH = "https://feature-x--woodrow.netlify.app/calendar?tab=1"


def line(text, role="assistant"):
    return json.dumps({"type": role, "message": {"content": [{"type": "text", "text": text}]}}) + "\n"


class Scan(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "s.jsonl")
        self.state = tempfile.TemporaryDirectory()
        self.addCleanup(self.state.cleanup)
        env = {"SSWT_BOARD_STATE_DIR": self.state.name}
        self.old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in self.old.items()])
        C._previews = None

    def write(self, *lines, mode="a"):
        with open(self.path, mode) as f:
            f.write("".join(lines))

    def test_finds_urls_in_any_turn_newest_last_and_skips_dashboard_links(self):
        self.write(line(f"Preview: {PREVIEW}."), line("Dashboard https://app.netlify.com/sites/woodrow/deploys/1"),
                   line(f"see [branch]({BRANCH}) and **{PREVIEW}**"), line("https://woodrow.netlify.app is production"))
        rec = C.scan_preview_urls(self.path)
        self.assertEqual(rec["urls"], [BRANCH, PREVIEW])  # PREVIEW mentioned again later moves to the end
        self.assertEqual(rec["offset"], os.path.getsize(self.path))

    def test_vercel_previews_count_and_trailing_punctuation_is_dropped(self):
        self.write(line("Live at https://woodrow-git-fix-team.vercel.app/x?a=1, ok"))
        self.assertEqual(C.scan_preview_urls(self.path)["urls"], ["https://woodrow-git-fix-team.vercel.app/x?a=1"])

    def test_incremental_scan_reads_only_new_bytes_and_keeps_old_urls(self):
        self.write(line(PREVIEW))
        rec = C.scan_preview_urls(self.path)
        self.write(line("no link here"), line(BRANCH))
        again = C.scan_preview_urls(self.path, rec)
        self.assertEqual(again["urls"], [PREVIEW, BRANCH])
        self.assertEqual(C.scan_preview_urls(self.path, again), again)

    def test_a_url_split_across_a_chunk_boundary_is_found_whole(self):
        self.write(line("x" * 50 + " " + PREVIEW + " tail" + "y" * 300))
        for chunk in range(60, 130, 7):
            rec = C.scan_preview_urls(self.path, None, chunk=chunk)
            self.assertEqual(rec["urls"], [PREVIEW], chunk)

    def test_a_replaced_shorter_file_is_rescanned(self):
        self.write(line(PREVIEW) + line("x" * 200))
        rec = C.scan_preview_urls(self.path)
        self.write(line(BRANCH), mode="w")
        self.assertEqual(C.scan_preview_urls(self.path, rec)["urls"], [BRANCH])

    def test_stored_in_the_previews_state_file_and_reloaded(self):
        self.write(line(PREVIEW))
        self.assertEqual(C.preview_urls("sess-1", self.path), [PREVIEW])
        with open(os.path.join(self.state.name, "previews.json")) as f:
            saved = json.load(f)
        self.assertEqual(saved["sess-1"]["urls"], [PREVIEW])
        C._previews = None  # a restart reads it back without rescanning old bytes
        self.write(line(BRANCH))
        self.assertEqual(C.preview_urls("sess-1", self.path), [PREVIEW, BRANCH])

    def test_keeps_only_the_newest_few(self):
        self.write(*[line(f"https://deploy-preview-{n}--woodrow.netlify.app") for n in range(1, 13)])
        urls = C.scan_preview_urls(self.path)["urls"]
        self.assertEqual(len(urls), C.PREVIEW_KEEP)
        self.assertTrue(urls[-1].startswith("https://deploy-preview-12--"))


class Pick(unittest.TestCase):
    def test_a_deploy_preview_only_counts_for_its_own_pr(self):
        other = "https://deploy-preview-7--woodrow.netlify.app"
        self.assertEqual(C.pick_preview([other, PREVIEW], 2179), PREVIEW)
        self.assertEqual(C.pick_preview([other, PREVIEW], 7), other)  # not the newest overall, but the one for PR 7
        self.assertEqual(C.pick_preview([PREVIEW], 2180), None)
        self.assertEqual(C.pick_preview([PREVIEW, BRANCH], 2180), BRANCH)  # a branch deploy has no PR number
        self.assertEqual(C.pick_preview([PREVIEW], None), PREVIEW)
        self.assertIsNone(C.pick_preview([], 1))

    def test_pr_body_fallback(self):
        self.assertEqual(C.pick_preview(C.body_preview_urls(f"## Test\n- [preview]({PREVIEW})"), 2179), PREVIEW)
        self.assertEqual(C.body_preview_urls(None), [])


class Action(unittest.TestCase):
    def test_open_preview_is_offered_only_with_a_preview_url(self):
        card = {"column": "pr_open", "role": "worker", "kind": "session", "pr": {"url": "https://github.com/x/y/pull/1", "state": "OPEN"}}
        self.assertNotIn("open_preview", S.actions_for(card))
        acts = S.actions_for(dict(card, preview_url=PREVIEW))
        self.assertIn("open_preview", acts)
        self.assertLess(acts.index("open_pr"), acts.index("open_preview"))
        self.assertEqual(acts[-1], "focus")


if __name__ == "__main__":
    unittest.main()

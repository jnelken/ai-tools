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
import workitems as W  # noqa: E402

PREVIEW = "https://deploy-preview-2179--woodrow.netlify.app"
BRANCH = "https://feature-x--woodrow.netlify.app/calendar?tab=1"


def urls(rec):
    return [e["url"] for e in rec["urls"]]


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
        self.assertEqual(urls(rec), [BRANCH, PREVIEW])  # PREVIEW mentioned again later moves to the end
        self.assertEqual(rec["offset"], os.path.getsize(self.path))

    def test_vercel_previews_count_and_trailing_punctuation_is_dropped(self):
        self.write(line("Live at https://woodrow-git-fix-team.vercel.app/x?a=1, ok"))
        self.assertEqual(urls(C.scan_preview_urls(self.path)), ["https://woodrow-git-fix-team.vercel.app/x?a=1"])

    def test_incremental_scan_reads_only_new_bytes_and_keeps_old_urls(self):
        self.write(line(PREVIEW))
        rec = C.scan_preview_urls(self.path)
        self.write(line("no link here"), line(BRANCH))
        again = C.scan_preview_urls(self.path, rec)
        self.assertEqual(urls(again), [PREVIEW, BRANCH])
        self.assertEqual(C.scan_preview_urls(self.path, again), again)

    def test_a_url_split_across_a_chunk_boundary_is_found_whole(self):
        self.write(line("x" * 50 + " " + PREVIEW + " tail" + "y" * 300))
        for chunk in range(60, 130, 7):
            rec = C.scan_preview_urls(self.path, None, chunk=chunk)
            self.assertEqual(urls(rec), [PREVIEW], chunk)

    def test_a_replaced_shorter_file_is_rescanned(self):
        self.write(line(PREVIEW) + line("x" * 200))
        rec = C.scan_preview_urls(self.path)
        self.write(line(BRANCH), mode="w")
        self.assertEqual(urls(C.scan_preview_urls(self.path, rec)), [BRANCH])

    def test_stored_in_the_previews_state_file_and_reloaded(self):
        self.write(line(PREVIEW))
        self.assertEqual(C.preview_urls("sess-1", self.path), [PREVIEW])
        with open(os.path.join(self.state.name, "previews.json")) as f:
            saved = json.load(f)
        self.assertEqual([e["url"] for e in saved["sess-1"]["urls"]], [PREVIEW])
        C._previews = None  # a restart reads it back without rescanning old bytes
        self.write(line(BRANCH))
        self.assertEqual(C.preview_urls("sess-1", self.path), [PREVIEW, BRANCH])

    def test_keeps_only_the_newest_few(self):
        self.write(*[line(f"https://deploy-preview-{n}--woodrow.netlify.app") for n in range(1, C.PREVIEW_KEEP + 5)])
        got = urls(C.scan_preview_urls(self.path))
        self.assertEqual(len(got), C.PREVIEW_KEEP)
        self.assertTrue(got[-1].startswith(f"https://deploy-preview-{C.PREVIEW_KEEP + 4}--"))


    def contexts(self, *lines):
        self.write(*lines)
        return {e["url"]: e["context"] for e in C.scan_preview_urls(self.path)["urls"]}

    def test_a_markdown_link_label_is_the_context(self):
        got = self.contexts(line(f"Check [woodrow #2179 calendar fix]({PREVIEW}) before merging"))
        self.assertEqual(got[PREVIEW], "woodrow #2179 calendar fix")

    def test_a_bullet_line_without_a_link_gives_its_words_minus_the_url_and_markers(self):
        got = self.contexts(line(f"Verdict\n- **woodrow #2179** preview: {PREVIEW} (CI green, `drafts`)\n- other"))
        self.assertEqual(got[PREVIEW], "woodrow #2179 preview: (CI green, drafts)")
        got = self.contexts(line(f"1. Branch deploy {BRANCH}"))
        self.assertEqual(got[BRANCH], "Branch deploy")

    def test_json_escapes_quotes_and_unicode_are_decoded(self):
        got = self.contexts(line(f"Preview \u201cfixed\u201d \"calendar\" caf\u00e9 \U0001F600: {PREVIEW}"))
        self.assertEqual(got[PREVIEW], "Preview \u201cfixed\u201d \"calendar\" caf\u00e9 \U0001F600")

    def test_context_is_capped_and_a_bare_url_has_none(self):
        got = self.contexts(line("word " * 80 + PREVIEW))
        self.assertLessEqual(len(got[PREVIEW]), C.PREVIEW_CONTEXT)
        self.assertTrue(got[PREVIEW].endswith("\u2026"))
        self.setUp()
        self.assertEqual(self.contexts(line(PREVIEW))[PREVIEW], "")

    def test_the_first_non_empty_context_wins_over_later_and_empty_ones(self):
        got = self.contexts(line(PREVIEW), line(f"Calendar fix: {PREVIEW}"), line(f"Something else: {PREVIEW}"))
        self.assertEqual(got[PREVIEW], "Calendar fix")

    def test_a_record_stored_in_the_old_format_is_rescanned_for_contexts(self):
        self.write(line(f"Calendar fix: {PREVIEW}"))
        old = {"path": self.path, "offset": os.path.getsize(self.path), "urls": [PREVIEW]}  # v1: bare strings, no version
        rec = C.scan_preview_urls(self.path, old)
        self.assertEqual(rec["ver"], C.PREVIEW_VERSION)
        self.assertEqual(rec["urls"], [{"url": PREVIEW, "context": "Calendar fix"}])
        self.assertEqual(C._entries([PREVIEW, {"url": BRANCH, "context": "x"}]), [{"url": PREVIEW, "context": ""}, {"url": BRANCH, "context": "x"}])

    def test_a_context_cut_by_a_chunk_edge_keeps_the_words_before_the_url(self):
        self.write(line("Calendar fix " + PREVIEW + " done"))
        entry = C.scan_preview_urls(self.path, None, chunk=90)["urls"][0]
        self.assertEqual(entry["url"], PREVIEW)
        self.assertTrue(entry["context"].startswith("Calendar fix"))


class Listing(unittest.TestCase):
    OTHER = "https://deploy-preview-7--woodrow.netlify.app"

    def test_newest_first_one_per_url_first_non_empty_context(self):
        mine = [{"url": self.OTHER, "context": ""}, {"url": PREVIEW, "context": "a"}]
        body = [{"url": self.OTHER, "context": "from the body"}]
        got = C.list_previews(mine, body)
        self.assertEqual([e["url"] for e in got], [PREVIEW, self.OTHER])
        self.assertEqual(got[1]["context"], "from the body")

    def test_a_card_with_a_pr_keeps_only_previews_that_fit_and_a_shared_one_lists_all(self):
        mine = [{"url": self.OTHER, "context": "seven"}, {"url": PREVIEW, "context": ""}, {"url": BRANCH, "context": "branch"}]
        self.assertEqual([e["url"] for e in C.list_previews(mine, pr_number=2179)], [BRANCH, PREVIEW])
        self.assertEqual([e["url"] for e in C.list_previews(mine, pr_number=None)], [BRANCH, PREVIEW, self.OTHER])

    def test_pr_body_previews_carry_their_line(self):
        got = C.body_previews(f"## Test\n- Calendar fix: {PREVIEW}\n- [Other]({self.OTHER})")
        self.assertEqual(got, [{"url": PREVIEW, "context": "Calendar fix"}, {"url": self.OTHER, "context": "Other"}])

    def test_a_worktree_unions_its_sessions_previews_without_duplicates(self):
        wt = {"id": "W1", "kind": "sswt", "workspace_id": "W1", "terminals": [], "pr": None}
        a = {"id": "S1", "kind": "session", "role": "worker", "worktree_id": "W1", "targets": [wt], "last_activity": 2,
             "terminals": [], "previews": [{"url": PREVIEW, "context": ""}, {"url": BRANCH, "context": "b"}]}
        b = {"id": "S2", "kind": "session", "role": "worker", "worktree_id": "W1", "targets": [wt], "last_activity": 1,
             "terminals": [], "previews": [{"url": PREVIEW, "context": "Calendar fix"}]}
        item = next(i for i in W.decorate([wt | {"kind": "sswt", "worktree_kind": "sswt"}, a, b]) if i["id"] == "W1")
        self.assertEqual([p["url"] for p in item["previews"]], [PREVIEW, BRANCH])
        self.assertEqual(item["previews"][0]["context"], "Calendar fix")
        self.assertEqual(item["preview_url"], PREVIEW)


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

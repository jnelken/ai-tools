"""stages.py (column rules, Needs-Jake, overrides, actions) and decisions.py, from fixtures.

    python3 -m unittest discover -s automations/sswt-board/tests
"""
import copy
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"


def load(name):
    spec = importlib.util.spec_from_file_location(f"sswt_{name}", HERE.parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


st = load("stages")
dc = load("decisions")
CASES = json.loads((FIX / "cards.json").read_text())


def case(name):
    return copy.deepcopy(next(c["card"] for c in CASES if c["name"] == name))


class ColumnRules(unittest.TestCase):
    def test_every_fixture_lands_in_its_column(self):
        for c in CASES:
            with self.subTest(c["name"]):
                self.assertEqual(st.classify(c["card"]), c["expect"])

    def test_every_rule_has_a_fixture(self):
        covered = {c["expect"] for c in CASES}
        for column, _ in st.RULES:
            self.assertIn(column, covered, f"no fixture lands in {column}")

    def test_rules_cover_every_column_once(self):
        self.assertEqual(sorted(c for c, _ in st.RULES), sorted(c for c, _ in st.COLUMNS))

    def test_draft_shows_as_chip(self):
        card = case("draft PR open")
        card["column"] = st.classify(card)
        self.assertIn(("draft", "m"), st.chips(card))

    def test_missing_project_chip_says_no_repo(self):
        card = dict(case("draft PR open"), project=None)
        self.assertEqual(st.chips(card)[0], ("no repo", "m"))  # not "?", which marks a pending question

    def test_deferred_and_sub_pr_chips(self):
        self.assertIn(("4 PM", "a"), st.chips(case("queued deferred")))
        self.assertIn(("→ trunk/big", "b"), st.chips(case("sub-PR with auto-merge stays PR open")))

    def test_internal_tools_posted_badge_takes_priority_over_merge_queue(self):
        card = case("internal-tools queued by label")
        card["pr"]["body"] += "\n" + st.BADGE
        self.assertEqual(st.classify(card), "posted")

    def test_column_names(self):
        self.assertEqual(st.column_id("PR open"), "pr_open")
        self.assertEqual(st.column_id("pr-open"), "pr_open")
        self.assertEqual(st.column_id("posted + auto-merge"), "posted")
        self.assertIsNone(st.column_id("nope"))


class Ticket(unittest.TestCase):
    def test_from_branch_title_or_name(self):
        self.assertEqual(st.ticket_of({"branch": "jake/con-4570-git-probe"}), "CON-4570")
        self.assertEqual(st.ticket_of({"branch": "fix/DEV-12"}), "DEV-12")
        self.assertEqual(st.ticket_of({"branch": "jake/tidy", "pr": {"title": "Tidy tables (CON-4628)"}}), "CON-4628")
        self.assertEqual(st.ticket_of({"branch": "x", "name": "#7 CON-1 thing"}), "CON-1")

    def test_branch_wins_and_non_tickets_are_ignored(self):
        self.assertEqual(st.ticket_of({"branch": "jake/con-1-a", "pr": {"title": "CON-2 b"}}), "CON-1")
        for branch in ("jake/help-center-guide-metrics", "ai-chat-v2", "jake/con4570", "x/a-12", "pr-1-2-api"):
            self.assertIsNone(st.ticket_of({"branch": branch}), branch)


class NeedsJake(unittest.TestCase):
    def base(self):
        return case("ready PR open")

    def test_quiet_card(self):
        self.assertEqual(st.needs_jake(self.base()), [])

    def test_stop_glyph_with_and_without_variation_selector(self):
        for glyph in ("🛑", "🛑\ufe0f"):
            card = self.base()
            card["terminals"][0]["glyph"] = glyph
            self.assertEqual(st.needs_jake(card), ["🛑 in the tab title"])

    def test_hands_on_and_blocked_glyphs_need_jake(self):
        for glyph in ("🙏", "🤷"):
            card = self.base()
            card["terminals"][0]["glyph"] = glyph
            self.assertEqual(st.needs_jake(card), [glyph + " in the tab title"])

    def test_running_checkpoint_and_done_glyphs_do_not_need_jake(self):
        for glyph in ("🟡", "🟢", "⬜", "🏁", "⛏️"):
            card = self.base()
            card["terminals"][0]["glyph"] = glyph
            self.assertEqual(st.needs_jake(card), [])

    def test_blocked_agent(self):
        card = self.base()
        card["terminals"].append({"id": "t-2", "glyph": None, "state": "blocked"})
        self.assertEqual(st.needs_jake(card), ["agent blocked"])

    def test_permission_request(self):
        card = dict(self.base(), permission_request=True)
        self.assertEqual(st.needs_jake(card), ["permission prompt"])

    def test_question_dialog(self):
        self.assertEqual(st.needs_jake(dict(self.base(), ask_user=True)), ["question dialog"])

    def test_changes_requested_only_while_open(self):
        card = self.base()
        card["pr"]["reviewDecision"] = "CHANGES_REQUESTED"
        self.assertEqual(st.needs_jake(card), ["changes requested"])
        card["pr"]["state"] = "MERGED"
        self.assertEqual(st.needs_jake(card), [])

    def test_pending_decisions(self):
        card = dict(self.base(), decisions={"questions": [{"text": "q", "opts": []}], "hash": "h"})
        self.assertEqual(st.needs_jake(card), ["decisions pending"])


class Overrides(unittest.TestCase):
    def test_fill_then_hold_until_derived_changes(self):
        ov = st.new_override("pr_open", "test", now=100)
        col, ov2, change = st.resolve_override("implementing", ov, now=101)
        self.assertEqual((col, change, ov2["derived_at_set"]), ("pr_open", "fill", "implementing"))
        col, kept, change = st.resolve_override("implementing", ov2, now=200)
        self.assertEqual((col, change), ("pr_open", None))
        self.assertIsNotNone(kept)
        col, gone, change = st.resolve_override("queued", ov2, now=300)
        self.assertEqual((col, gone, change), ("queued", None, "drop"))

    def test_drops_at_ttl(self):
        ov = dict(st.new_override("merged", ttl_s=3600, now=1000), derived_at_set="pr_open")
        self.assertEqual(st.resolve_override("pr_open", ov, now=4599)[0], "merged")
        self.assertEqual(st.resolve_override("pr_open", ov, now=4600), ("pr_open", None, "drop"))

    def test_incomplete_data_never_drops_or_fills(self):
        ov = dict(st.new_override("merged", now=0), derived_at_set="pr_open")
        self.assertEqual(st.resolve_override("planning", ov, now=1, complete=False), ("merged", ov, None))
        fresh = st.new_override("merged", now=0)
        self.assertEqual(st.resolve_override("planning", fresh, now=1, complete=False), ("merged", fresh, None))

    def test_no_override(self):
        self.assertEqual(st.resolve_override("planning", None, now=1), ("planning", None, None))

    def test_match_by_id_branch_or_name(self):
        card = case("ready PR open")
        for key in (card["id"], card["branch"], card["name"]):
            self.assertEqual(st.match_override({key: {"column": "merged"}}, card)[0], key)
        self.assertEqual(st.match_override({"other": {}}, card), (None, None))

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "overrides.json")
            st.save_overrides({"b": st.new_override("merged", now=5)}, path)
            self.assertEqual(st.load_overrides(path)["b"]["column"], "merged")
            self.assertEqual(st.load_overrides(os.path.join(d, "missing.json")), {})


class Actions(unittest.TestCase):
    def acts(self, name, **extra):
        card = case(name)
        card.update(extra)
        card["column"] = st.classify(card)
        return st.actions_for(card)

    def test_reap_only_on_local_merged(self):
        self.assertEqual(self.acts("merged")[0], "reap")
        self.assertNotIn("reap", self.acts("remote merged"))

    def test_reap_needs_a_clean_tree_and_no_busy_tab(self):
        clean = {"dirty": False, "net_new": "empty", "post_pr_marks": False}
        self.assertIn("reap", self.acts("merged", git=clean))
        self.assertNotIn("reap", self.acts("merged", git=dict(clean, dirty=True)))
        self.assertNotIn("reap", self.acts("merged", git=dict(clean, dirty=None, missing=True)))
        for state in ("working", "starting", "blocked"):
            self.assertNotIn("reap", self.acts("merged", terminals=[{"id": "t", "agent": "claude", "state": state}]), state)
        # a plain tab running a command is busy; one at the zsh prompt is not (reap.py's rule)
        self.assertNotIn("reap", self.acts("merged", terminals=[{"id": "t", "agent": None, "title": "npm test"}]))
        self.assertIn("reap", self.acts("merged", terminals=[{"id": "t", "agent": None, "title": "jake@mac1:~/code/app"}]))
        self.assertIn("reap", self.acts("merged", terminals=[{"id": "t", "agent": "claude", "state": "idle"}]))
        self.assertNotIn("reap", self.acts("merged", kind="git_worktree"))

    def test_release_only_local_queued(self):
        self.assertIn("release", self.acts("queued by marker"))
        self.assertNotIn("release", self.acts("queued by marker", local=False, git=None))
        self.assertNotIn("release", self.acts("internal-tools queued by label"))

    def test_release_internal_tools_review_queue_but_not_merge_queue(self):
        card = case("internal-tools queued by label")
        card["pr"]["labels"] = []
        card["pr"]["body"] += "\n" + st.QUEUED
        card["column"] = st.classify(card)
        self.assertEqual(card["column"], "queued")
        self.assertIn("release", st.actions_for(card))

    def test_post_pr_needs_an_idle_agent(self):
        self.assertIn("post_pr", self.acts("implementing by net-new commits", agent_terminal="t-1"))
        busy = [{"id": "t-1", "state": "working"}]
        self.assertNotIn("post_pr", self.acts("implementing by net-new commits", agent_terminal="t-1", terminals=busy))

    def test_needs_jake_puts_focus_first_and_manual_adds_clear(self):
        acts = self.acts("ready PR open", needs_jake=["agent blocked"], manual=True)
        self.assertEqual(acts[:2], ["focus", "clear_hold"])
        self.assertIn("open_pr", acts)


class Decisions(unittest.TestCase):
    def test_markdown_block(self):
        d = dc.parse((FIX / "decisions_markdown.txt").read_text())
        self.assertEqual([q["text"] for q in d["questions"]],
                         ["Ship the widget to everyone now? [IN_PROGRESS]", "What should the cleanup job delete? (held)"])
        self.assertEqual([o["letter"] for o in d["questions"][0]["opts"]], ["X", "Y", "Z"])
        self.assertEqual([o["letter"] for o in d["questions"][1]["opts"]], ["A", "B"])  # letters wrap Z -> A
        first = d["questions"][0]["opts"][0]
        self.assertEqual((first["text"], first["recommended"]), ("Yes: flip the flag for all users", True))
        self.assertFalse(d["questions"][0]["opts"][2]["recommended"])

    def test_rendered_screen_with_wrapped_lines(self):
        d = dc.parse((FIX / "decisions_screen.txt").read_text())
        self.assertEqual(len(d["questions"]), 2)
        q1 = d["questions"][0]
        self.assertTrue(q1["text"].startswith("Ship the widget to everyone now, or hold"))
        self.assertTrue(q1["text"].endswith("their review of the copy?"))
        self.assertEqual([o["letter"] for o in q1["opts"]], ["D", "E", "F"])
        self.assertTrue(q1["opts"][0]["text"].endswith("both teams signed off already"))
        self.assertTrue(q1["opts"][0]["recommended"])
        g = d["questions"][1]["opts"][0]
        self.assertEqual((g["letter"], g["recommended"]), ("G", True))
        self.assertEqual(dc.letters(d), set("DEFGH"))

    def test_session_moved_on(self):
        self.assertIsNone(dc.parse((FIX / "decisions_stale_screen.txt").read_text()))

    def test_no_block(self):
        self.assertIsNone(dc.parse("All done.\n\n✅ Done"))
        self.assertIsNone(dc.parse("All done.\n\n🏁 Done"))
        self.assertIsNone(dc.parse(""))

    def test_only_the_last_block_counts(self):
        old = "`❖ Decisions ──`\nOld?\n  **`A`** Yes (recommended)\n\n"
        d = dc.parse(old + (FIX / "decisions_markdown.txt").read_text())
        self.assertEqual(d["questions"][0]["opts"][0]["letter"], "X")

    def test_hash_tracks_content(self):
        text = (FIX / "decisions_markdown.txt").read_text()
        self.assertEqual(dc.parse(text)["hash"], dc.parse(text)["hash"])
        self.assertNotEqual(dc.parse(text)["hash"], dc.parse(text.replace("30 days", "60 days"))["hash"])

    def test_reply_text(self):
        d = dc.parse((FIX / "decisions_markdown.txt").read_text())
        self.assertEqual(dc.reply_text(["a", "X"], d), "X A")
        self.assertIsNone(dc.reply_text(["Q"], d))
        self.assertIsNone(dc.reply_text(["X; rm"], d))
        self.assertIsNone(dc.reply_text([], d))


if __name__ == "__main__":
    unittest.main()

"""Plain git worktrees as cards: enumeration, tab attachment by cwd, and the action guards."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["SSWT_BOARD_OVERRIDES"] = os.devnull

import actions  # noqa: E402
import board  # noqa: E402
import collect as C  # noqa: E402
import stages as S  # noqa: E402
import worktrees as W  # noqa: E402

ROOT_WS = "00000000-0000-4000-8000-00000000a001"
SSWT_WS = "00000000-0000-4000-8000-00000000a002"


class Fixture(unittest.TestCase):
    """A fake host: root checkout `acme` on main, one sswt, and the porcelain fixture's worktrees."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base)
        for rel in ("acme", "worktrees/acme-updates-dec-3", "sswts/acme/jake/feature", "worktrees/acme-review",
                    "worktrees/acme-master-copy", "sessions/x"):
            os.makedirs(os.path.join(self.base, rel))
        self.wt = os.path.join(self.base, "worktrees/acme-updates-dec-3")
        self.porcelain = (HERE / "fixtures" / "worktree_list.txt").read_text().replace("{base}", self.base)
        self.transcripts = {}
        for term, cwd in (("t-in", os.path.join(self.wt, "src")), ("t-root", os.path.join(self.base, "acme")),
                          ("t-ended", self.wt)):
            path = os.path.join(self.base, f"{term}.jsonl")
            with open(path, "w") as f:
                f.write(json.dumps({"type": "user", "cwd": os.path.join(self.base, "acme")}) + "\n")
                f.write(json.dumps({"type": "assistant", "cwd": cwd, "message": {"content": []}}) + "\n")
            self.transcripts[term] = path
        self.binds = {"t-in": {"path": self.transcripts["t-in"], "ended": None, "at": 2_000_000},
                      "t-root": {"path": self.transcripts["t-root"], "ended": None, "at": 1},
                      "t-ended": {"path": self.transcripts["t-ended"], "ended": 5, "at": 1}}
        self.data = {
            "projects": [{"id": "p1", "name": "acme", "path": os.path.join(self.base, "acme"),
                          "repo": "https://github.com/acme/acme"}],
            "workspaces": [
                {"id": ROOT_WS, "type": "local", "branch": "main", "projectId": "p1", "projectName": "acme",
                 "worktreePath": os.path.join(self.base, "acme")},
                {"id": SSWT_WS, "type": "worktree", "branch": "jake/feature", "projectId": "p1", "projectName": "acme",
                 "worktreePath": os.path.join(self.base, "sswts/acme/jake/feature")},
            ],
            "snapshot": {"workspaces": [
                {"id": ROOT_WS, "terminals": [
                    {"id": "t-in", "title": "⏳ post-pr", "agent": {"id": "claude", "state": "idle"}},
                    {"id": "t-root", "title": "", "agent": {"id": "claude", "state": "idle"}},
                    {"id": "t-ended", "title": "", "agent": None}]},
                {"id": SSWT_WS, "terminals": []}]},
        }
        self.host = C.Host("local", "mac1", True, True)
        prs = {"acme/acme": {"updates-dec-3": [{"number": 95, "state": "OPEN", "isDraft": True, "autoMerge": False,
                                                "labels": [], "baseRefName": "main", "url": "https://github.com/acme/acme/pull/95"}]}}
        real_run = C.run

        def fake_run(argv, timeout=20, cwd=None):
            if argv[-3:] == ["worktree", "list", "--porcelain"]:
                return 0, self.porcelain, ""
            if "rev-parse" in argv:
                return 1, "", "not a repo"
            return real_run(argv, timeout, cwd)

        with mock.patch.object(C, "run", fake_run):
            self.cards = board.skeletons(self.host, self.data, prs, {}, self.binds)
        self.plain = [c for c in self.cards if c.get("kind") == "git_worktree"]


class Enumerate(Fixture):
    def test_porcelain_parse(self):
        rows = W.parse_porcelain(self.porcelain)
        self.assertEqual([r["branch"] for r in rows],
                         ["main", "updates-dec-3", "jake/feature", "", "old-work", "master"])
        self.assertTrue(rows[3]["detached"] and rows[4]["prunable"])

    def test_one_card_per_unowned_named_branch(self):
        # root (main), the sswt's own path, detached, prunable and master copies are all skipped
        self.assertEqual([c["branch"] for c in self.plain], ["updates-dec-3"])
        self.assertEqual(sorted(c["branch"] for c in self.cards), ["jake/feature", "updates-dec-3"])
        self.assertNotIn(ROOT_WS, [c["id"] for c in self.cards])

    def test_card_targets_root_workspace_with_stable_id(self):
        c = self.plain[0]
        self.assertEqual(c["workspace_id"], ROOT_WS)
        self.assertEqual(c["id"], W.card_id(ROOT_WS, self.wt))
        self.assertRegex(c["id"], actions.UUID)
        self.assertEqual((c["host"], c["path"], c["pr"]["number"]), ("mac1", self.wt, 95))

    def test_tabs_attach_by_live_session_cwd(self):
        c = self.plain[0]
        self.assertEqual([t["id"] for t in c["terminals"]], ["t-in"])  # t-root is in the root, t-ended is over
        self.assertEqual(c["terminals"][0]["ws"], ROOT_WS)
        self.assertEqual(c["last_activity"], 2000)

    def test_remote_hosts_add_none(self):
        remote = C.Host("r1", "mac2", False, True)
        self.assertEqual(W.cards_for(remote, self.data, [(self.data["workspaces"][0], {})], set(), [], {}, None), [])

    def test_agent_worktree_paths(self):
        for p in ("/Users/j/code/woodrow/.claude/worktrees/agent-a83", "/Users/j/.claude/jobs/fee5a2cd/tmp/ev-sort-bar",
                  "/private/tmp/claude-501/x/scratchpad/wt-woodrow-4616", "/tmp/wt", "/Users/j/s/scratchpad/wt"):
            self.assertTrue(W.agent_path(p), p)
        for p in ("/Users/j/code/worktrees/folio-platform-updates-dec-3", "/Users/j/code/worktrees/api/jake/x",
                  "/Users/j/code/tmpfiles/wt", "/Users/j/.claude/jobs/fee5a2cd/out"):
            self.assertFalse(W.agent_path(p), p)
        self.assertEqual(self.plain[0]["agent_worktree"], W.agent_path(self.wt))  # tmp dirs vary by machine

    def test_codex_rollout_cwd(self):
        path = os.path.join(self.base, "rollout.jsonl")
        with open(path, "w") as f:
            f.write(json.dumps({"type": "session_meta", "payload": {"cwd": self.wt}}) + "\n")
            f.write(json.dumps({"type": "event_msg", "payload": {"type": "agent_message"}}) + "\n")
        self.assertEqual(W.session_cwd(path), self.wt)


class AgentWorktrees(unittest.TestCase):
    QUIET = {"kind": "worktree", "agent_worktree": True, "needs_jake": [], "terminals": [], "ws_terminals": []}

    def test_agent_kind_names_the_session_type(self):
        for path, kind in (("/Users/j/code/woodrow/.claude/worktrees/agent-a83", "subagent"),
                           ("/Users/j/.claude/jobs/fee5a2cd/tmp/ev-sort-bar", "job"),
                           ("/private/tmp/claude-501/x/scratchpad/wt", "scratch"), ("/tmp/wt", "scratch"),
                           ("/Users/j/code/worktrees/folio-platform-updates-dec-3", None)):
            self.assertEqual(W.agent_kind(path), kind, path)
            self.assertEqual(W.agent_path(path), kind is not None, path)

    def test_quiet_agent_worktrees_hide_but_live_or_waiting_ones_show(self):
        self.assertTrue(W.hidden_by_default(self.QUIET))
        self.assertFalse(W.hidden_by_default(dict(self.QUIET, needs_jake=["decisions pending"])))
        self.assertFalse(W.hidden_by_default(dict(self.QUIET, ws_terminals=[{"id": "t"}])))
        self.assertFalse(W.hidden_by_default(dict(self.QUIET, terminals=[{"id": "t"}])))
        self.assertFalse(W.hidden_by_default(dict(self.QUIET, kind="session")))  # a session card is a live tab
        self.assertFalse(W.hidden_by_default(dict(self.QUIET, agent_worktree=False)))

    def test_build_flags_and_labels_the_card(self):
        cards = [dict(c["card"], complete=True) for c in json.loads((HERE / "fixtures" / "cards.json").read_text())[:1]]
        cards[0].update(agent_worktree=True, agent_wt_kind="subagent", terminals=[])
        out, _ = board.build([dict(cards[0])], {}, now=1)
        card = next(c for col in out["columns"] for c in col["cards"])
        self.assertTrue(card["agent_hidden"])
        self.assertIn(("subagent worktree", "a"), card["chips"])
        live = dict(cards[0], kind="session", agent="claude", terminals=[{"id": "t", "glyph": "", "state": "idle", "agent": "claude"}])
        out, _ = board.build([live], {}, now=1)
        card = next(c for col in out["columns"] for c in col["cards"])
        self.assertFalse(card["agent_hidden"])
        self.assertIn(("subagent worktree · claude", "a"), card["chips"])
        asked = dict(cards[0], ask_user="Which SHA?", terminals=[])
        out, _ = board.build([asked], {}, now=1)
        card = next(c for col in out["columns"] for c in col["cards"])
        self.assertTrue(card["needs_jake"])
        self.assertFalse(card["agent_hidden"])


class ReplyAction(unittest.TestCase):
    def actions(self, **over):
        card = dict(json.loads((HERE / "fixtures" / "cards.json").read_text())[0]["card"], complete=True)
        out, _ = board.build([dict(card, **over)], {}, now=1)
        return next(c for col in out["columns"] for c in col["cards"])["actions"]

    def test_any_session_with_an_agent_tab_can_be_replied_to(self):
        self.assertIn("reply", self.actions(kind="session", agent_terminal="t"))
        self.assertNotIn("reply", self.actions(kind="session", agent_terminal=None))
        self.assertNotIn("reply", self.actions(kind="worktree", agent_terminal="t"))
        self.assertNotIn("reply", self.actions(kind="sswt", agent_terminal="t"))


class Classify(Fixture):
    def built(self, **git):
        c = dict(self.plain[0], complete=True, git=dict({"dirty": False, "net_new": "has", "post_pr_marks": False}, **git))
        out, _ = board.build([c], {}, now=1)
        return next(x for col in out["columns"] for x in col["cards"])

    def test_marks_file_puts_it_in_post_pr_running(self):
        c = self.built(post_pr_marks=True)
        self.assertEqual(c["column"], "postpr")
        self.assertIn(("git worktree", "b"), c["chips"])

    def test_never_offers_reap_and_focus_opens_the_root(self):
        c = self.built()
        c["pr"]["state"] = "MERGED"
        out, _ = board.build([dict(c)], {}, now=1)
        merged = out["columns"][-1]["cards"][0]
        self.assertEqual(merged["column"], "merged")
        self.assertNotIn("reap", merged["actions"])
        board._state["board"] = out
        self.addCleanup(board._state.__setitem__, "board", None)
        merged["actions"].append("reap")  # even if it slipped onto the card, the guard refuses
        with self.assertRaises(actions.Refused):
            actions.check(merged["id"], "reap")
        cmds, _ = actions.plan(merged, "focus", {})
        self.assertEqual(cmds, [["open", f"superset://v2-workspace/{ROOT_WS}"]])

    def test_typing_goes_to_the_tabs_workspace(self):
        c = self.built()
        snap = {"workspaces": [{"id": ROOT_WS, "terminals": [{"id": "t-in", "agent": {"id": "claude", "state": "idle"}}]}]}
        with mock.patch.object(C, "cli_snapshot", return_value=snap):
            cmds, _ = actions.typed_into(c, "t-in", "/post-pr")
            self.assertIn(ROOT_WS, cmds[0])
            with self.assertRaises(actions.Refused):
                actions.typed_into(c, "t-root", "/post-pr")  # a tab that isn't this card's


if __name__ == "__main__":
    unittest.main()

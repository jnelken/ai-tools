"""Session cards include root and no-repo terminals, with per-session state."""
import importlib.util
import sys
import json
import sqlite3
import tempfile
from unittest import mock
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

C = load("collect")
S = load("stages")
SS = load("sessions")

CLAUDE_SESSION = "6c264f01-947b-42d9-b9d3-0f1c1b6ed583"
CODEX_SESSION = "01a284d2-3d2c-784e-8d59-607cf88decdf"

class Sessions(unittest.TestCase):
    def setUp(self):
        self.host = C.Host("h", "jake1", True, True)
        self.data = {"projects": [], "workspaces": [
            {"id": "root", "name": "local", "type": "local", "branch": "main"},
            {"id": "issues", "name": "Issues", "type": "session"},
            {"id": "wt", "name": "feature", "type": "worktree", "branch": "feature"}],
            "snapshot": {"workspaces": [
                {"id": "root", "terminals": [{"id": "supademo", "title": "◐ workflows-supademo",
                  "agent": {"id": "claude", "state": "idle"}}, {"id": "shell", "agent": None}]},
                {"id": "issues", "terminals": [{"id": "pr95", "title": "○ post-pr",
                  "agent": {"id": "claude", "state": "idle"}}]},
                {"id": "wt", "terminals": [{"id": "worker", "title": "◐ feature",
                  "agent": {"id": "codex", "state": "working"}}]}]}}
        self.target = {"id": "wt", "workspace_id": "wt", "kind": "sswt", "branch": "feature", "repo": "acme/app"}
        self.binds = {"supademo": {"session": "b1e968cb", "event": "Failed", "ended": None, "at": 1000}}

    def cards(self, **kw):
        return SS.cards_for(self.host, self.data, [self.target], self.binds, {}, **kw)

    def test_one_card_per_live_terminal_including_root_and_no_repo(self):
        cards = self.cards()
        sessions = [c for c in cards if c["kind"] == "session"]
        self.assertEqual({c["id"] for c in sessions}, {"supademo", "pr95", "worker"})
        self.assertEqual(len(cards), 3)
        c = next(c for c in sessions if c["id"] == "supademo")
        self.assertEqual((c["name"], c["glyph"], c["session"]), ("workflows-supademo", "◐", "b1e968cb"))
        self.assertEqual(c["workspace"]["type"], "local")
        self.assertEqual((c["role"], c["branch"], c["targets"]), ("unlinked", "", []))
        self.assertEqual(S.classify(c), "orchestrating")
        self.assertIn("turn failed", S.needs_jake(c))
        self.assertEqual(len(c["terminals"]), 1)
        self.assertEqual(len(c["ws_terminals"]), 2)

    def test_ended_binding_is_hidden_and_unoccupied_worktree_remains(self):
        self.binds["worker"] = {"ended": 1000}
        cards = self.cards()
        self.assertNotIn("worker", [c["id"] for c in cards])
        self.assertEqual(next(c for c in cards if c["id"] == "wt")["kind"], "worktree")

    def test_worker_uses_workspace_target_and_orphans_have_only_session_actions(self):
        for c in self.cards():
            c.update(column=S.classify(c), needs_jake=S.needs_jake(c))
            if c["id"] == "worker":
                self.assertEqual((c["role"], c["link"]["confidence"]), ("worker", "certain"))
            else:
                self.assertEqual(S.actions_for(c), ["focus"])

    def test_binding_join_excludes_disposed_and_joins_registry_by_session(self):
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / ".superset/host/org/host.db"
            db.parent.mkdir(parents=True)
            with sqlite3.connect(db) as conn:
                conn.execute("create table terminal_agent_bindings (terminal_id, workspace_id, transcript_path, "
                             "agent_session_id, last_event_type, ended_at, last_event_at)")
                conn.execute("create table terminal_sessions (id, ended_at, dispose_requested_at)")
                conn.execute("insert into terminal_agent_bindings values ('supademo','root','path','b1e968cb','Failed',NULL,123)")
                conn.execute("insert into terminal_sessions values ('supademo',NULL,456)")
            with mock.patch.object(SS.C, "HOME", root):
                self.assertEqual(SS.bindings()["supademo"]["ended"], 456)
            cards = SS.cards_for(self.host, self.data, [self.target], self.binds,
                                 {"b1e968cb": {"name": "the session name", "cwd": "/repo"}})
            c = next(c for c in cards if c["id"] == "supademo")
            self.assertEqual(c["session_name"], "the session name")

    def test_pr95_in_no_repo_workspace_uses_transcript_worktree_reference(self):
        target = dict(self.target, id="plain95", workspace_id="root", kind="git_worktree",
                      path="/worktrees/folio-platform", repo="acme/folio-platform",
                      pr={"number": 95, "state": "OPEN"})
        self.binds["pr95"] = {"session": "7267dd20", "path": "fixture.jsonl"}
        entry = {"type": "assistant", "timestamp": 1796399000, "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {
                "command": "cd /worktrees/folio-platform && gh pr view 95"}}]}}
        with mock.patch.object(SS.A, "scan", return_value=[entry]):
            cards = SS.cards_for(self.host, self.data, [self.target, target], self.binds, {})
        c = next(c for c in cards if c["id"] == "pr95")
        self.assertEqual((c["role"], c["pr"]["number"], S.classify(c)), ("worker", 95, "pr_open"))
        self.assertEqual(c["link"]["source"], "transcript")
        self.assertNotIn("plain95", [c["id"] for c in cards])

    def test_post_pr_requires_a_certain_or_high_worker_session(self):
        worker = next(c for c in self.cards() if c["id"] == "worker")
        worker.update(column="implementing", agent_terminal="worker", terminals=[{"agent":"claude", "state":"idle"}])
        for confidence in ("certain", "high", "medium", None):
            worker["link"] = {"confidence": confidence}
            self.assertEqual("post_pr" in S.actions_for(worker), confidence in ("certain", "high"))
        worker.update(kind="worktree", role=None)
        self.assertNotIn("post_pr", S.actions_for(worker))

    def test_remote_sessions_do_not_join_local_binding_ids(self):
        self.host.local = False
        c = next(c for c in self.cards() if c["id"] == "supademo")
        self.assertIsNone(c["session"])
        self.assertFalse(c["turn_failed"])

    def receipt(self):
        row = {"hostId": self.host.id, "workspace": "wt", "terminal": "worker",
               "codexSessionId": CODEX_SESSION, "sourceClaudeSessionId": CLAUDE_SESSION}
        self.data["handoff_receipts"] = {("wt", "worker"): row}
        return row

    def test_remote_successor_keeps_provenance_after_source_is_gone(self):
        self.host.local = False
        self.host.name = "jake2"
        self.data["snapshot"]["workspaces"] = self.data["snapshot"]["workspaces"][-1:]
        receipt = self.receipt()
        receipt.update(brief="/private/brief-path", receipt="/private/receipt-path", paneId="pane")
        cards = self.cards()
        self.assertEqual([c["id"] for c in cards], ["worker"])
        self.assertEqual(cards[0]["session"], CODEX_SESSION)
        self.assertEqual(cards[0]["handoff"], {"source_claude_session_id": CLAUDE_SESSION})
        self.assertNotIn("/private/", json.dumps(cards))

    def test_receipt_from_authenticated_host_can_omit_host_id(self):
        for host_fields in ({}, {"hostId": None}):
            with self.subTest(host_fields=host_fields):
                row = self.receipt()
                row.pop("hostId")
                row.update(host_fields)
                worker = next(c for c in self.cards() if c["id"] == "worker")
                self.assertEqual(worker["session"], CODEX_SESSION)

    def test_exact_receipt_identity_and_codex_provider_are_required(self):
        for field in ("hostId", "workspace", "terminal"):
            with self.subTest(field=field):
                self.receipt()[field] = "other"
                worker = next(c for c in self.cards() if c["id"] == "worker")
                self.assertIsNone(worker["session"])
                self.assertNotIn("handoff", worker)
        self.receipt()
        self.data["snapshot"]["workspaces"][-1]["terminals"][0]["agent"]["id"] = "claude"
        worker = next(c for c in self.cards() if c["id"] == "worker")
        self.assertIsNone(worker["session"])
        self.assertNotIn("handoff", worker)

    def test_live_session_conflict_wins_and_a_match_keeps_provenance(self):
        self.receipt()
        different = "01a284d2-3d2c-784e-8d59-607cf88decdc"
        for sid in (different, CODEX_SESSION):
            with self.subTest(sid=sid):
                self.binds["worker"] = {"session": sid}
                worker = next(c for c in self.cards() if c["id"] == "worker")
                self.assertEqual(worker["session"], sid)
                self.assertEqual("handoff" in worker, sid == CODEX_SESSION)

    def test_receipt_cannot_revive_an_ended_or_missing_successor(self):
        self.receipt()
        self.binds["worker"] = {"ended": 1000}
        self.assertNotIn("worker", [c["id"] for c in self.cards()])
        self.host.local = False
        self.data["snapshot"]["workspaces"][-1]["terminals"] = []
        self.assertNotIn("worker", [c["id"] for c in self.cards()])

    def test_receipt_does_not_enrich_stale_snapshot(self):
        self.receipt()
        self.data["stale"] = True
        worker = next(c for c in self.cards() if c["id"] == "worker")
        self.assertIsNone(worker["session"])
        self.assertNotIn("handoff", worker)

if __name__ == "__main__":
    unittest.main()

"""collect.py helpers, board.build and the action guards (no subprocess, no network)."""
import importlib.util
import json
import os
import sys
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["SSWT_BOARD_OVERRIDES"] = os.devnull

import actions  # noqa: E402
import board  # noqa: E402
import collect  # noqa: E402

CASES = json.loads((HERE / "fixtures" / "cards.json").read_text())


class Helpers(unittest.TestCase):
    def test_best_pr_prefers_open_then_merged(self):
        merged, open_, closed = {"state": "MERGED", "n": 1}, {"state": "OPEN", "n": 2}, {"state": "CLOSED", "n": 3}
        self.assertEqual(collect.best_pr([merged, open_, closed])["n"], 2)  # fix-forward PR after a merge
        self.assertEqual(collect.best_pr([closed, merged])["n"], 1)
        self.assertEqual(collect.best_pr([closed])["n"], 3)
        self.assertIsNone(collect.best_pr([]))

    def test_ci_state(self):
        run = lambda status, concl="": {"__typename": "CheckRun", "status": status, "conclusion": concl}  # noqa: E731
        ctx = lambda state: {"__typename": "StatusContext", "state": state}  # noqa: E731
        self.assertEqual(collect.ci_state([run("COMPLETED", "SUCCESS"), ctx("SUCCESS")]), "pass")
        self.assertEqual(collect.ci_state([run("COMPLETED", "SUCCESS"), run("IN_PROGRESS")]), "pending")
        self.assertEqual(collect.ci_state([run("IN_PROGRESS"), run("COMPLETED", "FAILURE")]), "fail")
        self.assertEqual(collect.ci_state([ctx("PENDING")]), "pending")
        self.assertEqual(collect.ci_state([run("COMPLETED", "SKIPPED")]), "pass")
        self.assertIsNone(collect.ci_state([]))

    def test_repo_slug_and_glyph(self):
        self.assertEqual(collect.repo_slug("https://github.com/acme/app"), "acme/app")
        self.assertEqual(collect.repo_slug("git@github.com:acme/app.git"), "acme/app")
        self.assertIsNone(collect.repo_slug(""))
        self.assertEqual(collect.glyph_of("🛑 needs a call"), "🛑")
        self.assertIsNone(collect.glyph_of("jake@host:~/code"))

    def test_normalize_pr(self):
        pr = collect.normalize_pr({"number": 5, "state": "OPEN", "autoMergeRequest": {"mergeMethod": "SQUASH"},
                                   "labels": [{"name": "merge-queued"}], "statusCheckRollup": []})
        self.assertTrue(pr["autoMerge"])
        self.assertEqual(pr["labels"], ["merge-queued"])

    def test_host_data_collects_receipts_once_from_the_healthy_snapshot(self):
        host = collect.Host("remote-id", "jake2", False, True)
        snapshot = {"workspaces": []}
        workspaces = [{"id": "ws"}]
        projects = [{"id": "proj"}]
        receipts = {("ws", "successor"): {}}
        rows = {"workspaces": workspaces, "projects": projects}

        def receive(actual_host, data, pjson, home):
            self.assertIs(actual_host, host)
            self.assertEqual(data, {"snapshot": snapshot, "workspaces": workspaces, "projects": projects})
            self.assertIs(pjson, collect.pjson)
            self.assertEqual(home, collect.HOME)
            return receipts

        with (mock.patch.object(collect, "cli_snapshot", return_value=snapshot),
              mock.patch.object(collect, "pjson", side_effect=lambda name, *_: rows[name]),
              mock.patch.object(collect.H, "collect", side_effect=receive) as lookup):
            data = collect.host_data(host)
            lookup.assert_called_once()
            self.assertIs(data["handoff_receipts"], receipts)

    def test_optional_receipt_error_does_not_fail_host_snapshot(self):
        host = collect.Host("remote-id", "jake2", False, True)
        with (mock.patch.object(collect, "cli_snapshot", return_value={"workspaces": []}),
              mock.patch.object(collect, "pjson", return_value=[]),
              mock.patch.object(collect.H, "collect", side_effect=OSError("/private/receipt-path"))):
            data = collect.host_data(host)
        self.assertEqual(data["handoff_receipts"], {})
        self.assertNotIn("/private/", json.dumps(data))


class Build(unittest.TestCase):
    def test_build_places_cards_and_strips_bodies(self):
        cards = [dict(c["card"], complete=True) for c in CASES]
        out, changed = board.build(cards, {}, now=1000)
        self.assertFalse(changed)
        placed = {c["name"]: col["id"] for col in out["columns"] for c in col["cards"]}
        for c in CASES:
            self.assertEqual(placed[c["card"]["name"]], c["expect"], c["name"])
        self.assertTrue(all("body" not in (c.get("pr") or {}) for col in out["columns"] for c in col["cards"]))
        self.assertEqual(out["counts"]["total"], len(CASES))

    def test_counts_match_the_filter_toggles(self):
        """'N need you' and 'N reapable' count exactly the cards the header toggles show."""
        cards = [dict(c["card"], complete=True) for c in CASES]
        cards.append(dict(cards[0], id="00000000-0000-4000-8000-000000000099", name="merged-remote", local=False))
        out, _ = board.build(cards, {}, now=1000)
        laid = [c for col in out["columns"] for c in col["cards"]]
        reapable = [c["name"] for c in laid if "reap" in c["actions"]]
        self.assertTrue(reapable)
        self.assertTrue(all(c["column"] == "merged" and c["local"] for c in laid if c["name"] in reapable))
        self.assertNotIn("merged-remote", reapable)  # merged on jake2: no Reap button, so not counted
        self.assertEqual(out["counts"]["reapable"], len(reapable))
        self.assertEqual(out["counts"]["needs_jake"], sum(1 for c in laid if c["needs_jake"]))

    def test_build_applies_and_drops_overrides(self):
        card = dict(next(c["card"] for c in CASES if c["expect"] == "pr_open"), complete=True)
        ov = {card["branch"]: {"column": "merged", "derived_at_set": "pr_open", "expires_at": None}}
        out, changed = board.build([dict(card)], ov, now=1)
        self.assertFalse(changed)
        self.assertEqual(out["columns"][-1]["cards"][0]["manual"]["key"], card["branch"])
        moved = dict(card, pr=dict(card["pr"], state="MERGED"))
        out, changed = board.build([moved], ov, now=2)
        self.assertTrue(changed)
        self.assertEqual(ov, {})


class Guards(unittest.TestCase):
    def setUp(self):
        cards = [dict(c["card"], complete=True, host_id="local") for c in CASES]
        board._state["board"], _ = board.build(cards, {}, now=1)

    def tearDown(self):
        board._state["board"] = None

    def test_refusals(self):
        merged = next(c for col in board._state["board"]["columns"] for c in col["cards"] if c["column"] == "merged")
        with self.assertRaisesRegex(actions.Refused, "not allowed"):
            actions.check(merged["id"], "rm")
        with self.assertRaisesRegex(actions.Refused, "bad workspace id"):
            actions.check("../x", "reap")
        with self.assertRaisesRegex(actions.Refused, "isn't available"):
            actions.check(merged["id"], "release")
        self.assertEqual(actions.check(merged["id"], "reap")["id"], merged["id"])

    def test_typing_needs_an_idle_tab(self):
        card = next(c for col in board._state["board"]["columns"] for c in col["cards"] if c["column"] == "implementing")
        real = actions.fresh_terminal
        try:
            for state in ("blocked", "working", "starting", None):
                actions.fresh_terminal = lambda c, t, s=state: {"id": t, "title": "", "agent": "claude", "state": s}
                with self.assertRaisesRegex(actions.Refused, "only an idle tab"):
                    actions.typed_into(card, "t-1", "/post-pr")
            actions.fresh_terminal = lambda c, t: {"id": t, "title": "", "agent": "claude", "state": "idle"}
            cmds, text = actions.typed_into(card, "t-1", "/post-pr")
            self.assertEqual((cmds[0][-3:], cmds[1][-2:]), (["--text", "/post-pr", "--no-submit"], ["--keys", "enter"]))
        finally:
            actions.fresh_terminal = real

    def test_dry_run_reap_runs_nothing(self):
        merged = next(c for col in board._state["board"]["columns"] for c in col["cards"] if c["column"] == "merged")
        os.environ["SSWT_BOARD_DRY_RUN"] = "1"
        os.environ["SSWT_BOARD_ACTION_LOG"] = os.devnull
        try:
            actions.LOG = os.devnull
            res = actions.run_action(merged["id"], "reap", {})
        finally:
            os.environ.pop("SSWT_BOARD_DRY_RUN")
        self.assertTrue(res["dryRun"])
        self.assertEqual(res["commands"][0][-2:], ["--workspace", merged["id"]])


if __name__ == "__main__":
    unittest.main()


class PrBackoffTest(unittest.TestCase):
    def setUp(self):
        collect._pr_cache.clear(); collect._retry_at.clear(); collect._rate_until = 0

    def test_rate_limit_is_not_retried_until_reset(self):
        calls = []
        def boom(slug):
            calls.append(slug)
            raise RuntimeError("GraphQL: API rate limit already exceeded")
        with mock.patch.object(collect, "bulk_prs_by_branch", boom), mock.patch.object(collect, "rate_reset_at", lambda now: now + 1000):
            for slug in ("a/x", "a/y"):
                collect.prs_for(slug, 0)
            n = len(calls)
            for now in (15, 30, 999):
                self.assertTrue(collect.is_rate_limited(collect.prs_for("a/x", now)[1]))
            self.assertEqual(len(calls), n)  # held off until the reset
            collect.prs_for("a/x", 1001)
            self.assertEqual(len(calls), n + 1)

    def test_plain_failure_backs_off_per_repo(self):
        calls = []
        def boom(slug):
            calls.append(slug)
            raise RuntimeError("502")
        with mock.patch.object(collect, "bulk_prs_by_branch", boom):
            collect.prs_for("a/x", 0); collect.prs_for("a/x", 15)
            self.assertEqual(len(calls), 1)
            collect.prs_for("a/x", collect.ERROR_BACKOFF_S + 1)
            self.assertEqual(len(calls), 2)

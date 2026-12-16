"""leases.py: the global lease-issue collector (read-only, injected session state, tmp checkouts), and
actions.scope_refusal: an unrelated lease refusal never becomes a card's reap gate."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["SSWT_BOARD_OVERRIDES"] = os.devnull

import actions  # noqa: E402
import leases  # noqa: E402

CLAIMED = """# Claimed

- [ ] Datadog monitor cleanup
  - Lease: codex-1 | codex | jake1 | expected 2026-12-10T18:00Z
- [ ] Wire the retry
  - Lease: live-session | claude | jake1 | expected 2026-12-20T18:00Z
- [ ] Remote thing
  - Lease: far-session | claude | otherhost | expected 2026-12-12T09:30Z
"""


def repo(parent, name, claimed=None):
    root = Path(parent, name)
    (root / ".git").mkdir(parents=True)
    if claimed is not None:
        (root / ".in-progress").mkdir()
        (root / ".in-progress" / "claimed.md").write_text(claimed)
    return str(root.resolve())


def state(session, host, provider):
    return {"codex-1": "unknown", "live-session": "live", "far-session": "dead", "gone": "dead"}.get(session, "unknown")


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_lists_dead_and_unknown_leases_and_counts_live(self):
        root = repo(self.tmp.name, "api", CLAIMED)
        out = leases.collect([root], state=state)
        self.assertEqual((out["live"], out["checked"], out["errors"], out["total"]), (1, 1, 0, 2))
        self.assertEqual([i["state"] for i in out["issues"]], ["dead", "unknown"])  # dead first
        dead, unknown = out["issues"]
        self.assertEqual((dead["repo"], dead["item"], dead["session"], dead["provider"], dead["host"], dead["expected"]),
                         ("api", "Remote thing", "far-session", "claude", "otherhost", "2026-12-12T09:30Z"))
        self.assertEqual((unknown["item"], unknown["provider"]), ("Datadog monitor cleanup", "codex"))
        self.assertEqual(dead["root"], root)

    def test_edits_nothing(self):
        root = repo(self.tmp.name, "api", CLAIMED)
        path = Path(root, ".in-progress", "claimed.md")
        before = (path.read_bytes(), sorted(p.name for p in Path(root, ".in-progress").iterdir()))
        leases.collect([root], state=state)
        self.assertEqual((path.read_bytes(), sorted(p.name for p in Path(root, ".in-progress").iterdir())), before)

    def test_odd_checkouts_are_skipped_not_fatal(self):
        good = repo(self.tmp.name, "good", CLAIMED)
        empty = repo(self.tmp.name, "empty")  # no .in-progress at all
        notgit = os.path.join(self.tmp.name, "plain")
        os.mkdir(notgit)
        linked = repo(self.tmp.name, "linked", CLAIMED)
        os.rename(os.path.join(linked, ".in-progress"), os.path.join(linked, "real"))
        os.symlink(os.path.join(linked, "real"), os.path.join(linked, ".in-progress"))  # symlinked folder is refused
        missing = os.path.join(self.tmp.name, "nope")
        out = leases.collect([good, empty, notgit, linked, missing], state=state)
        self.assertEqual(out["checked"], 2)  # good and empty
        self.assertEqual(out["errors"], 3)
        self.assertEqual(out["total"], 2)

    def test_garbage_in_the_files_does_not_crash(self):
        root = repo(self.tmp.name, "junk", "\x00\xff not a lease\n- [ ] item\n  - Lease: bad | line\n")
        out = leases.collect([root], state=state)
        self.assertEqual((out["issues"], out["errors"]), ([], 0))
        (Path(root) / ".in-progress" / "claimed.md").write_bytes(b"\xff\xfe\x00bad utf8")
        self.assertEqual(leases.collect([root], state=state)["errors"], 1)

    def test_injected_lease_status_and_bad_rows(self):
        rows = {"/a": [("- [ ] one", "s1", "claude", "h", "2026-01-01T00:00Z", "dead"), ("junk",), ("- [ ] two", "s2", "claude", "h", "2026-01-02T00:00Z", "live")]}
        out = leases.collect(["/a", "/b"], lease_status=lambda root, **kw: rows[root] if root in rows else 1 / 0)
        self.assertEqual((out["total"], out["live"], out["checked"], out["errors"]), (1, 1, 1, 2))
        self.assertEqual(out["issues"][0]["item"], "one")

    def test_issue_list_is_capped_but_total_is_not(self):
        rows = [(f"- [ ] item {i}", f"s{i}", "claude", "h", "2026-01-01T00:00Z", "dead") for i in range(leases.MAX_ISSUES + 5)]
        out = leases.collect(["/a"], lease_status=lambda root, **kw: rows)
        self.assertEqual((len(out["issues"]), out["total"]), (leases.MAX_ISSUES, leases.MAX_ISSUES + 5))

    def test_default_state_is_the_real_inprogress_one(self):
        root = repo(self.tmp.name, "api", CLAIMED.replace("jake1", leases.inprogress().local_host()))
        with mock.patch.object(leases.C, "run", return_value=(0, "claude --resume live-session\n", "")) as run:
            out = leases.collect([root])
        self.assertEqual(out["errors"], 0)
        self.assertLessEqual(run.call_count, 1)  # one ps for every lease
        by = {i["session"]: i["state"] for i in out["issues"]}
        self.assertEqual(by.get("far-session"), "unknown")  # another host
        self.assertNotIn("live-session", by)  # seen in ps: live
        self.assertEqual(out["live"], 1)


class ItemText(unittest.TestCase):
    def test_marker_stripped_and_cut_lines_get_an_ellipsis(self):
        self.assertEqual(leases.item_text("- [ ] Short item"), "Short item")
        self.assertEqual(leases.item_text("- [ ] " + "x" * 74), "x" * 74 + "\u2026")  # inprogress cuts at 80
        self.assertEqual(leases.item_text(None), "")


class Roots(unittest.TestCase):
    def test_local_hosts_only_existing_deduplicated_plus_extra_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = repo(tmp, "a"), repo(tmp, "b")
            os.symlink(a, os.path.join(tmp, "a-link"))
            datas = [(True, {"projects": [{"path": a}, {"path": os.path.join(tmp, "a-link")}, {"path": "/no/such"}, {"path": None}, {}]}),
                     (False, {"projects": [{"path": b}]}), (True, None)]
            self.assertEqual(leases.roots_of(datas, extra=[]), [a])
            with mock.patch.dict(os.environ, {"SSWT_BOARD_LEASE_ROOTS": f"{b}::/no/such"}):
                self.assertEqual(leases.roots_of(datas), sorted([a, b]))


class Cache(unittest.TestCase):
    def setUp(self):
        leases._cache.update(at=0.0, roots=None, data=None)

    def test_reused_within_the_ttl_and_refreshed_after_or_when_roots_change(self):
        calls = []

        def collector(roots):
            calls.append(roots)
            return {"issues": [], "live": 0, "checked": len(roots), "errors": 0, "total": 0}
        leases.cached(["/a"], 100, collector)
        leases.cached(["/a"], 100 + leases.TTL_S - 1, collector)
        self.assertEqual(len(calls), 1)
        leases.cached(["/a"], 100 + leases.TTL_S, collector)
        leases.cached(["/a", "/b"], 100 + leases.TTL_S + 1, collector)
        self.assertEqual(len(calls), 3)

    def test_a_collector_that_raises_gives_an_empty_result(self):
        out = leases.cached(["/a"], 5, lambda roots: 1 / 0)
        self.assertEqual((out["issues"], out["total"], out["errors"]), ([], 0, 1))

    def test_missing_inprogress_module_is_reported_not_raised(self):
        with mock.patch.object(leases, "inprogress", return_value=None):
            out = leases.collect(["/a"])
        self.assertEqual((out["issues"], out["errors"]), ([], 1))


class ReapGate(unittest.TestCase):
    CARD = {"id": "11111111-aaaa", "workspace_id": "11111111-aaaa", "path": "/Users/jake/.superset/worktrees/api/fix-thing-123",
            "branch": "jake/fix-thing-123", "name": "fix thing"}

    def test_an_unrelated_owner_or_lease_refusal_is_replaced(self):
        for text in ("pending owner/lease in primary .in-progress/; settle ownership first",
                     "Lease held by codex-1 for 'Datadog monitor cleanup'"):
            self.assertEqual(actions.scope_refusal(self.CARD, text), actions.UNRELATED_LEASE)
            self.assertNotIn("Datadog", actions.UNRELATED_LEASE)

    def test_a_refusal_that_names_the_card_is_kept(self):
        for text in ("pending lease names workspace 11111111-aaaa", "lease on branch jake/fix-thing-123 held by s1",
                     "pending owner: item mentions /Users/jake/.superset/worktrees/api/fix-thing-123"):
            self.assertEqual(actions.scope_refusal(self.CARD, text), text)

    def test_other_refusals_and_release_wording_are_unchanged(self):
        for text in ("branch has stashed changes; preserve or finish the work", "PR not merged", "release the tab first", "", None):
            self.assertEqual(actions.scope_refusal(self.CARD, text), text)

    def test_short_card_values_never_match(self):
        card = dict(self.CARD, branch="fix", path="", id="x")
        self.assertEqual(actions.scope_refusal(card, "pending lease for fix"), actions.UNRELATED_LEASE)

    def test_preview_scopes_the_gate_detail(self):
        stdout = ('{"ok": false, "gates": [["worktree, not a root checkout", true, "/x"], '
                  '["clean tree, nothing to lose, PR merged, none open, HEAD carried", false, "pending owner/lease in primary .in-progress/; settle ownership first"]]}\n')
        with mock.patch.object(actions, "check", return_value=self.CARD), mock.patch.object(actions.C, "run", return_value=(1, stdout, "")):
            out = actions.preview(self.CARD["id"], "reap")
        self.assertEqual(out["gates"][0][2], "/x")
        self.assertEqual(out["gates"][1][2], actions.UNRELATED_LEASE)
        self.assertFalse(out["ok"])  # reap.py's verdict is never overridden

    def test_a_failed_reap_error_is_scoped_too(self):
        out = "pending owner/lease in primary .in-progress/; settle ownership first"
        with mock.patch.object(actions, "check", return_value=dict(self.CARD, host="h", project="p", local=True)), \
                mock.patch.object(actions, "plan", return_value=([["python3", "reap.py"]], "reap")), \
                mock.patch.object(actions.C, "run", return_value=(1, out, "")), mock.patch.object(actions.board, "refresh_soon"), \
                mock.patch.object(actions, "log"), mock.patch.dict(os.environ, {"SSWT_BOARD_DRY_RUN": "0"}):
            res = actions.run_action(self.CARD["id"], "reap", {})
        self.assertFalse(res["ok"])
        self.assertNotIn("pending owner", res["error"] + res["outputs"][0]["out"])
        self.assertIn("lease issues in the header", res["error"])


if __name__ == "__main__":
    unittest.main()

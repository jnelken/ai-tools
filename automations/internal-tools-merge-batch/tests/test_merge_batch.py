"""In-process queue tests: every gh/git/pnpm command goes to FakeCommands.

    python3 -m unittest discover -s automations/internal-tools-merge-batch/tests
"""

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("merge_batch", Path(__file__).resolve().parents[1] / "merge_batch.py")
mb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mb)
T0 = dt.datetime(2026, 11, 25, 21, 30, tzinfo=dt.timezone.utc).timestamp()


class FakeCommands:
    """Stateful GitHub, clone/tree and CI stub. Reject every unrecognized call."""

    def __init__(self):
        self.prs = {}
        self.calls = []
        self.conflicts = set()
        self.merge_errors = set()
        self.last_merge_sha = None
        self.pnpm_failure = None
        self.failures = {}
        self.existing_branches = set()
        self.fetched_heads = {}
        self.clones = []
        self.branch = None
        self.fetch_head = None
        self.tip = "main-sha"
        self.created = 100
        self.created_body = None
        self.close_marks_members = False

    def add(self, number, *, queued_at=None, **overrides):
        sha = f"sha{number}"
        pr = dict(number=number, title=f"PR {number}", body=mb.with_marker("Details", sha, queued_at or T0 - 900),
                  state="OPEN", isDraft=False, baseRefName="main", headRefOid=sha,
                  headRefName=f"feature-{number}", reviewDecision="", url=f"https://github.com/{mb.REPO}/pull/{number}",
                  labels=[{"name": mb.LABEL}], checks=[{"bucket": "pass", "name": "ci"}], mergedAt=None,
                  comments=[])
        pr.update(overrides)
        self.prs[number] = pr
        return pr

    def matching(self, *prefix):
        return [cmd for cmd, _ in self.calls if cmd[:len(prefix)] == prefix]

    @staticmethod
    def result(cmd, stdout="", stderr="", code=0):
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)

    def __call__(self, *cmd, input=None, cwd=None, timeout=mb.GH_TIMEOUT):
        self.calls.append((cmd, dict(input=input, cwd=cwd, timeout=timeout)))
        for prefix, failure in self.failures.items():
            if cmd[:len(prefix)] == prefix:
                return failure
        result = lambda out="", error="", code=0: self.result(cmd, out, error, code)
        arg = lambda name: cmd[cmd.index(name) + 1]
        if cmd[:3] == ("gh", "pr", "list"):
            assert arg("--repo") == mb.REPO and arg("--label") == mb.LABEL
            prs = [p for p in self.prs.values() if p["state"] == "OPEN" and
                   any(x["name"] == mb.LABEL for x in p["labels"])]
            return result(json.dumps([{k: p[k] for k in arg("--json").split(",")} for p in prs]))
        if cmd[:3] == ("gh", "pr", "create"):
            self.created_body = Path(arg("--body-file")).read_text()
            self.add(self.created, title=arg("--title"), body=self.created_body, headRefName=arg("--head"),
                     headRefOid=self.tip, labels=[], checks=[{"bucket": "pending", "name": "ci"}])
            return result(f"https://github.com/{mb.REPO}/pull/{self.created}\n")
        if cmd[:2] == ("gh", "pr"):
            assert arg("--repo") == mb.REPO
            number = int(cmd[3])
            pr = self.prs[number]
            action = cmd[2]
            if action == "view":
                return result(json.dumps({k: pr[k] for k in arg("--json").split(",")}))
            if action == "checks":
                checks = pr["checks"]
                if checks == "none":
                    return result(error="no checks reported on this branch", code=1)
                if checks == "error":
                    return result(error="GitHub temporarily unavailable", code=1)
                buckets = {c["bucket"] for c in checks}
                return result(json.dumps(checks), code=1 if buckets & {"fail", "cancel"} else 8 if "pending" in buckets else 0)
            if action == "edit":
                if "--body-file" in cmd:
                    pr["body"] = Path(arg("--body-file")).read_bytes().decode()
                if "--add-label" in cmd:
                    pr["labels"].append({"name": arg("--add-label")})
                if "--remove-label" in cmd:
                    pr["labels"] = [x for x in pr["labels"] if x["name"] != arg("--remove-label")]
                return result()
            if action == "comment":
                pr["comments"].append(arg("--body"))
                return result()
            if action == "close":
                pr["state"] = "CLOSED"
                if "--comment" in cmd:
                    pr["comments"].append(arg("--comment"))
                return result()
            if action == "merge":
                assert "--merge" in cmd
                if "--match-head-commit" in cmd and arg("--match-head-commit") != pr["headRefOid"]:
                    return result(error="head changed", code=1)
                pr["state"] = "MERGED"
                pr["mergedAt"] = mb.iso(T0)
                if number == self.created and self.close_marks_members:
                    self.prs[1]["state"] = "MERGED"
                return result()
        if cmd[:3] == ("gh", "repo", "clone"):
            self.clones.append(cmd[-1])
            Path(cmd[-1]).mkdir()
            return result()
        if cmd[:2] == ("gh", "api"):
            assert cmd[2:4] == ("-X", "DELETE")
            assert cmd[4].startswith(f"repos/{mb.REPO}/git/refs/heads/rollup/")
            return result()
        if cmd[0] == "git":
            assert cmd[1] == "-C"
            args = cmd[3:]
            if args == ("fetch", "origin", "main"):
                return result()
            if args[:3] == ("ls-remote", "--heads", "origin"):
                branch = args[3].removeprefix("refs/heads/")
                return result(f"existing\trefs/heads/{branch}" if branch in self.existing_branches else "")
            if args[:2] == ("checkout", "-b"):
                assert args[-1] == "origin/main"
                self.branch = args[2]
                self.tip = "main-sha"
                return result()
            if args[:2] == ("fetch", "origin") and args[2].startswith("pull/"):
                number = int(args[2].split("/")[1])
                self.fetch_head = self.fetched_heads.get(number, self.prs[number]["headRefOid"])
                return result()
            if args == ("rev-parse", "FETCH_HEAD"):
                return result(self.fetch_head + "\n")
            if args == ("rev-parse", "HEAD"):
                return result(self.tip + "\n")
            if args == ("diff", "--name-only", "--diff-filter=U"):
                return result("file.txt\n" if self.last_merge_sha in self.conflicts else "")
            if args[:2] == ("merge", "--no-ff"):
                sha = args[-1]
                self.last_merge_sha = sha
                if sha in self.conflicts:
                    return result(error="CONFLICT: edit/edit", code=1)
                if sha in self.merge_errors:
                    return result(error="Committer identity unknown", code=128)
                self.tip += f"+{sha}"
                return result()
            if args == ("merge", "--abort"):
                return result()
            if args[:2] == ("push", "origin"):
                self.existing_branches.add(args[2])
                return result()
        if cmd[0] == "pnpm":
            assert Path(cwd).name == "repo" and timeout == mb.LONG_TIMEOUT
            return result("test output\nFAILED combined tree" if tuple(cmd[1:]) == self.pnpm_failure else "ok",
                          code=1 if tuple(cmd[1:]) == self.pnpm_failure else 0)
        raise AssertionError(f"unexpected command {cmd!r}")


class MergeBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.env = patch.dict(os.environ, MERGE_BATCH_STATE_DIR=str(self.state), MERGE_BATCH_NOW=str(T0))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.fake = FakeCommands()
        runner = patch.object(mb, "run", self.fake)
        runner.start()
        self.addCleanup(runner.stop)
        self.out = ""

    def invoke(self, *args, at=None, expect=0):
        if at is not None:
            os.environ["MERGE_BATCH_NOW"] = str(at)
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            code = mb.main(list(args))
        self.out = stream.getvalue()
        self.assertEqual(code, expect, self.out)
        return self.out

    def config(self, **cfg):
        mb.write_config(cfg)

    def due(self, **cfg):
        self.config(lastSlotAt=mb.iso(T0 - 900), **cfg)

    def assert_labeled(self, number, expected=True):
        self.assertEqual(any(x["name"] == mb.LABEL for x in self.fake.prs[number]["labels"]), expected)

    def calls(self, *prefix):
        return self.fake.matching(*prefix)

    def git_calls(self, action):
        return [cmd for cmd, _ in self.fake.calls if cmd[0] == "git" and cmd[3] == action]

    def make_pending(self, *, age=60, **overrides):
        for n in (1, 2):
            if n not in self.fake.prs:
                self.fake.add(n)
        self.fake.add(100, labels=[], headRefOid="rollup-sha")
        pending = dict(rollupPr=100, rollupBranch="rollup/20261125-2130", headSha="rollup-sha",
                       members=[1, 2], memberShas={"1": "sha1", "2": "sha2"}, createdAt=mb.iso(T0 - age))
        pending.update(overrides)
        self.due(pending=pending)
        return pending

    def assert_only_reads(self):
        self.assertTrue(self.fake.calls)
        for cmd, _ in self.fake.calls:
            self.assertEqual(cmd[:2], ("gh", "pr"), cmd)
            self.assertIn(cmd[2], ("list", "view", "checks"), cmd)

    def test_boundary_first_tick_and_settle(self):
        self.assertFalse(mb.boundary_crossed(T0, None, 15))
        self.assertFalse(mb.boundary_crossed(T0 + 899, T0, 15))
        self.assertTrue(mb.boundary_crossed(T0 + 900, T0, 15))
        self.assertTrue(mb.boundary_crossed(T0, None, 0))
        self.fake.add(1, queued_at=T0 + 721)
        self.invoke()
        self.assertEqual(mb.read_config()["lastSlotAt"], mb.iso(T0))
        self.assertEqual(self.fake.calls, [])
        self.invoke(at=T0 + 899)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.out, "")
        self.invoke(at=T0 + 900)
        self.assertIn("settle window", self.out)
        self.assertEqual(len(self.fake.calls), 1)  # No view/checks during settle.
        self.assert_labeled(1)
        self.invoke(at=T0 + 1800)
        self.assertEqual(self.fake.prs[1]["state"], "MERGED")

    def test_settle_includes_cutoff_and_uses_boundary_not_tick(self):
        self.due()
        self.fake.add(1, queued_at=T0 - 180)
        self.fake.add(2, queued_at=T0 - 179)
        self.invoke(at=T0 + 120)
        self.assertEqual(self.fake.prs[1]["state"], "MERGED")
        self.assert_labeled(2)
        self.assertFalse(self.calls("gh", "pr", "view", "2"))

    def test_enqueue_body_roundtrip_and_idempotence_and_new_head(self):
        body = "## Summary\r\n![screen](https://img.example/a.png)\r\n[![CI](badge.svg)](url)\r\n\r\nTail  \r\n"
        pr = self.fake.add(12, body=body, labels=[])
        self.invoke("enqueue", f"https://github.com/{mb.REPO}/pull/12")
        first = pr["body"]
        self.assertEqual(first, body + f"\n\n<!-- merge-queued sha=sha12 queuedAt={mb.iso(T0)} -->\n")
        edits = self.calls("gh", "pr", "edit")
        self.assertEqual(len(edits), 2)
        self.assertIn("--body-file", edits[0])
        self.assertIn("--add-label", edits[1])
        self.assertIn("Queued #12; next slot", self.out)
        self.fake.calls.clear()
        self.invoke("enqueue", "12", at=T0 + 60)
        self.assertEqual(self.calls("gh", "pr", "edit"), [])
        self.assertEqual(pr["body"], first)
        pr["headRefOid"] = "new-head"
        self.invoke("enqueue", "12", at=T0 + 120)
        self.assertEqual(len(self.calls("gh", "pr", "edit")), 1)
        self.assertEqual(pr["body"], body + f"\n\n<!-- merge-queued sha=new-head queuedAt={mb.iso(T0 + 120)} -->\n")
        self.assertFalse(self.state.exists())  # enqueue has no lock/state writes.

    def test_enqueue_whitespace_marker_preserves_surrounding_body(self):
        old = f"<!--  merge-queued  sha = old   queuedAt = {mb.iso(T0 - 600)}  -->"
        body = f"before\n\n{old}\r\n![image](x)\nend\n"
        pr = self.fake.add(1, body=body)
        self.invoke("enqueue", "1")
        self.assertEqual(pr["body"], body.replace(old, f"<!-- merge-queued sha=sha1 queuedAt={mb.iso(T0)} -->"))

    def test_enqueue_rejects_foreign_url_and_ineligible_pr(self):
        self.invoke("enqueue", "https://github.com/else/repo/pull/1", expect=2)
        self.assertEqual(self.fake.calls, [])
        pr = self.fake.add(1)
        for field, value in (("state", "CLOSED"), ("isDraft", True), ("baseRefName", "dev")):
            old = pr[field]
            pr[field] = value
            self.invoke("enqueue", "1", expect=1)
            pr[field] = old
        self.assertEqual(self.calls("gh", "pr", "edit"), [])

    def test_enqueue_body_failure_never_adds_label_and_missing_label_fix(self):
        pr = self.fake.add(1, body="hello", labels=[])
        key = ("gh", "pr", "edit")
        self.fake.failures[key] = self.fake.result((), stderr="Label 'merge-queued' not found", code=1)
        self.invoke("enqueue", "1", expect=1)
        self.assertFalse(any("--add-label" in c for c in self.calls(*key)))
        pr["body"] = mb.with_marker("hello", "sha1", T0)
        self.fake.failures = {("gh", "pr", "edit", "1", "--repo", mb.REPO, "--add-label"):
                              self.fake.result((), stderr="Label 'merge-queued' not found", code=1)}
        self.fake.calls.clear()
        self.invoke("enqueue", "1", expect=1)
        self.assertIn(f"gh label create {mb.LABEL} -R {mb.REPO}", self.out)

    def test_head_moved_dequeues_once(self):
        self.due()
        pr = self.fake.add(1, headRefOid="moved")
        self.invoke()
        self.assert_labeled(1, False)
        self.assertEqual(len(pr["comments"]), 1)
        self.assertTrue(pr["comments"][0].startswith("merge-queue:"))
        self.assertIn("head moved; re-run enqueue", pr["comments"][0])
        self.invoke(at=T0 + 900)
        self.assertEqual(len(pr["comments"]), 1)

    def test_red_ci_dequeues_and_names_failures(self):
        self.due()
        pr = self.fake.add(1, checks=[{"bucket": "fail", "name": "tests"}, {"bucket": "cancel", "name": "build"}])
        self.invoke()
        self.assert_labeled(1, False)
        self.assertIn("build, tests", pr["comments"][0])

    def test_pending_ci_holds_without_label_or_comment(self):
        self.due()
        pr = self.fake.add(1, checks=[{"bucket": "pending", "name": "ci"}])
        self.invoke()
        self.assert_labeled(1)
        self.assertEqual(pr["comments"], [])
        self.assertEqual(self.calls("gh", "pr", "edit"), [])
        self.assertIn("checks pending", self.out)

    def test_no_checks_is_pending(self):
        for checks in ([], "none"):
            with self.subTest(checks=checks):
                self.due()
                self.fake.add(1, checks=checks)
                self.invoke()
                self.assert_labeled(1)
                self.assertEqual(self.fake.prs[1]["comments"], [])
                self.assertEqual(self.calls("gh", "pr", "merge"), [])
                self.assertIn("no checks reported", self.out)

    def test_changes_requested_dequeues(self):
        self.due()
        pr = self.fake.add(1, reviewDecision="CHANGES_REQUESTED")
        self.invoke()
        self.assert_labeled(1, False)
        self.assertIn("CHANGES_REQUESTED", pr["comments"][0])

    def test_draft_and_wrong_base_dequeue_closed_only_removes_label(self):
        self.due()
        self.fake.add(1, isDraft=True)
        self.fake.add(2, baseRefName="dev")
        self.fake.add(3)
        # list snapshots OPEN; the fresh view observes a closed PR.
        original = self.fake.__call__

        def close_on_view(*cmd, **kwargs):
            if cmd[:4] == ("gh", "pr", "view", "3"):
                self.fake.prs[3]["state"] = "CLOSED"
            return original(*cmd, **kwargs)

        with patch.object(mb, "run", close_on_view):
            self.invoke()
        for n in (1, 2, 3):
            self.assert_labeled(n, False)
        self.assertEqual(self.fake.prs[3]["comments"], [])

    def test_transient_and_malformed_results_hold(self):
        self.fake.add(1)
        cases = [(("gh", "pr", "view"), None),
                 (("gh", "pr", "view"), self.fake.result((), stdout="[]")),
                 (("gh", "pr", "checks"), self.fake.result((), stdout="not JSON", code=1)),
                 (("gh", "pr", "checks"), self.fake.result((), stdout="{}")),
                 (("gh", "pr", "checks"), self.fake.result((), stdout='[{"bucket":"pass","name":"ci"}]', code=2))]
        for prefix, result in cases:
            with self.subTest(prefix=prefix, result=result):
                self.due()
                self.fake.failures = {prefix: result}
                self.invoke()
                self.assert_labeled(1)
                self.assertEqual(self.fake.prs[1]["comments"], [])

    def test_single_direct_merge_no_clone_and_notified_cleared(self):
        self.due(notified={"1:old": "conflict", "2:sha2": "conflict"}, custom={"kept": True})
        self.fake.add(1)
        self.invoke()
        merges = self.calls("gh", "pr", "merge")
        self.assertEqual(len(merges), 1)
        self.assertEqual(merges[0][3], "1")
        self.assertIn("--merge", merges[0])
        self.assertIn("--match-head-commit", merges[0])
        self.assertEqual(self.calls("gh", "repo", "clone"), [])
        self.assert_labeled(1, False)
        self.assertEqual(mb.read_config()["notified"], {"2:sha2": "conflict"})
        self.assertEqual(mb.read_config()["custom"], {"kept": True})

    def test_direct_merge_failure_comments_once_and_retries(self):
        self.due()
        pr = self.fake.add(1)
        self.fake.failures[("gh", "pr", "merge")] = self.fake.result((), stderr="temporarily blocked", code=1)
        self.invoke()
        self.assertIn("!!!", self.out)
        self.invoke(at=T0 + 900)
        self.assertEqual(len(pr["comments"]), 1)
        self.assertEqual(mb.read_config()["notified"], {"1:sha1": "merge-failed"})
        self.assert_labeled(1)

    def test_two_pr_rollup_order_tests_push_state_and_cleanup(self):
        self.due()
        self.fake.add(1, queued_at=T0 - 300)
        self.fake.add(2, queued_at=T0 - 600)
        self.invoke()
        self.assertEqual(self.fake.branch, "rollup/20261125-2130")
        merges = self.git_calls("merge")
        self.assertEqual([c[-1] for c in merges], ["sha2", "sha1"])
        self.assertIn("Merge #2: PR 2", merges[0])
        self.assertEqual(self.calls("pnpm"), [("pnpm", "install", "--frozen-lockfile"), ("pnpm", "test"), ("pnpm", "run", "build")])
        self.assertEqual(len(self.git_calls("push")), 1)
        self.assertEqual(len(self.calls("gh", "pr", "create")), 1)
        self.assertEqual(self.fake.prs[100]["title"], "Rollup: #2, #1")
        self.assertIn("- #2 PR 2\n- #1 PR 1", self.fake.created_body)
        self.assertIn("<!-- merge-batch-rollup -->", self.fake.created_body)
        pending = mb.read_config()["pending"]
        self.assertEqual(pending["rollupPr"], 100)
        self.assertEqual(pending["rollupBranch"], self.fake.branch)
        self.assertEqual(pending["members"], [2, 1])
        self.assertEqual(pending["memberShas"], {"2": "sha2", "1": "sha1"})
        self.assertEqual(pending["headSha"], "main-sha+sha2+sha1")
        self.assertEqual(pending["createdAt"], mb.iso(T0))
        self.assertFalse(Path(self.fake.clones[0]).parent.exists())
        self.assert_labeled(1)
        self.assert_labeled(2)
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_branch_collision_uses_next_suffix(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.existing_branches.update({"rollup/20261125-2130", "rollup/20261125-2130-2"})
        self.invoke()
        self.assertEqual(self.fake.branch, "rollup/20261125-2130-3")

    def test_conflict_comment_once_across_two_slots(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.add(3)
        self.fake.conflicts.add("sha1")
        self.fake.pnpm_failure = ("test",)  # Keep the same cohort for the next slot.
        self.invoke()
        self.invoke(at=T0 + 900)
        self.assertEqual(len(self.fake.prs[1]["comments"]), 1)
        self.assertEqual(mb.read_config()["notified"]["1:sha1"], "conflict")
        self.assertEqual(len([c for c in self.git_calls("merge") if c[-1] == "--abort"]), 2)
        self.assert_labeled(1)

    def test_conflict_leaves_one_clean_member_direct_merge(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.conflicts.add("sha1")
        self.invoke()
        self.assertEqual(self.calls("gh", "pr", "merge")[0][3], "2")
        self.assertEqual(self.fake.prs[2]["state"], "MERGED")
        self.assert_labeled(1)
        self.assertEqual(self.calls("pnpm"), [])
        self.assertEqual(self.git_calls("push"), [])
        self.assertFalse(Path(self.fake.clones[0]).parent.exists())

    def test_all_conflicts_no_merge_or_push(self):
        self.due()
        for n in (1, 2):
            self.fake.add(n)
            self.fake.conflicts.add(f"sha{n}")
        self.invoke()
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assertEqual(self.git_calls("push"), [])
        self.assertNotIn("pending", mb.read_config())

    def test_fetched_sha_mismatch_skips_member(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.fetched_heads[1] = "pushed-again"
        self.invoke()
        self.assert_labeled(1)
        self.assertEqual(self.fake.prs[1]["comments"], [])
        self.assertEqual([c[-1] for c in self.git_calls("merge")], ["sha2"])
        self.assertEqual(self.fake.prs[2]["state"], "MERGED")

    def test_combined_tree_failure_no_push_and_members_remain(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.pnpm_failure = ("test",)
        self.invoke()
        self.assertEqual(self.git_calls("push"), [])
        self.assertEqual(self.calls("gh", "pr", "create"), [])
        self.assertEqual(self.calls("gh", "pr", "comment"), [])
        self.assertEqual(self.calls("pnpm", "run", "build"), [])
        self.assertIn("!!!", self.out)
        self.assertIn("pnpm test", self.out)
        self.assertIn("FAILED combined tree", self.out)
        self.assert_labeled(1)
        self.assert_labeled(2)
        self.assertFalse(Path(self.fake.clones[0]).parent.exists())

    def test_merge_failure_without_conflict_is_not_blamed_on_the_pr(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.merge_errors.add("sha1")
        self.invoke()
        self.assertEqual(self.calls("gh", "pr", "comment"), [])
        self.assertEqual(self.git_calls("push"), [])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assertIn("!!! rollup failed", self.out)
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1)
        self.assert_labeled(2)

    def test_pr_create_failure_deletes_the_pushed_branch(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.failures[("gh", "pr", "create")] = self.fake.result((), stderr="boom", code=1)
        self.invoke()
        self.assertEqual(len(self.git_calls("push")), 1)
        deletes = self.calls("gh", "api")
        self.assertEqual(len(deletes), 1)
        self.assertTrue(deletes[0][-1].startswith(f"repos/{mb.REPO}/git/refs/heads/rollup/"))
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1)

    def test_list_failure_does_not_burn_the_slot(self):
        self.due()
        self.fake.failures[("gh", "pr", "list")] = self.fake.result((), stderr="net down", code=1)
        before = mb.read_config()["lastSlotAt"]
        self.invoke()
        self.assertIn("!!! gh pr list", self.out)
        self.assertEqual(mb.read_config()["lastSlotAt"], before)

    def test_pending_rollup_merge_reconciles_open_and_already_merged_members(self):
        self.make_pending()
        self.fake.prs[1]["state"] = "MERGED"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0), notified={"1:sha1": "conflict", "2:sha2": "merge-failed"}))
        self.invoke()
        merges = self.calls("gh", "pr", "merge")
        self.assertEqual(len(merges), 1)
        self.assertEqual(merges[0][3], "100")
        self.assertIn("--merge", merges[0])
        self.assertIn("--delete-branch", merges[0])
        self.assert_labeled(1, False)
        self.assert_labeled(2, False)
        self.assertEqual(self.calls("gh", "pr", "close", "1"), [])
        self.assertIn("Merged via #100", self.calls("gh", "pr", "close", "2")[0])
        self.assertNotIn("pending", mb.read_config())
        self.assertEqual(mb.read_config()["notified"], {})

    def test_red_rollup_closes_and_deletes_branch_no_individual_merges(self):
        self.make_pending()
        self.fake.prs[100]["checks"] = [{"bucket": "fail", "name": "combined-ci"}]
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertIn("combined-ci", self.fake.prs[100]["comments"][0])
        self.assertEqual(self.fake.prs[100]["state"], "CLOSED")
        self.assertEqual(len(self.calls("gh", "api")), 1)
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1)
        self.assert_labeled(2)
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_rollup_timeout_at_thirty_minutes(self):
        self.make_pending(age=1800)
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertEqual(self.fake.prs[100]["state"], "CLOSED")
        self.assertIn("30-minute timeout", self.fake.prs[100]["comments"][0])
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1)
        self.assert_labeled(2)

    def test_pending_blocks_new_slot_and_preserves_last_slot(self):
        self.make_pending()
        self.fake.prs[100]["checks"] = [{"bucket": "pending", "name": "ci"}]
        self.invoke()
        self.assertNotEqual(mb.read_config()["lastSlotAt"], mb.iso(T0))
        self.assertIn("pending", mb.read_config())
        self.assertEqual(self.calls("gh", "pr", "list"), [])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_member_head_moved_rejects_rollup(self):
        self.make_pending()
        self.fake.prs[1]["headRefOid"] = "new-head"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertIn("member #1 head moved", self.fake.prs[100]["comments"][0])
        self.assertEqual(self.fake.prs[100]["state"], "CLOSED")
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assert_labeled(1)
        self.assert_labeled(2)
        self.assertNotIn("pending", mb.read_config())

    def test_rollup_head_moved_rejects(self):
        self.make_pending()
        self.fake.prs[100]["headRefOid"] = "tampered"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertEqual(self.fake.prs[100]["state"], "CLOSED")
        self.assertIn("rollup head moved", self.out)
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_hand_merged_rollup_reconciles_even_after_timeout(self):
        self.make_pending(age=4000)
        self.fake.prs[100]["state"] = "MERGED"
        self.fake.prs[1]["state"] = "MERGED"
        self.fake.prs[2]["headRefOid"] = "new-commits"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1, False)
        self.assert_labeled(2, False)
        self.assertEqual(self.fake.prs[2]["state"], "OPEN")
        self.assertIn("new commits were not part of rollup #100", self.fake.prs[2]["comments"][0])
        self.assertEqual(self.calls("gh", "pr", "checks"), [])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_hand_closed_rollup_clears_pending_and_deletes_branch(self):
        self.make_pending()
        self.fake.prs[100]["state"] = "CLOSED"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertNotIn("pending", mb.read_config())
        self.assertEqual(len(self.calls("gh", "api")), 1)
        self.assert_labeled(1)

    def test_failed_rollup_merge_retries_and_failed_close_retains_pending(self):
        self.make_pending()
        self.fake.failures[("gh", "pr", "merge")] = self.fake.result((), stderr="merge blocked", code=1)
        self.invoke()
        self.assertIn("pending", mb.read_config())
        self.assertEqual(self.calls("gh", "pr", "list"), [])
        self.fake.prs[100]["checks"] = [{"bucket": "fail", "name": "ci"}]
        self.fake.failures[("gh", "pr", "close")] = None
        self.invoke(at=T0 + 60)
        self.assertIn("pending", mb.read_config())
        self.assertEqual(self.calls("gh", "api"), [])

    def test_hand_labeled_pr_adopted_and_settles(self):
        self.due()
        body = "## Summary\n![image](x)\n"
        pr = self.fake.add(1, body=body)
        self.invoke()
        self.assertEqual(pr["body"], mb.with_marker(body, "sha1", T0))
        self.assertIn("adopt #1", self.out)
        self.assertIn("settle window", self.out)
        self.assertEqual(self.calls("gh", "pr", "view"), [])
        self.assertEqual(self.calls("gh", "pr", "checks"), [])

    def test_dry_run_single_is_only_reads_no_state_or_lock(self):
        self.fake.add(1)
        self.invoke("--dry-run")
        self.assertIn("slot not due", self.out)
        self.assertIn("would directly merge #1", self.out)
        self.assert_only_reads()
        self.assertFalse(self.state.exists())

    def test_dry_run_two_prs_is_only_reads_no_state_or_lock(self):
        self.fake.add(1)
        self.fake.add(2)
        self.invoke("--dry-run")
        self.assertIn("Rollup: #1, #2", self.out)
        self.assert_only_reads()
        self.assertFalse(self.state.exists())

    def test_dry_run_pending_is_only_reads_and_state_bytes_unchanged(self):
        self.make_pending()
        path = self.state / "merge-batch.json"
        before = path.read_bytes()
        with patch.object(mb, "write_config", side_effect=AssertionError("dry-run wrote state")), \
                patch.object(mb.fcntl, "flock", side_effect=AssertionError("dry-run locked")):
            self.invoke("--dry-run")
        self.assertIn("would merge rollup #100", self.out)
        self.assertNotIn("push and create Rollup", self.out)
        self.assert_only_reads()
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.state / "merge-batch.lock").exists())

    def test_dry_run_waiting_pending_logs_timing_without_running_slot(self):
        self.make_pending()
        self.fake.prs[100]["checks"] = "none"
        self.invoke("--dry-run")
        self.assertIn("dry-run: slot due", self.out)
        self.assertIn("pending rollup blocks a new slot", self.out)
        self.assertEqual(self.calls("gh", "pr", "list"), [])
        self.assert_only_reads()

    def test_real_tick_uses_blocking_exclusive_lock(self):
        with patch.object(mb.fcntl, "flock") as flock:
            self.invoke()
        flock.assert_called_once()
        self.assertEqual(flock.call_args.args[1], mb.fcntl.LOCK_EX)

    def test_dry_run_dequeue_adopt_and_reject_pending_are_only_reads(self):
        self.fake.add(1, body="no marker")
        self.fake.add(2, headRefOid="moved")
        self.invoke("--dry-run")
        self.assertIn("would adopt #1", self.out)
        self.assertIn("would dequeue #2", self.out)
        self.assert_only_reads()
        self.assertFalse(self.state.exists())
        self.make_pending(age=1800)
        before = (self.state / "merge-batch.json").read_bytes()
        self.invoke("--dry-run")
        self.assertIn("would comment, close rollup", self.out)
        self.assert_only_reads()
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)

    def test_now_skips_slot_and_settle_but_ci_still_gates(self):
        self.fake.add(1, queued_at=T0)
        self.fake.add(2, queued_at=T0, checks=[{"bucket": "fail", "name": "ci"}])
        self.fake.add(3, queued_at=T0, checks=[{"bucket": "pending", "name": "ci"}])
        self.invoke("--now")
        self.assertEqual(self.fake.prs[1]["state"], "MERGED")
        self.assert_labeled(2, False)
        self.assert_labeled(3)
        self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["1"])
        self.make_pending()
        self.fake.prs[100]["checks"] = "none"
        self.fake.calls.clear()
        self.invoke("--now")
        self.assertEqual(self.calls("gh", "pr", "list"), [])

    def test_dry_run_honors_settle_unless_now(self):
        self.fake.add(1, queued_at=T0)
        self.invoke("--dry-run")
        self.assertIn("settle window", self.out)
        self.assertEqual(self.calls("gh", "pr", "checks"), [])
        self.invoke("--dry-run", "--now")
        self.assertIn("would directly merge #1", self.out)
        self.assert_only_reads()
        self.assertFalse(self.state.exists())

    def test_status_is_read_only_and_prints_queue_and_pending(self):
        self.make_pending(age=120)
        self.fake.add(3, title="Fresh feature", queued_at=T0)
        self.fake.add(4, body="hand labeled")
        before = (self.state / "merge-batch.json").read_bytes()
        self.invoke("--status")
        for text in ("slotMin=15", "settleMin=3", "#1 PR 1", "marker sha=sha1", "queuedAt=", "#3 Fresh feature",
                     "settle=wait", "will adopt", "pending rollup #100", "members=[1, 2]", "age=2.0 min", "next slot"):
            self.assertIn(text, self.out)
        self.assert_only_reads()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
        self.assertFalse((self.state / "merge-batch.lock").exists())

    def test_custom_config_and_atomic_write_preserve_unknown_keys(self):
        self.config(slotMin=5, settleMin=0, custom="keep", lastSlotAt=mb.iso(T0 - 300))
        self.fake.add(1, queued_at=T0)
        self.invoke()
        cfg = mb.read_config()
        self.assertEqual(cfg["custom"], "keep")
        self.assertEqual(cfg["slotMin"], 5)
        self.assertEqual(self.fake.prs[1]["state"], "MERGED")
        self.assertEqual(list(self.state.glob(".merge-batch.*")), [])


class RunnerTests(unittest.TestCase):
    def test_subprocess_environment_timeouts_and_missing_binary(self):
        with patch.object(mb.subprocess, "run") as proc, patch.dict(os.environ, PATH="/usr/bin"):
            mb.run("pnpm", "test", cwd="/tmp", timeout=1800)
            _, kwargs = proc.call_args
            self.assertTrue(kwargs["env"]["PATH"].startswith(f"{Path.home()}/.local/share/mise/shims:/opt/homebrew/bin:"))
            self.assertEqual(kwargs["env"]["CI"], "true")
            self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(kwargs["timeout"], 1800)
            self.assertEqual(kwargs["cwd"], "/tmp")
        for error in (OSError("missing"), subprocess.TimeoutExpired("gh", 60)):
            with patch.object(mb.subprocess, "run", side_effect=error):
                self.assertIsNone(mb.run("gh", "pr", "list"))


if __name__ == "__main__":
    unittest.main()

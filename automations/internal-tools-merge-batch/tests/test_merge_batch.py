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
SERIAL_TEST = ("--recursive", "--workspace-concurrency=1", "--if-present", "test")


class FakeCommands:
    """Stateful GitHub, clone/tree and CI stub. Reject every unrecognized call."""

    def __init__(self):
        self.prs = {}
        self.calls = []
        self.conflicts = set()
        self.merge_errors = set()
        self.last_merge_sha = None
        self.pnpm_failure = None
        self.pnpm_failure_times = None  # None: fail every call of that step; N: only the first N
        self.pnpm_failure_output = "test output\nFAILED combined tree"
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
        self.compare_statuses = {}
        self.push_hook = None
        self.intent_before_push = None
        self.posts = []  # (PR URL, --note text) per flush.py --post-merged call
        self.post_codes = []  # exit codes for the next calls; empty means 0
        self.stacked = set()  # PR numbers that are native-stack members
        self.graphql = None  # None: normal; else (stdout, stderr, code) for every graphql call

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
        if "--post-merged" in cmd:
            assert cmd[1:2] == ("-I",) and cmd[2].endswith("pr-review-batch/flush.py") and "--landed" in cmd
            self.posts.append((arg("--post-merged"), arg("--note") if "--note" in cmd else None))
            code = self.post_codes.pop(0) if self.post_codes else 0
            return result("", "fake flush says no" if code else "", code)
        if cmd[:3] == ("gh", "pr", "list"):
            assert arg("--repo") == mb.REPO
            if "--head" in cmd:
                assert arg("--state") == "all" and arg("--json") == "number,state,headRefOid"
                prs = [p for p in self.prs.values() if p["headRefName"] == arg("--head")]
                return result(json.dumps([{k: p[k] for k in arg("--json").split(",")} for p in prs]))
            assert arg("--label") == mb.LABEL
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
        if cmd[:3] == ("gh", "api", "graphql"):
            if self.graphql:
                return result(*self.graphql)
            entry = {"position": 1} if int(arg("-F").split("=")[1]) in self.stacked else None
            return result(json.dumps({"data": {"repository": {"pullRequest": {"stackEntry": entry}}}}))
        if cmd[:2] == ("gh", "api"):
            if cmd[2].startswith(f"repos/{mb.REPO}/compare/"):
                assert cmd[2].startswith(f"repos/{mb.REPO}/compare/main...")
                assert cmd[3:] == ("--jq", ".status")
                sha = cmd[2].split("...")[1]
                return result(self.compare_statuses.get(sha, "behind") + "\n")
            assert cmd[2:4] == ("-X", "DELETE")
            assert cmd[4].startswith(f"repos/{mb.REPO}/git/refs/heads/rollup/")
            self.existing_branches.discard(cmd[4].split("refs/heads/")[1])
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
                self.intent_before_push = mb.read_config()["pending"]
                assert self.intent_before_push["state"] == "creating"
                assert self.intent_before_push["rollupBranch"] == args[2]
                assert self.intent_before_push["headSha"] == self.tip
                assert self.intent_before_push["rollupPr"] is None
                self.existing_branches.add(args[2])
                if self.push_hook:
                    self.push_hook()
                return result()
        if cmd[0] == "pnpm":
            assert Path(cwd).name == "repo" and timeout == mb.LONG_TIMEOUT
            fails = tuple(cmd[1:]) == self.pnpm_failure and self.pnpm_failure_times != 0
            if fails and self.pnpm_failure_times is not None:
                self.pnpm_failure_times -= 1
            return result(self.pnpm_failure_output if fails else "ok", code=1 if fails else 0)
        raise AssertionError(f"unexpected command {cmd!r}")


class MergeBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.logs = Path(self.tmp.name) / "logs"
        self.env = patch.dict(os.environ, MERGE_BATCH_STATE_DIR=str(self.state),
                               MERGE_BATCH_LOG_DIR=str(self.logs), MERGE_BATCH_NOW=str(T0))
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
            if cmd[:3] == ("gh", "api", "graphql"):
                continue  # read-only native-stack lookup
            if cmd[:2] == ("gh", "api"):
                self.assertTrue(cmd[2].startswith(f"repos/{mb.REPO}/compare/main..."), cmd)
                self.assertEqual(cmd[3:], ("--jq", ".status"))
                continue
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

    def test_enqueue_expected_head_rejects_moved_and_malformed_heads(self):
        head = "a" * 40
        pr = self.fake.add(12, headRefOid=head, labels=[])
        self.invoke("enqueue", "12", "--expected-head", "b" * 40, expect=1)
        self.assertEqual(self.calls("gh", "pr", "edit"), [])
        self.invoke("enqueue", "12", "--expected-head", "not-a-sha", expect=1)
        self.assertEqual(self.calls("gh", "pr", "edit"), [])
        self.invoke("enqueue", "12", "--expected-head", head)
        self.assert_labeled(12)
        self.assertEqual(mb.marker(pr["body"])["sha"], head)

    def test_head_moving_during_enqueue_is_rejected_by_the_slot_gate(self):
        head = "a" * 40
        pr = self.fake.add(12, headRefOid=head, labels=[])
        def racing_run(*cmd, **kwargs):
            if cmd[:3] == ("gh", "pr", "edit") and "--body-file" in cmd:
                pr["headRefOid"] = "b" * 40
            return self.fake(*cmd, **kwargs)
        with patch.object(mb, "run", racing_run):
            self.invoke("enqueue", "12", "--expected-head", head)
        self.assertEqual(mb.marker(pr["body"])["sha"], head)
        self.assert_labeled(12)
        self.config(lastSlotAt=mb.iso(T0))
        self.invoke(at=T0 + 900)
        self.assert_labeled(12, False)
        self.assertIn("head moved", pr["comments"][0])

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

    def test_young_empty_checks_hold_even_with_now(self):
        for checks in ([], "none"):
            for args in ((), ("--now",)):
                with self.subTest(checks=checks, args=args):
                    self.fake.calls.clear()
                    self.due()
                    pr = self.fake.add(1, queued_at=T0 - 179, checks=checks)
                    self.invoke(*args, at=T0)
                    self.assertEqual(pr["state"], "OPEN")
                    self.assert_labeled(1)
                    self.assertEqual(pr["comments"], [])
                    self.assertEqual(self.calls("gh", "pr", "merge"), [])
                    self.assertNotIn("no CI applies", self.out)
                    if args:
                        self.assertIn("hold #1: no checks reported (younger than settleMin)", self.out)
                    else:
                        self.assertIn("hold #1: settle window", self.out)

    def test_old_empty_checks_merge_even_with_now(self):
        for checks in ([], "none"):
            for args in ((), ("--now",)):
                with self.subTest(checks=checks, args=args):
                    self.fake.calls.clear()
                    self.due()
                    # With --now, age is measured from queuedAt to now, not the boundary.
                    queued_at = T0 - 120 if args else T0 - 180
                    pr = self.fake.add(1, queued_at=queued_at, checks=checks)
                    self.invoke(*args, at=T0 + 60)
                    self.assertEqual(pr["state"], "MERGED")
                    self.assert_labeled(1, False)
                    self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["1"])
                    logs = [line for line in self.out.splitlines() if "no CI applies" in line]
                    self.assertEqual(len(logs), 1)
                    self.assertIn("#1: no checks reported (no CI applies)", logs[0])

    def test_empty_rollup_checks_wait_for_created_at_age_even_with_now(self):
        for checks in ([], "none"):
            for age in (179, 180, 600):
                for args in ((), ("--now",)):
                    with self.subTest(checks=checks, age=age, args=args):
                        self.fake.calls.clear()
                        self.fake.prs.clear()
                        self.make_pending(age=age)
                        self.fake.prs[100]["checks"] = checks
                        self.invoke(*args, at=T0)
                        if age < 180:
                            self.assertIn("hold rollup #100: no checks reported (younger than settleMin)", self.out)
                            self.assertIn("pending", mb.read_config())
                            self.assertEqual(self.fake.prs[100]["state"], "OPEN")
                            self.assert_labeled(1)
                            self.assert_labeled(2)
                            self.assertEqual(self.calls("gh", "pr", "merge"), [])
                            self.assertNotIn("no CI applies", self.out)
                        else:
                            self.assertEqual(self.fake.prs[100]["state"], "MERGED")
                            self.assertNotIn("pending", mb.read_config())
                            self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["100"])
                            logs = [line for line in self.out.splitlines() if "no CI applies" in line]
                            self.assertEqual(len(logs), 1)
                            self.assertIn("#100: no checks reported (no CI applies)", logs[0])

    def test_empty_checks_use_configured_settle_min(self):
        for rollup in (False, True):
            for age in (299, 300):
                with self.subTest(rollup=rollup, age=age):
                    self.fake.calls.clear()
                    self.fake.prs.clear()
                    if rollup:
                        self.make_pending(age=age)
                        self.config(**dict(mb.read_config(), settleMin=5))
                        pr = self.fake.prs[100]
                        pr["checks"] = []
                    else:
                        self.due(settleMin=5)
                        pr = self.fake.add(1, queued_at=T0 - age, checks=[])
                    self.invoke("--now", at=T0)
                    self.assertEqual(pr["state"], "OPEN" if age < 300 else "MERGED")
                    self.assertIn("younger than settleMin" if age < 300 else "no CI applies", self.out)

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

    def test_native_stack_member_is_skipped_not_merged(self):
        self.due()
        self.fake.add(1)
        self.fake.stacked.add(1)
        self.invoke()
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assertEqual(self.fake.prs[1]["comments"], [])
        self.assert_labeled(1, True)

    def test_stack_lookup_transient_error_holds_and_schema_error_means_not_member(self):
        self.due()
        self.fake.add(1)
        self.fake.graphql = ("", "HTTP 502", 1)
        self.invoke()
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assert_labeled(1, True)
        self.fake.graphql = ("", "Field 'stackEntry' doesn't exist on type 'PullRequest'", 1)
        self.due()
        self.invoke()
        self.assertEqual(len(self.calls("gh", "pr", "merge")), 1)

    def test_direct_merge_posts_the_merged_pr_to_pr_review_once(self):
        self.due()
        self.fake.add(1)
        self.invoke()
        self.assertEqual(self.fake.posts, [(f"https://github.com/{mb.REPO}/pull/1", None)])
        self.assertNotIn("postMerged", mb.read_config())
        self.invoke(at=T0 + 300)
        self.assertEqual(len(self.fake.posts), 1)

    def test_rollup_members_are_posted_after_the_rollup_merges(self):
        self.make_pending()
        self.fake.prs[100]["checks"] = [{"bucket": "pass", "name": "ci"}]
        self.invoke()
        base = f"https://github.com/{mb.REPO}/pull"
        note = f"Merged in rollup <{base}/100|#100>"
        self.assertEqual(self.fake.posts, [(f"{base}/1", note), (f"{base}/2", note)])
        self.assertNotIn("postMerged", mb.read_config())

    def test_a_member_with_new_commits_is_not_announced_as_merged(self):
        self.make_pending()
        self.fake.prs[100]["checks"] = [{"bucket": "pass", "name": "ci"}]
        self.fake.prs[2]["body"] = mb.with_marker("Details", "newer-sha", T0 - 60)
        self.invoke()
        self.assertEqual([url.rsplit("/", 1)[1] for url, _ in self.fake.posts], ["1"])

    def test_failed_post_is_retried_on_the_next_tick_without_a_slot(self):
        self.due()
        self.fake.add(1)
        self.fake.post_codes = [1]
        self.invoke()
        self.assertIn("hold merged post #1 (attempt 1)", self.out)
        self.assertEqual(mb.read_config()["postMerged"], [{"number": 1, "via": None, "attempts": 1}])
        self.invoke(at=T0 + 60)  # same slot: no boundary, but the post still retries
        self.assertEqual(len(self.fake.posts), 2)
        self.assertNotIn("postMerged", mb.read_config())

    def test_refused_post_is_dropped_and_a_stuck_one_gives_up(self):
        self.due()
        self.fake.add(1)
        self.fake.post_codes = [2]
        self.invoke()
        self.assertIn("!!! giving up on the #pr-review post for merged #1: refused", self.out)
        self.assertNotIn("postMerged", mb.read_config())
        self.config(lastSlotAt=mb.iso(T0), postMerged=[{"number": 7, "via": None, "attempts": mb.POST_MAX_ATTEMPTS - 1}])
        self.fake.post_codes = [1]
        self.invoke(at=T0 + 60)
        self.assertIn("!!! giving up on the #pr-review post for merged #7: 12 failed attempts", self.out)
        self.assertNotIn("postMerged", mb.read_config())

    def test_dry_run_never_posts(self):
        self.due()
        self.fake.add(1)
        self.invoke("--dry-run")
        self.assertEqual(self.fake.posts, [])
        self.assertNotIn("postMerged", mb.read_config())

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
        self.assertEqual(self.calls("pnpm"), [("pnpm", "install", "--frozen-lockfile"), ("pnpm", *SERIAL_TEST), ("pnpm", "run", "build")])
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
        self.fake.pnpm_failure = SERIAL_TEST  # Keep the same cohort for the next slot.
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
        self.fake.pnpm_failure = SERIAL_TEST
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

    def test_test_step_runs_serially_and_a_flaky_failure_is_retried_once(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.pnpm_failure = SERIAL_TEST
        self.fake.pnpm_failure_times = 1
        self.invoke()
        self.assertEqual(self.calls("pnpm"), [("pnpm", "install", "--frozen-lockfile"), ("pnpm", *SERIAL_TEST),
                                              ("pnpm", *SERIAL_TEST), ("pnpm", "run", "build")])
        self.assertEqual(self.out.count("!!! pnpm test failed once; retrying"), 1)
        self.assertNotIn("rollup failed", self.out)
        self.assertEqual(len(self.calls("gh", "pr", "create")), 1)
        self.assertEqual(list(self.logs.glob("*")) if self.logs.exists() else [], [])

    def test_failure_after_retry_saves_full_log_and_names_it_with_a_clean_tail(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.pnpm_failure = SERIAL_TEST
        noisy = "\x1b[31mFAIL\x1b[39m start\n" + "x" * 2000 + "\nTail \x1b[1mmarker\x1b[22m done"
        self.fake.pnpm_failure_output = noisy
        self.invoke()
        self.assertEqual(len(self.calls("pnpm", *SERIAL_TEST)), 2)
        self.assertEqual(self.calls("pnpm", "run", "build"), [])
        self.assertEqual(self.git_calls("push"), [])
        path = self.logs / "pnpm-test-20261125-2130.log"
        self.assertEqual([f.name for f in self.logs.iterdir()], [path.name])
        saved = path.read_text(encoding="utf-8")
        self.assertIn("attempt 1", saved)
        self.assertIn("attempt 2", saved)
        self.assertIn("\x1b[31mFAIL", saved)
        self.assertEqual(saved.count("x" * 2000), 2)
        line = next(x for x in self.out.splitlines() if "!!! rollup failed" in x)
        self.assertIn(f"full log: {path}", line)
        self.assertIn("Tail marker done", line)
        self.assertNotIn("\x1b", line)
        self.assertNotIn("FAIL start", line)
        self.assertLess(len(line.split("): ", 1)[1]), 301)
        self.assert_labeled(1)
        self.assert_labeled(2)

    def test_install_and_build_failures_are_not_retried_and_get_their_own_logs(self):
        self.fake.add(1)
        self.fake.add(2)
        for step, args in (("install", ("install", "--frozen-lockfile")), ("build", ("run", "build"))):
            with self.subTest(step=step):
                self.due()
                self.fake.pnpm_failure = args
                self.fake.calls.clear()
                self.invoke(at=T0)
                self.assertEqual(len(self.calls("pnpm", *args)), 1)
                self.assertNotIn("retrying", self.out)
                self.assertTrue((self.logs / f"pnpm-{step}-20261125-2130.log").exists())
                self.assertIn(f"pnpm-{step}-20261125-2130.log", self.out)
                self.assertEqual(self.git_calls("push"), [])

    def test_only_the_newest_ten_pnpm_logs_are_kept(self):
        self.logs.mkdir(parents=True)
        for i in range(12):
            old = self.logs / f"pnpm-test-2026010{i % 10}-{i:04d}.log"
            old.write_text("old")
            os.utime(old, (1000 + i, 1000 + i))
        other = self.logs / "merge_batch.log"
        other.write_text("keep")
        os.utime(other, (1, 1))
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.pnpm_failure = SERIAL_TEST
        self.invoke()
        kept = sorted(f.name for f in self.logs.glob("pnpm-*.log"))
        self.assertEqual(len(kept), 10)
        self.assertIn("pnpm-test-20261125-2130.log", kept)
        self.assertNotIn("pnpm-test-20260100-0000.log", kept)
        self.assertNotIn("pnpm-test-20260101-0001.log", kept)
        self.assertTrue(other.exists())

    def test_unwritable_log_dir_still_fails_the_rollup_cleanly(self):
        self.logs.parent.mkdir(parents=True, exist_ok=True)
        self.logs.write_text("a file, not a directory")
        self.due()
        self.fake.add(1)
        self.fake.add(2)
        self.fake.pnpm_failure = SERIAL_TEST
        self.invoke()
        self.assertIn("could not save pnpm test log", self.out)
        self.assertIn("full log: not saved", self.out)
        self.assertEqual(self.git_calls("push"), [])
        self.assert_labeled(1)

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
        deletes = self.calls("gh", "api", "-X")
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

    def crash_after_push(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)

        def crash():
            raise SystemExit("creator died after push")

        self.fake.push_hook = crash
        with self.assertRaisesRegex(SystemExit, "creator died"):
            self.invoke()
        self.fake.push_hook = None
        pending = mb.read_config()["pending"]
        self.assertEqual(pending, self.fake.intent_before_push)
        self.assertEqual(pending["state"], "creating")
        self.assertEqual(pending["members"], [1, 2])
        self.assertEqual(pending["memberShas"], {"1": "sha1", "2": "sha2"})
        self.assertEqual(pending["createdAt"], mb.iso(T0))
        self.assertEqual(self.calls("gh", "pr", "create"), [])
        self.assertIn(pending["rollupBranch"], self.fake.existing_branches)
        self.fake.calls.clear()
        return pending

    def test_crash_after_push_recovers_by_adopting_existing_pr(self):
        pending = self.crash_after_push()
        self.fake.add(100, labels=[], headRefName=pending["rollupBranch"], headRefOid=pending["headSha"],
                      checks=[{"bucket": "pending", "name": "ci"}])
        self.invoke(at=T0 + 60)
        self.assertIn("adopted rollup #100", self.out)
        adopted = mb.read_config()["pending"]
        self.assertEqual(adopted, dict(pending, rollupPr=100, state="open"))
        self.assertTrue(self.calls("gh", "pr", "view", "100"))
        self.assertEqual(self.calls("gh", "api", "-X", "DELETE"), [])
        self.fake.prs[100]["checks"] = [{"bucket": "pass", "name": "ci"}]
        self.invoke(at=T0 + 120)
        self.assertNotIn("pending", mb.read_config())
        self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["100"])

    def test_crash_after_push_without_pr_deletes_branch_and_clears_intent(self):
        pending = self.crash_after_push()
        self.invoke(at=T0 + 60)
        self.assertNotIn("pending", mb.read_config())
        self.assertNotIn(pending["rollupBranch"], self.fake.existing_branches)
        self.assertEqual(len(self.calls("gh", "api", "-X", "DELETE")), 1)
        self.assertEqual(self.calls("gh", "pr", "create"), [])
        self.assert_labeled(1)
        self.assert_labeled(2)

    def test_recovery_delete_errors_retain_intent_and_retry(self):
        pending = self.crash_after_push()
        self.fake.failures[("gh", "api", "-X", "DELETE")] = self.fake.result((), stderr="Forbidden", code=1)
        self.invoke(at=T0 + 60)
        self.assertEqual(mb.read_config()["pending"], pending)
        self.assertEqual(self.calls("gh", "pr", "view"), [])
        self.fake.failures.clear()
        self.invoke(at=T0 + 120)
        self.assertNotIn("pending", mb.read_config())
        self.assertEqual(len(self.calls("gh", "api", "-X", "DELETE")), 2)

    def test_recovery_missing_branch_is_success(self):
        for error in ("HTTP 404", "Reference does not exist", "Not Found"):
            with self.subTest(error=error):
                self.make_pending(state="creating", rollupPr=None)
                self.fake.failures[("gh", "api", "-X", "DELETE")] = self.fake.result((), stderr=error, code=1)
                self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
                self.invoke()
                self.assertNotIn("pending", mb.read_config())
                self.assertNotIn("!!! delete", self.out)

    def test_recovery_lookup_error_holds_without_delete_or_state_write(self):
        self.make_pending(state="creating", rollupPr=None)
        self.fake.failures[("gh", "pr", "list")] = None
        before = (self.state / "merge-batch.json").read_bytes()
        self.invoke("--now")
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
        self.assertEqual(self.calls("gh", "api"), [])
        self.assertEqual(self.calls("gh", "pr", "view"), [])

    def test_failed_push_uses_creation_recovery(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)

        def fail():
            raise RuntimeError("push response lost")

        self.fake.push_hook = fail
        self.invoke()
        self.assertIn("push response lost", self.out)
        self.assertEqual(len(self.calls("gh", "api", "-X", "DELETE")), 1)
        self.assertNotIn("pending", mb.read_config())

    def test_pr_create_error_with_existing_pr_adopts_instead_of_deleting(self):
        self.due()
        self.fake.add(1)
        self.fake.add(2)

        def create_before_lost_response():
            self.fake.add(100, labels=[], headRefName=self.fake.branch, headRefOid=self.fake.tip)

        self.fake.push_hook = create_before_lost_response
        self.fake.failures[("gh", "pr", "create")] = None
        self.invoke()
        self.assertEqual(mb.read_config()["pending"]["rollupPr"], 100)
        self.assertEqual(mb.read_config()["pending"]["state"], "open")
        self.assertEqual(self.calls("gh", "api", "-X", "DELETE"), [])

    def test_creating_dry_run_and_status_are_read_only(self):
        pending = self.make_pending(state="creating", rollupPr=None)
        self.config(**dict(mb.read_config(), pending={k: v for k, v in pending.items() if k != "rollupPr"}))
        before = (self.state / "merge-batch.json").read_bytes()
        with patch.object(mb, "write_config", side_effect=AssertionError("read-only wrote")):
            self.invoke("--dry-run", "--now")
            self.assertIn(f"dry-run: would recover creating rollup {pending['rollupBranch']}", self.out)
            self.assertIn("pending rollup blocks", self.out)
            self.assertEqual(self.fake.calls, [])
            self.invoke("--status")
            self.assertIn(f"pending rollup creating on {pending['rollupBranch']}", self.out)
        self.assert_only_reads()
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
        self.assertFalse((self.state / "merge-batch.lock").exists())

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

    def test_pending_merge_consumes_slot_even_when_forced(self):
        for args in ((), ("--now",)):
            with self.subTest(args=args):
                self.fake.calls.clear()
                self.fake.add(1)
                self.fake.add(2)
                self.make_pending()
                self.fake.add(3)
                self.invoke(*args, at=T0 + 60)
                self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["100"])
                self.assertEqual(self.calls("gh", "pr", "list"), [])
                self.assertEqual(mb.read_config()["lastSlotAt"], mb.iso(T0 + 60))
                self.assertIn("consumed slot", self.out)
                self.assert_labeled(3)
                self.invoke(at=T0 + 120)
                self.assertEqual(self.fake.prs[3]["state"], "OPEN")
                self.invoke(at=T0 + 900)
                self.assertEqual(self.fake.prs[3]["state"], "MERGED")

    def test_dry_run_pending_merge_consumes_preview_even_when_forced(self):
        for args in (("--dry-run",), ("--dry-run", "--now")):
            with self.subTest(args=args):
                self.fake.calls.clear()
                self.make_pending()
                self.fake.add(3)
                before = (self.state / "merge-batch.json").read_bytes()
                with patch.object(mb, "write_config", side_effect=AssertionError("dry-run wrote")):
                    self.invoke(*args)
                self.assertIn("slot consumed; new PRs wait", self.out)
                self.assertNotIn("would directly merge", self.out)
                self.assertEqual(self.calls("gh", "pr", "list"), [])
                self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
                self.assert_only_reads()

    def test_hand_merged_rollup_still_allows_due_slot(self):
        self.make_pending()
        self.fake.prs[100]["state"] = "MERGED"
        self.fake.add(3)
        self.invoke()
        self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["3"])
        self.assertNotIn("pending", mb.read_config())

    def test_pending_member_must_still_qualify(self):
        cases = (("isDraft", True, "is draft"), ("baseRefName", "dev", "base is not main"),
                 ("reviewDecision", "CHANGES_REQUESTED", "CHANGES_REQUESTED"),
                 ("labels", [], "lost merge-queued label"), ("state", "CLOSED", "CLOSED"),
                 ("state", "UNKNOWN", "UNKNOWN"), ("headRefOid", "new-head", "head moved"))
        for field, value, reason in cases:
            with self.subTest(field=field, value=value):
                self.fake.calls.clear()
                self.fake.add(1)
                self.make_pending()
                self.fake.prs[1][field] = value
                cfg = mb.read_config()
                with contextlib.redirect_stdout(io.StringIO()):
                    mb.process_pending(cfg, T0)
                self.assertEqual(self.calls("gh", "pr", "merge"), [])
                self.assertEqual(len(self.fake.prs[100]["comments"]), 1)
                self.assertIn("member #1", self.fake.prs[100]["comments"][0])
                self.assertIn(reason, self.fake.prs[100]["comments"][0])
                self.assertEqual(self.fake.prs[100]["state"], "CLOSED")
                self.assertTrue(self.calls("gh", "api", "-X", "DELETE"))
                self.assertEqual(self.calls("gh", "pr", "edit"), [])
                self.assert_labeled(2)
                self.assertNotIn("pending", mb.read_config())

    def test_merged_member_only_needs_saved_head(self):
        self.make_pending()
        self.fake.prs[1].update(state="MERGED", isDraft=True, baseRefName="dev",
                                reviewDecision="CHANGES_REQUESTED", labels=[])
        self.invoke()
        self.assertEqual([c[3] for c in self.calls("gh", "pr", "merge")], ["100"])
        self.assertNotIn("pending", mb.read_config())

    def test_merged_member_with_moved_head_rejects(self):
        self.make_pending()
        self.fake.prs[1].update(state="MERGED", headRefOid="moved")
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertIn("member #1 head moved", self.fake.prs[100]["comments"][0])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])

    def test_transient_pending_member_view_holds_without_writes(self):
        self.make_pending()
        before = (self.state / "merge-batch.json").read_bytes()
        self.fake.failures[("gh", "pr", "view", "2")] = None
        self.invoke()
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
        self.assert_only_reads()

    def test_open_rollup_with_non_main_base_rejects_before_merge(self):
        self.make_pending()
        self.fake.prs[100]["baseRefName"] = "dev"
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertIn("rollup base is not main", self.fake.prs[100]["comments"][0])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assert_labeled(1)
        self.assert_labeled(2)

    def test_both_merge_paths_verify_delivery_before_member_changes(self):
        for hand_merged in (False, True):
            with self.subTest(hand_merged=hand_merged):
                self.fake.calls.clear()
                self.fake.add(1)
                self.fake.add(2)
                self.make_pending()
                if hand_merged:
                    self.fake.prs[100]["state"] = "MERGED"
                self.fake.compare_statuses = {"sha1": "behind", "sha2": "identical"}
                self.invoke()
                calls = [cmd for cmd, _ in self.fake.calls]
                compares = [("gh", "api", f"repos/{mb.REPO}/compare/main...{sha}", "--jq", ".status")
                            for sha in ("sha1", "sha2")]
                for cmd in compares:
                    self.assertIn(cmd, calls)
                member_writes = [i for i, cmd in enumerate(calls)
                                 if cmd[:3] in (("gh", "pr", "edit"), ("gh", "pr", "close"))]
                self.assertGreater(min(member_writes), max(calls.index(cmd) for cmd in compares))
                self.assert_labeled(1, False)
                self.assertNotIn("pending", mb.read_config())

    def test_undelivered_rollup_clears_pending_and_leaves_members_untouched(self):
        for hand_merged, field, value in ((True, "baseRefName", "dev"),
                                          (True, "compare", "ahead"), (True, "compare", "diverged"),
                                          (False, "compare", "ahead")):
            with self.subTest(hand_merged=hand_merged, field=field, value=value):
                self.fake.calls.clear()
                self.fake.compare_statuses.clear()
                self.fake.add(1)
                self.fake.add(2)
                self.make_pending()
                if hand_merged:
                    self.fake.prs[100]["state"] = "MERGED"
                if field == "compare":
                    self.fake.compare_statuses["sha2"] = value
                else:
                    self.fake.prs[100][field] = value
                self.invoke()
                self.assertEqual(self.out.count("!!!"), 1)
                self.assertIn("rare merged-rollup case", self.out)
                self.assertEqual(len(self.calls("gh", "pr", "comment")), 1)
                self.assertIn("not delivered", self.fake.prs[100]["comments"][0])
                self.assertEqual(self.calls("gh", "pr", "close"), [])
                self.assertEqual(self.calls("gh", "pr", "edit"), [])
                self.assertEqual(self.calls("gh", "api", "-X", "DELETE"), [])
                self.assert_labeled(1)
                self.assert_labeled(2)
                self.assertNotIn("pending", mb.read_config())

    def test_compare_errors_hold_all_reconciliation_until_retry(self):
        for hand_merged in (False, True):
            for failure in (None, self.fake.result((), stderr="network error", code=1)):
                with self.subTest(hand_merged=hand_merged, failure=failure):
                    self.fake.calls.clear()
                    self.fake.add(1)
                    self.fake.add(2)
                    self.make_pending()
                    if hand_merged:
                        self.fake.prs[100]["state"] = "MERGED"
                    self.fake.failures[("gh", "api", f"repos/{mb.REPO}/compare/main...sha2")] = failure
                    self.invoke(at=T0)
                    self.assertIn("pending", mb.read_config())
                    self.assertEqual(self.calls("gh", "pr", "edit"), [])
                    self.assertEqual(self.calls("gh", "pr", "close"), [])
                    self.assertEqual(self.calls("gh", "pr", "comment"), [])
                    self.assert_labeled(1)
                    self.assert_labeled(2)
                    if not hand_merged:
                        self.assertEqual(mb.read_config()["lastSlotAt"], mb.iso(T0))
                    self.fake.failures.clear()
                    self.invoke(at=T0 + 60)
                    self.assertNotIn("pending", mb.read_config())

    def test_newer_marker_wins_reconciliation_even_if_head_still_matches(self):
        for head in ("sha1", "new-head"):
            for dry in (False, True):
                with self.subTest(head=head, dry=dry):
                    self.fake.calls.clear()
                    self.fake.add(1)
                    self.fake.add(2)
                    self.make_pending()
                    self.fake.prs[100]["state"] = "MERGED"
                    self.fake.prs[1].update(headRefOid=head, body=mb.with_marker("Details", "new-head", T0))
                    self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
                    if dry:
                        with patch.object(mb, "write_config", side_effect=AssertionError("dry-run wrote")), \
                                contextlib.redirect_stdout(io.StringIO()):
                            mb.process_pending(mb.read_config(), T0, dry=True)
                    else:
                        self.invoke()
                        self.assertEqual(self.out.count("newer enqueue generation wins"), 1)
                    self.assert_labeled(1)
                    self.assertEqual(self.fake.prs[1]["state"], "OPEN")
                    self.assertEqual(self.fake.prs[1]["comments"], [])
                    self.assertEqual(self.calls("gh", "pr", "edit", "1"), [])
                    self.assertEqual(self.calls("gh", "pr", "close", "1"), [])

    def test_moved_head_with_old_or_absent_marker_requires_reenqueue(self):
        for body in ("No marker", mb.with_marker("Details", "sha1", T0 - 900)):
            with self.subTest(body=body):
                self.fake.add(1)
                self.make_pending()
                self.fake.prs[100]["state"] = "MERGED"
                self.fake.prs[1].update(headRefOid="new-head", body=body)
                self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
                self.invoke()
                self.assert_labeled(1, False)
                self.assertEqual(self.fake.prs[1]["state"], "OPEN")
                self.assertEqual(len(self.fake.prs[1]["comments"]), 1)
                self.assertIn("new commits", self.fake.prs[1]["comments"][0])

    def test_newer_generation_logs_once_across_reconciliation_retries(self):
        self.make_pending()
        self.fake.prs[100]["state"] = "MERGED"
        self.fake.prs[1]["body"] = mb.with_marker("Details", "new-head", T0)
        self.fake.failures[("gh", "pr", "view", "2")] = None
        self.config(**dict(mb.read_config(), lastSlotAt=mb.iso(T0)))
        self.invoke()
        self.assertEqual(self.out.count("newer enqueue generation wins"), 1)
        self.assertIn("pending", mb.read_config())
        self.fake.failures.clear()
        self.invoke(at=T0 + 60)
        self.assertNotIn("newer enqueue generation wins", self.out)
        self.assertNotIn("pending", mb.read_config())
        self.assert_labeled(1)
        self.assertEqual(self.fake.prs[1]["comments"], [])
        self.assertEqual(self.calls("gh", "pr", "edit", "1"), [])
        self.assertEqual(self.calls("gh", "pr", "close", "1"), [])

    def test_dry_run_undelivered_rollup_only_reports(self):
        self.make_pending()
        self.fake.prs[100]["state"] = "MERGED"
        self.fake.compare_statuses["sha1"] = "diverged"
        before = (self.state / "merge-batch.json").read_bytes()
        with patch.object(mb, "write_config", side_effect=AssertionError("dry-run wrote")):
            self.invoke("--dry-run")
        self.assertIn("dry-run: would report", self.out)
        self.assertEqual((self.state / "merge-batch.json").read_bytes(), before)
        self.assert_only_reads()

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
        self.fake.prs[100]["checks"] = [{"bucket": "pending", "name": "ci"}]
        self.invoke("--dry-run")
        self.assertIn("dry-run: slot due", self.out)
        self.assertIn("pending rollup blocks a new slot", self.out)
        self.assertEqual(self.calls("gh", "pr", "list"), [])
        self.assert_only_reads()
        self.assertIn("hold rollup #100: checks pending", self.out)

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
        self.fake.prs[100]["checks"] = [{"bucket": "pending", "name": "ci"}]
        self.fake.calls.clear()
        self.invoke("--now")
        self.assertEqual(self.calls("gh", "pr", "list"), [])
        self.assertEqual(self.calls("gh", "pr", "merge"), [])
        self.assertIn("hold rollup #100: checks pending", self.out)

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

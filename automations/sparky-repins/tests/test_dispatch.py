"""sparky-repins dispatch with temporary state and fixture gh/superset calls."""

from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("dispatch", Path(__file__).resolve().parents[1] / "dispatch.py")
dispatch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dispatch)

HOST = "5f5aff3dec6113da62545abf567f8d10"


def pr(number, head="a" * 40, body="", labels=(), branch="folio-platform-repin"):
    return {"number": number, "url": f"https://github.com/Concentro-Inc/woodrow/pull/{number}",
            "headRefName": branch, "headRefOid": head, "body": body,
            "labels": [{"name": n} for n in labels]}


def ok(data):
    return subprocess.CompletedProcess([], 0, json.dumps(data), "")


class FakeCli:
    """Answers gh/superset calls; records every command."""

    def __init__(self, prs, online="yes"):
        self.prs, self.online, self.calls = prs, online, []

    def __call__(self, *cmd):
        self.calls.append(cmd)
        if cmd[:3] == ("gh", "pr", "list"):
            repo = cmd[cmd.index("--repo") + 1].split("/")[1]
            return ok(self.prs.get(repo, []))
        if cmd[:3] == ("superset", "hosts", "list"):
            return ok([{"id": HOST, "name": "jake2", "online": self.online}])
        if cmd[:3] == ("superset", "projects", "list"):
            return ok([{"id": "proj-woodrow", "name": "woodrow"}])
        if cmd[:3] == ("superset", "workspaces", "create"):
            return ok({"workspace": {"id": "ws-1", "projectId": "proj-woodrow"}, "alreadyExists": True})
        if cmd[:3] == ("superset", "agents", "create"):
            return ok({"ok": True, "sessionId": "sess-1"})
        raise AssertionError(f"unexpected command {cmd}")

    def commands(self, *prefix):
        return [c for c in self.calls if c[:len(prefix)] == prefix]


class DispatchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = mock.patch.object(dispatch, "STATE", Path(temp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out = io.StringIO()
        capture = redirect_stdout(self.out)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def go(self, cli, *args):
        with mock.patch.object(dispatch, "run", cli):
            return dispatch.main(["--force", *args])

    def test_dispatches_a_new_sparky_pr_once_per_head(self):
        cli = FakeCli({"woodrow": [pr(2183)]})
        self.assertEqual(self.go(cli), 0)
        agents = cli.commands("superset", "agents", "create")
        self.assertEqual(len(agents), 1)
        prompt = agents[0][agents[0].index("--prompt") + 1]
        self.assertTrue(prompt.startswith("/post-pr 2183\n"))
        self.assertIn("never become the bundle", prompt)
        create = cli.commands("superset", "workspaces", "create")[0]
        self.assertEqual(create[create.index("--branch") + 1], "folio-platform-repin")
        self.assertEqual(create[create.index("--host") + 1], HOST)

        self.assertEqual(self.go(cli), 0)
        self.assertEqual(len(cli.commands("superset", "agents", "create")), 1)
        self.assertIn("already dispatched", self.out.getvalue())

    def test_a_force_reset_head_is_dispatched_again(self):
        self.go(FakeCli({"woodrow": [pr(2183, head="a" * 40)]}))
        cli = FakeCli({"woodrow": [pr(2183, head="b" * 40)]})
        self.go(cli)
        self.assertEqual(len(cli.commands("superset", "agents", "create")), 1)

    def test_skips_queued_posted_merge_queued_and_other_branches(self):
        cli = FakeCli({"woodrow": [
            pr(1, body="x\n\n<!-- pr-review-queued -->\n"),
            pr(2, body="x\n\n---\n📣 **Posted to Slack**"),
            pr(3, labels=["merge-queued"]),
            pr(4, branch="dependabot/x"),
        ]})
        self.assertEqual(self.go(cli), 0)
        self.assertEqual(cli.commands("superset"), [])
        self.assertIn("nothing due", self.out.getvalue())

    def test_dry_run_writes_nothing(self):
        cli = FakeCli({"woodrow": [pr(2183)]})
        self.go(cli, "--dry-run")
        self.assertEqual(cli.commands("superset"), [])
        self.assertFalse((dispatch.STATE / "dispatched.json").exists())
        self.assertIn("DRY would dispatch", self.out.getvalue())

    def test_offline_host_leaves_the_pr_due(self):
        cli = FakeCli({"woodrow": [pr(2183)]}, online="no")
        self.assertEqual(self.go(cli), 0)
        self.assertEqual(cli.commands("superset", "agents", "create"), [])
        self.assertFalse((dispatch.STATE / "dispatched.json").exists())

    def test_weekend_runs_nothing_without_force(self):
        cli = FakeCli({"woodrow": [pr(2183)]})

        class Saturday(dispatch.datetime.date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 19)

        with mock.patch.object(dispatch.datetime, "date", Saturday), mock.patch.object(dispatch, "run", cli):
            self.assertEqual(dispatch.main([]), 0)
        self.assertEqual(cli.calls, [])


if __name__ == "__main__":
    unittest.main()

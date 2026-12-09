#!/usr/bin/env python3

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "same_ticket.py"

# Every run is offline: HOME has no denylist, no Linear key is set, and the only
# `linear` on PATH is this fake. It prints $FAKE_LINEAR_OUT when set and fails
# (exit 4, "not authenticated") otherwise.
SANDBOX = tempfile.TemporaryDirectory()
FAKE_BIN = Path(SANDBOX.name) / "bin"
FAKE_BIN.mkdir()
(FAKE_BIN / "linear").write_text(
    '#!/bin/sh\n'
    'echo "$@" >> "${FAKE_LINEAR_LOG:-/dev/null}"\n'
    '[ -n "$FAKE_LINEAR_OUT" ] && exec cat "$FAKE_LINEAR_OUT"\n'
    'printf "%b\\n" "${FAKE_LINEAR_ERR:-not authenticated}" >&2; exit 4\n'
)
(FAKE_BIN / "linear").chmod(0o755)


def sandbox_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LINEAR_", "FAKE_LINEAR_"))}
    env["HOME"] = SANDBOX.name
    env["PATH"] = f"{FAKE_BIN}:/usr/bin:/bin"
    env.update(extra)
    return env


def run(*args, cwd=None, env=None):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args], text=True, capture_output=True, cwd=cwd,
        env=env or sandbox_env(),
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def pr(number, title, head, decision="REVIEW_REQUIRED"):
    return {"number": number, "title": title, "headRefName": head,
            "reviewDecision": decision, "isDraft": False}


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def decide(self, prs, *extra, repo="Concentro-Inc/woodrow", ticket="CON-4451", branch="jake/new"):
        path = self.dir / "prs.json"
        path.write_text(json.dumps(prs))
        args = ["decide", "--repo", repo, "--default", "main", "--ticket", ticket,
                "--branch", branch, "--prs-json", str(path), *extra]
        if "--no-fetch" not in extra:
            args.append("--skip-ancestry")
        return json.loads(run(*args, cwd=self.dir))

    def test_stacks_onto_unapproved_same_ticket_pr(self):
        out = self.decide([pr(1972, "Recordings: speakers (CON-4451)", "jake/recordings-speakers")])
        self.assertEqual(out["decision"], "stack")
        self.assertEqual(out["base"], "jake/recordings-speakers")
        self.assertEqual(out["base_line"], "Base: stacked onto #1972 (same CON-4451, not yet approved)")

    def test_approved_match_stays_on_main(self):
        out = self.decide([pr(1969, "Update kb (CON-4461)", "con-4461-kb", "APPROVED")], ticket="CON-4461")
        self.assertEqual(out["decision"], "main")
        self.assertEqual(out["base"], "main")
        self.assertEqual(out["base_line"], "Base: main (#1969 already approved)")

    def test_prefix_ticket_does_not_match(self):
        out = self.decide([pr(10, "Something (CON-441)", "b")], ticket="CON-44")
        self.assertEqual(out["decision"], "none")

    def test_own_branch_is_ignored(self):
        out = self.decide([pr(10, "Mine (CON-4451)", "jake/new")])
        self.assertEqual(out["decision"], "none")

    def test_prefers_lowest_unapproved(self):
        out = self.decide([
            pr(30, "Later (CON-4451)", "c"),
            pr(10, "Approved (CON-4451)", "a", "APPROVED"),
            pr(20, "Open (CON-4451)", "b"),
        ])
        self.assertEqual((out["decision"], out["pr"]), ("stack", 20))

    def test_out_of_scope_repos(self):
        for repo in ("jnelken/ai-tools", "Concentro-Inc/internal-tools"):
            out = self.decide([pr(1, "X (CON-4451)", "a")], repo=repo)
            self.assertEqual(out["decision"], "none", repo)

    def test_ancestry_gate(self):
        repo = self.dir / "repo"
        origin = self.dir / "origin.git"
        git(self.dir, "init", "-q", "--bare", str(origin))
        git(self.dir, "init", "-q", "-b", "main", str(repo))
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "t")
        git(repo, "remote", "add", "origin", str(origin))

        def commit(name):
            (repo / name).write_text(name)
            git(repo, "add", name)
            git(repo, "commit", "-q", "-m", name)

        commit("base")
        git(repo, "checkout", "-q", "-b", "parent")
        commit("parent-work")
        git(repo, "push", "-q", "origin", "parent")
        git(repo, "checkout", "-q", "main")
        commit("unrelated-main")
        git(repo, "push", "-q", "origin", "main")

        prs = [pr(5, "Parent (CON-4451)", "parent")]

        # Follow-up cut from the parent branch: stacks.
        git(repo, "checkout", "-q", "-b", "from-parent", "origin/parent")
        commit("follow-up-a")
        path = self.dir / "prs.json"
        path.write_text(json.dumps(prs))
        base = ["decide", "--repo", "Concentro-Inc/woodrow", "--default", "main",
                "--ticket", "CON-4451", "--prs-json", str(path)]
        out = json.loads(run(*base, "--branch", "from-parent", cwd=repo))
        self.assertEqual(out["decision"], "stack")

        # Follow-up cut from a main the parent lacks: falls back.
        git(repo, "checkout", "-q", "-b", "from-main", "origin/main")
        commit("follow-up-b")
        out = json.loads(run(*base, "--branch", "from-main", cwd=repo))
        self.assertEqual(out["decision"], "main")
        self.assertEqual(
            out["base_line"],
            "Base: main (could not stack onto #5: branch is cut from a newer main than #5)",
        )


TIPS = {"id": "proj-tips", "name": "In-app Folio tips"}
UMBRELLA = {"id": "proj-kf", "name": "Knowledge Foundation"}
EVERGREEN = {"id": "proj-pe", "name": "Platform Engineering", "status": {"name": "Maintenance"}}


def issue(project=None, parent=None, blocks=(), blocked_by=(), related=()):
    """A Linear issue node as the batched query returns it."""
    return {
        "project": project,
        "parent": {"identifier": parent} if parent else None,
        "relations": {"nodes": [{"type": "blocks", "relatedIssue": {"identifier": i}} for i in blocks]
                      + [{"type": "related", "relatedIssue": {"identifier": i}} for i in related]},
        "inverseRelations": {"nodes": [{"type": "blocks", "issue": {"identifier": i}} for i in blocked_by]},
    }


class ProjectTests(unittest.TestCase):
    """Fall back to a related ticket, then the Linear project, when no other PR carries the ticket."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.log = self.dir / "linear.log"

    def tearDown(self):
        self.temp.cleanup()

    def decide(self, prs, projects=None, denylist=None, ticket="CON-4373", tiers="ticket,related,project"):
        """projects: ticket -> project dict, None, or a full issue(); omitted, Linear fails."""
        (self.dir / "prs.json").write_text(json.dumps(prs))
        env = {"FAKE_LINEAR_LOG": str(self.log)}
        if projects is not None:
            nodes = [{"identifier": t, **(p if p and "relations" in p else issue(p))}
                     for t, p in projects.items()]
            (self.dir / "linear.json").write_text(json.dumps({"data": {"issues": {"nodes": nodes}}}))
            env["FAKE_LINEAR_OUT"] = str(self.dir / "linear.json")
        args = ["decide", "--repo", "Concentro-Inc/woodrow", "--default", "main",
                "--ticket", ticket, "--branch", "jake/new", "--prs-json", str(self.dir / "prs.json"),
                "--skip-ancestry", "--tiers", tiers]
        if denylist is not None:
            (self.dir / "stack.json").write_text(json.dumps({"projectDenylist": denylist}))
            args += ["--config", str(self.dir / "stack.json")]
        return json.loads(run(*args, cwd=self.dir, env=sandbox_env(**env)))

    def linear_calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_stacks_onto_same_project_pr(self):
        out = self.decide(
            [pr(1964, "Tip registry (CON-4372)", "jake/tips-registry"),
             pr(1950, "Unrelated (CON-4000)", "jake/other")],
            {"CON-4373": TIPS, "CON-4372": TIPS, "CON-4000": None},
        )
        self.assertEqual((out["decision"], out["pr"], out["base"]), ("stack", 1964, "jake/tips-registry"))
        self.assertEqual(out["match"], "project")
        self.assertEqual(out["base_line"],
                         'Base: stacked onto #1964 (same project "In-app Folio tips", not yet approved)')
        self.assertIsNone(out["note"])
        calls = self.linear_calls()
        self.assertEqual(len(calls), 1, "one batched lookup")
        self.assertIn("--workspace concentro", calls[0])
        self.assertIn("[4000, 4372, 4373]", calls[0])

    def test_default_tier_never_stacks_on_project_pr(self):
        out = self.decide(
            [pr(1964, "Other (CON-4372)", "jake/a")],
            {"CON-4373": {"id": "p1", "name": "Tips", "status": "Started"},
             "CON-4372": {"id": "p1", "name": "Tips", "status": "Started"}},
            tiers="ticket",
        )
        self.assertEqual(out["decision"], "none")
        self.assertEqual(out["base"], "main")
        self.assertEqual(self.linear_calls(), [])

    def test_same_ticket_wins_over_same_project(self):
        out = self.decide(
            [pr(1960, "Same project (CON-4372)", "jake/a"),
             pr(1967, "Same ticket (CON-4373)", "jake/b")],
            {"CON-4373": TIPS, "CON-4372": TIPS},
        )
        self.assertEqual((out["decision"], out["pr"], out["match"]), ("stack", 1967, "ticket"))
        self.assertEqual(self.linear_calls(), [], "no Linear call when the ticket matches")

    def test_approved_same_project_parent_is_skipped(self):
        out = self.decide(
            [pr(1964, "Approved (CON-4372)", "jake/a", "APPROVED"),
             pr(1966, "Open (CON-4374)", "jake/b")],
            {"CON-4373": TIPS, "CON-4372": TIPS, "CON-4374": TIPS},
        )
        self.assertEqual((out["decision"], out["pr"]), ("stack", 1966))

    def test_all_same_project_approved_stays_on_main(self):
        out = self.decide([pr(1964, "Approved (CON-4372)", "jake/a", "APPROVED")],
                          {"CON-4373": TIPS, "CON-4372": TIPS})
        self.assertEqual(out["decision"], "main")
        self.assertEqual(out["base_line"],
                         'Base: main (#1964 same project "In-app Folio tips", already approved)')

    def test_ticket_without_project_never_project_stacks(self):
        out = self.decide([pr(1964, "Other (CON-4372)", "jake/a")],
                          {"CON-4373": None, "CON-4372": None})
        self.assertEqual(out["decision"], "none")
        self.assertIn("has no project", out["reason"])
        self.assertIsNone(out["base_line"])

    def test_denylisted_project_by_name_or_id(self):
        prs = [pr(1636, "Task views (CON-4223)", "jake/tasks")]
        projects = {"CON-4373": UMBRELLA, "CON-4223": UMBRELLA}
        for entry in ("knowledge foundation", "proj-kf"):
            out = self.decide(prs, projects, denylist=[entry])
            self.assertEqual(out["decision"], "none", entry)
            self.assertIn("denylisted", out["reason"])
        self.assertEqual(self.decide(prs, projects, denylist=["Other"])["decision"], "stack")

    def test_linear_failure_falls_back_with_a_note(self):
        out = self.decide([pr(1964, "Tips (CON-4372)", "jake/a")])
        self.assertEqual(out["decision"], "none")
        self.assertIsNone(out["base_line"])
        self.assertTrue(out["note"].startswith(
            "Related-ticket and project stacking skipped: linear api exited 4"))

    def run_new(self, **env):
        (self.dir / "prs.json").write_text(json.dumps([pr(1964, "Tips (CON-4372)", "jake/a")]))
        return json.loads(run("decide", "--repo", "Concentro-Inc/woodrow", "--default", "main",
                              "--ticket", "CON-4373", "--branch", "jake/new", "--skip-ancestry",
                              "--prs-json", str(self.dir / "prs.json"), "--tiers", "ticket,related,project", cwd=self.dir,
                              env=sandbox_env(**env)))

    def test_note_is_one_line(self):
        out = self.run_new(FAKE_LINEAR_ERR="first\\nsecond")
        self.assertEqual(out["note"],
                         "Related-ticket and project stacking skipped: linear api exited 4: first second")

    def test_cli_failure_falls_through_to_the_api_key(self):
        # A dead proxy makes the HTTPS attempt fail fast; the reported error must be
        # that attempt's, not the CLI's.
        out = self.run_new(LINEAR_API_KEY="bogus", https_proxy="http://127.0.0.1:9",
                           HTTPS_PROXY="http://127.0.0.1:9")
        self.assertEqual(out["decision"], "none")
        self.assertTrue(out["note"].startswith("Related-ticket and project stacking skipped:"))
        self.assertNotIn("linear api exited", out["note"])

    def test_maintenance_project_never_stacks(self):
        out = self.decide([pr(1950, "Infra (CON-4000)", "jake/infra")],
                          {"CON-4373": EVERGREEN, "CON-4000": EVERGREEN})
        self.assertEqual(out["decision"], "none")
        self.assertIn("is in Maintenance", out["reason"])
        started = dict(EVERGREEN, status={"name": "In Progress"})
        self.assertEqual(self.decide([pr(1950, "Infra (CON-4000)", "jake/infra")],
                                     {"CON-4373": started, "CON-4000": started})["decision"], "stack")

    # Related tickets: same parent, parent and sub-issue, blocks / blocked by.

    def test_sibling_sub_issues_stack(self):
        out = self.decide([pr(1964, "Tip registry (CON-4372)", "jake/tips")],
                          {"CON-4373": issue(parent="CON-4165"), "CON-4372": issue(parent="CON-4165")})
        self.assertEqual((out["decision"], out["pr"], out["match"]), ("stack", 1964, "related"))
        self.assertEqual(out["base_line"],
                         "Base: stacked onto #1964 (related: parent CON-4165, not yet approved)")

    def test_parent_and_its_sub_issue_stack_both_ways(self):
        out = self.decide([pr(1900, "Framework (CON-4165)", "jake/framework")],
                          {"CON-4373": issue(parent="CON-4165"), "CON-4165": issue()})
        self.assertEqual(out["base_line"],
                         "Base: stacked onto #1900 (related: parent CON-4165, not yet approved)")
        out = self.decide([pr(1964, "Child (CON-4372)", "jake/child")],
                          {"CON-4373": issue(), "CON-4372": issue(parent="CON-4373")})
        self.assertEqual(out["base_line"],
                         "Base: stacked onto #1964 (related: parent CON-4373, not yet approved)")

    def test_blocks_stacks(self):
        out = self.decide([pr(1964, "Next (CON-4372)", "jake/next")],
                          {"CON-4373": issue(blocks=["CON-4372"]), "CON-4372": issue()})
        self.assertEqual(out["base_line"],
                         "Base: stacked onto #1964 (related: blocks CON-4372, not yet approved)")

    def test_blocked_by_stacks(self):
        out = self.decide([pr(1964, "Prereq (CON-4372)", "jake/prereq")],
                          {"CON-4373": issue(blocked_by=["CON-4372"]), "CON-4372": issue()})
        self.assertEqual(out["base_line"],
                         "Base: stacked onto #1964 (related: blocked by CON-4372, not yet approved)")

    def test_plain_related_link_does_not_stack(self):
        out = self.decide([pr(1964, "Tips (CON-4372)", "jake/a")],
                          {"CON-4373": issue(related=["CON-4372"]), "CON-4372": issue()})
        self.assertEqual(out["decision"], "none")

    def test_precedence_ticket_then_related_then_project(self):
        prs = [pr(1950, "Same project (CON-4000)", "jake/p"),
               pr(1960, "Sibling (CON-4372)", "jake/r"),
               pr(1967, "Same ticket (CON-4373)", "jake/t")]
        projects = {"CON-4373": issue(TIPS, parent="CON-4165"),
                    "CON-4372": issue(parent="CON-4165"), "CON-4000": issue(TIPS)}
        self.assertEqual(self.decide(prs, projects)["pr"], 1967)
        out = self.decide(prs[:2], projects)
        self.assertEqual((out["pr"], out["match"]), (1960, "related"))
        out = self.decide(prs[:1], projects)
        self.assertEqual((out["pr"], out["match"]), (1950, "project"))

    def test_approved_related_parent_settles_on_main(self):
        out = self.decide(
            [pr(1950, "Same project (CON-4000)", "jake/p"),
             pr(1964, "Sibling (CON-4372)", "jake/r", "APPROVED")],
            {"CON-4373": issue(TIPS, parent="CON-4165"), "CON-4372": issue(parent="CON-4165"),
             "CON-4000": issue(TIPS)},
        )
        self.assertEqual(out["decision"], "main")
        self.assertEqual(out["base_line"], "Base: main (#1964 related: parent CON-4165, already approved)")

    def test_ticket_missing_from_linear_is_a_failure_not_no_project(self):
        out = self.decide([pr(1964, "Tips (CON-4372)", "jake/a")], {"CON-4372": TIPS})
        self.assertEqual(out["decision"], "none")
        self.assertIn("did not return CON-4373", out["note"])

    def test_no_ticketed_prs_skips_linear(self):
        out = self.decide([pr(1283, "[HOLD] Family tree", "jake/tree")])
        self.assertEqual(out["decision"], "none")
        self.assertIsNone(out["note"])
        self.assertEqual(self.linear_calls(), [])


BODY = """## Summary
Did a thing.

## Changes
- One
- Two

## Validation
- [ ] Check it



---
📣 **Posted to Slack**
"""


class NoteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.file = Path(self.temp.name) / "body.md"

    def tearDown(self):
        self.temp.cleanup()

    def note(self, body, number, title):
        self.file.write_text(body)
        run("note", "--body-file", str(self.file), "--pr", str(number), "--title", title)
        return self.file.read_text()

    def test_inserts_after_changes_and_keeps_rest(self):
        out = self.note(BODY, 1980, "Follow-up (CON-1)")
        self.assertIn(
            "- Two\n\n## Stacked follow-ups\nThis PR grew after it was first opened:\n"
            "- #1980: Follow-up (CON-1), merges into this PR after its own review\n\n## Validation",
            out,
        )
        self.assertTrue(out.endswith("- [ ] Check it\n\n\n\n---\n📣 **Posted to Slack**\n"))

    def test_idempotent_and_appends_second(self):
        once = self.note(BODY, 1980, "Follow-up (CON-1)")
        self.assertEqual(self.note(once, 1980, "Follow-up (CON-1)"), once)
        twice = self.note(once, 1981, "Another (CON-1)")
        self.assertIn("after its own review\n- #1981: Another (CON-1), merges", twice)
        self.assertEqual(twice.count("## Stacked follow-ups"), 1)

    def test_no_changes_section_goes_before_badge(self):
        body = "## Summary\nX\n\n---\n📣 **Posted to Slack**\n"
        out = self.note(body, 7, "T")
        self.assertTrue(out.startswith("## Summary\nX\n\n## Stacked follow-ups\n"))
        self.assertTrue(out.endswith("own review\n\n---\n📣 **Posted to Slack**\n"))

    def test_plain_body_appends(self):
        out = self.note("Just text", 7, "T")
        self.assertEqual(
            out,
            "Just text\n\n## Stacked follow-ups\nThis PR grew after it was first opened:\n"
            "- #7: T, merges into this PR after its own review\n",
        )


if __name__ == "__main__":
    unittest.main()

"""Tests for lib/qa_gate.py: fence parsing, the fallback review, and fail-closed handling.

Runs with: python3 -m unittest automations/advance-roadmap/tests/test_qa_gate.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import qa_gate  # noqa: E402


def fence(obj) -> str:
    return "```CODE_REVIEW_VERDICT_JSON\n" + (obj if isinstance(obj, str) else json.dumps(obj)) + "\n```"


CLEAN = fence({"findings": []})
ONE = fence({"findings": [{"file": "calc.py", "line": 3, "severity": "important", "summary": "off by one"}]})


class ParseVerdictTest(unittest.TestCase):
    def test_empty_findings_is_pass(self):
        r = qa_gate.parse_review_verdict("Review done.\n\n" + CLEAN)
        self.assertEqual(r["status"], "pass")
        self.assertEqual(r["findings"], [])

    def test_any_finding_is_fail(self):
        r = qa_gate.parse_review_verdict(ONE)
        self.assertEqual(r["status"], "fail")
        self.assertEqual(len(r["findings"]), 1)

    def test_nit_only_findings_pass_and_are_recorded(self):
        nit = fence({"findings": [{"file": "calc.py", "line": 8, "severity": "nit", "summary": "duplicate helper"}]})
        r = qa_gate.parse_review_verdict(nit)
        self.assertEqual(r["status"], "pass")
        self.assertEqual(len(r["findings"]), 1)
        self.assertIn("nits do not block", r["reason"])

    def test_nit_plus_blocking_finding_fails_and_keeps_both(self):
        mixed = fence({"findings": [
            {"file": "calc.py", "line": 8, "severity": "nit", "summary": "duplicate helper"},
            {"file": "calc.py", "line": 3, "severity": "important", "summary": "off by one"}]})
        r = qa_gate.parse_review_verdict(mixed)
        self.assertEqual(r["status"], "fail")
        self.assertEqual(len(r["findings"]), 2)
        self.assertIn("1 nit(s) recorded", r["reason"])

    def test_unknown_or_missing_severity_blocks(self):
        for sev in ("high", "", None):
            entry = {"file": "calc.py", "line": 3, "summary": "x"}
            if sev is not None:
                entry["severity"] = sev
            r = qa_gate.parse_review_verdict(fence({"findings": [entry]}))
            self.assertEqual(r["status"], "fail", sev)

    def test_missing_fence_is_none(self):
        r = qa_gate.parse_review_verdict("Looks fine to me. No findings.")
        self.assertEqual(r["status"], "none")

    def test_empty_text_is_none(self):
        self.assertEqual(qa_gate.parse_review_verdict("")["status"], "none")
        self.assertEqual(qa_gate.parse_review_verdict(None)["status"], "none")

    def test_other_fence_labels_do_not_count(self):
        text = "```json\n{\"findings\": []}\n```"
        self.assertEqual(qa_gate.parse_review_verdict(text)["status"], "none")

    def test_malformed_json_is_none(self):
        self.assertEqual(qa_gate.parse_review_verdict(fence('{"findings": [}'))["status"], "none")

    def test_fence_without_findings_list_is_none(self):
        self.assertEqual(qa_gate.parse_review_verdict(fence({"verdict": "pass"}))["status"], "none")
        self.assertEqual(qa_gate.parse_review_verdict(fence({"findings": "none"}))["status"], "none")

    def test_top_level_array_is_none(self):
        self.assertEqual(qa_gate.parse_review_verdict(fence([]))["status"], "none")

    def test_non_object_finding_is_none(self):
        self.assertEqual(qa_gate.parse_review_verdict(fence({"findings": ["off by one"]}))["status"], "none")

    def test_last_fence_wins(self):
        self.assertEqual(qa_gate.parse_review_verdict(ONE + "\n\n" + CLEAN)["status"], "pass")
        self.assertEqual(qa_gate.parse_review_verdict(CLEAN + "\n\n" + ONE)["status"], "fail")

    def test_text_after_the_fence_is_ignored(self):
        r = qa_gate.parse_review_verdict(CLEAN + "\n\n⚠️ Review complete. Stop hook note.")
        self.assertEqual(r["status"], "pass")


class FakeRunner:
    """Stands in for the claude-session call. Records argv and cwd; replays one canned outcome."""

    def __init__(self, rc=0, stdout=None, raises=None):
        self.rc, self.stdout, self.raises = rc, stdout, raises
        self.argv = None
        self.cwd = None
        self.timeout = None

    def __call__(self, argv, cwd, timeout):
        self.argv, self.cwd, self.timeout = argv, cwd, timeout
        if self.raises:
            raise self.raises
        return self.rc, self.stdout


def cli_json(result_text, **extra):
    return json.dumps({"type": "result", "is_error": False, "subtype": "success", "result": result_text, **extra})


class FallbackReviewTest(unittest.TestCase):
    def review(self, runner):
        return qa_gate.run_fallback_review("/repo", "origin/roadmap/x", runner=runner, timeout_s=5)

    def test_clean_review_passes_with_code_review_source(self):
        v = self.review(FakeRunner(stdout=cli_json("Nothing wrong.\n\n" + CLEAN)))
        self.assertEqual(v["verdict"], "pass")
        self.assertEqual(v["source"], "code_review")

    def test_finding_fails_with_code_review_source(self):
        v = self.review(FakeRunner(stdout=cli_json("Bug.\n\n" + ONE)))
        self.assertEqual(v["verdict"], "fail")
        self.assertEqual(v["source"], "code_review")
        self.assertEqual(len(v["findings"]), 1)

    def test_missing_fence_is_inconclusive_and_never_passes(self):
        v = self.review(FakeRunner(stdout=cli_json("Reviewed, all good.", num_turns=4)))
        self.assertEqual((v["verdict"], v["source"]), ("inconclusive", "none"))
        self.assertFalse(qa_gate.is_pass(v))
        self.assertEqual(v["review_diag"]["result_tail"], "Reviewed, all good.")
        self.assertEqual(v["review_diag"]["num_turns"], 4)

    def test_malformed_fence_is_inconclusive(self):
        for body in ("{not json", '{"findings": "none"}'):
            v = self.review(FakeRunner(stdout=cli_json(fence(body))))
            self.assertEqual((v["verdict"], v["source"]), ("inconclusive", "none"))
            self.assertFalse(qa_gate.is_pass(v))

    def test_review_that_never_ran_says_so_whatever_the_exit_status(self):
        for text in ("Failed to authenticate: this login reached its time limit and cannot be renewed.",
                     "You've hit your 5-hour limit \u00b7 resets 2:30pm (America/New_York)"):
            for rc, is_error in ((0, False), (1, True)):
                stdout = cli_json(text, num_turns=0, is_error=is_error)
                v = self.review(FakeRunner(rc=rc, stdout=stdout))
                self.assertEqual((v["verdict"], v["source"]), ("inconclusive", "none"))
                self.assertTrue(v["reason"].startswith("review never ran: " + text[:20]), v["reason"])

    def test_zero_turn_review_with_a_fence_still_counts(self):
        v = self.review(FakeRunner(stdout=cli_json("Fixed the Failed to authenticate path.\n\n" + CLEAN, num_turns=0)))
        self.assertEqual((v["verdict"], v["source"]), ("pass", "code_review"))

    def test_timeout_fails_closed(self):
        v = self.review(FakeRunner(raises=subprocess.TimeoutExpired(cmd="claude", timeout=5)))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))
        self.assertIn("timed out", v["reason"])

    def test_missing_binary_fails_closed(self):
        v = self.review(FakeRunner(raises=OSError("No such file or directory")))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_non_zero_exit_fails_closed(self):
        v = self.review(FakeRunner(rc=1, stdout=cli_json("Reviewed.\n\n" + CLEAN)))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_is_error_fails_closed_even_with_a_clean_fence(self):
        stdout = json.dumps({"type": "result", "is_error": True, "result": "Reviewed.\n\n" + CLEAN})
        v = self.review(FakeRunner(stdout=stdout))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_unparseable_stdout_fails_closed(self):
        v = self.review(FakeRunner(stdout="Segmentation fault"))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_empty_stdout_fails_closed(self):
        v = self.review(FakeRunner(stdout=""))
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_claude_at_its_limit_fails_closed(self):
        banner = "You've hit your session limit · resets 5pm"
        stdout = json.dumps({"type": "result", "is_error": True, "result": banner})
        v = self.review(FakeRunner(rc=1, stdout=stdout))
        self.assertEqual((v["verdict"], v["source"]), ("inconclusive", "none"))
        self.assertIn("limit", v["reason"])

    def test_argv_is_read_only_and_runs_in_the_repo(self):
        runner = FakeRunner(stdout=cli_json(CLEAN))
        self.review(runner)
        argv = runner.argv
        self.assertEqual(runner.cwd, "/repo")
        self.assertEqual(runner.timeout, 5)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "plan")
        self.assertEqual(argv[argv.index("--disallowedTools") + 1], "Edit,Write,NotebookEdit")
        prompt = argv[argv.index("-p") + 1]
        self.assertTrue(prompt.startswith("/code-review low origin/roadmap/x"))
        self.assertIn("CODE_REVIEW_VERDICT_JSON", prompt)

    def test_verdict_normaliser_only_passes_a_clean_code_review(self):
        self.assertEqual(qa_gate.verdict_of("pass", [], "", "code_review")["verdict"], "pass")
        self.assertEqual(qa_gate.verdict_of("pass", [], "", "none")["verdict"], "fail")
        self.assertEqual(qa_gate.verdict_of("maybe", [], "", "code_review")["verdict"], "fail")
        self.assertFalse(qa_gate.is_pass({"verdict": "PASS", "source": "code_review"}))
        self.assertFalse(qa_gate.is_pass({"verdict": "pass", "source": "grokbot"}))
        self.assertFalse(qa_gate.is_pass(None))


class RunGateTest(unittest.TestCase):
    """run_gate against a real local repo and a bare origin, with the review faked."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qa-gate-test."))
        self.origin = self.tmp / "origin.git"
        self.repo = self.tmp / "repo"
        self.git("init", "-q", "--bare", str(self.origin))
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main", str(self.repo))
        self.git("-C", str(self.repo), "config", "user.email", "t@example.com")
        self.git("-C", str(self.repo), "config", "user.name", "t")
        (self.repo / "a.txt").write_text("base\n")
        self.git("-C", str(self.repo), "add", ".")
        self.git("-C", str(self.repo), "commit", "-qm", "base")
        self.git("-C", str(self.repo), "remote", "add", "origin", str(self.origin))
        self.git("-C", str(self.repo), "push", "-q", "origin", "main")
        self.git("-C", str(self.repo), "checkout", "-q", "-b", "roadmap/x")
        (self.repo / "b.txt").write_text("feature\n")
        self.git("-C", str(self.repo), "add", ".")
        self.git("-C", str(self.repo), "commit", "-qm", "feature")
        self.git("-C", str(self.repo), "push", "-q", "-u", "origin", "roadmap/x")
        self.sha = self.git_out("rev-parse", "HEAD")
        self.result = {"outcome": "ready-for-qa", "provider": "codex", "repo": "repo", "branch": "roadmap/x",
                       "head_sha": self.sha, "linear_id": "DEV-83", "work_kind": "feature"}
        self.request = {"mode": "implement", "qa_gate": True, "orchestrator": {"linear_id": "DEV-83"}}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", *args], check=True, capture_output=True, text=True)

    def git_out(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def gate(self, runner=None, **overrides):
        result = {**self.result, **overrides}
        return qa_gate.run_gate(self.request, result, str(self.repo), runner=runner, timeout_s=5)

    def test_clean_review_of_the_pushed_head_passes(self):
        v = self.gate(FakeRunner(stdout=cli_json("ok\n\n" + CLEAN)))
        self.assertEqual((v["verdict"], v["source"]), ("pass", "code_review"))
        self.assertEqual(v["head_sha"], self.sha)
        self.assertEqual(v["linear_id"], "DEV-83")

    def test_review_targets_the_remote_branch(self):
        runner = FakeRunner(stdout=cli_json(CLEAN))
        self.gate(runner)
        self.assertIn("origin/roadmap/x", runner.argv[runner.argv.index("-p") + 1])

    def test_outcome_other_than_ready_for_qa_fails_without_reviewing(self):
        runner = FakeRunner(stdout=cli_json(CLEAN))
        v = self.gate(runner, outcome="shipped")
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))
        self.assertIsNone(runner.argv)

    def test_missing_head_sha_fails_without_reviewing(self):
        runner = FakeRunner(stdout=cli_json(CLEAN))
        v = self.gate(runner, head_sha=None)
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))
        self.assertIsNone(runner.argv)

    def test_branch_that_moved_after_the_worker_fails_closed(self):
        runner = FakeRunner(stdout=cli_json(CLEAN))
        v = self.gate(runner, head_sha="0" * 40)
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))
        self.assertIn("not the reported head_sha", v["reason"])
        self.assertIsNone(runner.argv)

    def test_missing_checkout_fails_closed(self):
        v = qa_gate.run_gate(self.request, self.result, str(self.tmp / "nope"), runner=FakeRunner(), timeout_s=5)
        self.assertEqual((v["verdict"], v["source"]), ("fail", "none"))

    def test_verdict_file_is_written_without_secrets(self):
        root = self.tmp / "root"
        verdict = self.gate(FakeRunner(stdout=cli_json("ok\n\n" + CLEAN)))
        verdict["verdict"] = "pass" if qa_gate.is_pass(verdict) else "fail"
        path = qa_gate.write_verdict(str(root), "20261203T000000Z", verdict)
        self.assertEqual(Path(path), root / "qa" / "20261203T000000Z.json")
        text = Path(path).read_text()
        loaded = json.loads(text)
        self.assertEqual(loaded["verdict"], "pass")
        for word in ("token", "webhook", "secret", "api_key"):
            self.assertNotIn(word, text.lower())


class CliTest(unittest.TestCase):
    """cmd_run turns every failure into a verdict and an exit status, never a traceback."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qa-gate-cli."))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unreadable_result_file_is_a_fail(self):
        (self.tmp / "res.json").write_text("not json")
        import argparse
        args = argparse.Namespace(request_file=None, result_file=str(self.tmp / "res.json"),
                                  repo_dir=str(self.tmp), root=str(self.tmp / "root"), stamp="s1", timeout_s=5)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa_gate.cmd_run(args), 1)
        verdict = json.loads((self.tmp / "root" / "qa" / "s1.json").read_text())
        self.assertEqual((verdict["verdict"], verdict["source"]), ("fail", "none"))
        self.assertIn("gate error", verdict["reason"])

    def test_inconclusive_survives_to_the_verdict_file_with_a_nonzero_exit(self):
        (self.tmp / "res.json").write_text("{}")
        import argparse
        args = argparse.Namespace(request_file=None, result_file=str(self.tmp / "res.json"),
                                  repo_dir=str(self.tmp), root=str(self.tmp / "root"), stamp="s1", timeout_s=5)
        gate = qa_gate.verdict_of("inconclusive", [], "no fence", "none")
        with unittest.mock.patch.object(qa_gate, "run_gate", return_value=gate), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa_gate.cmd_run(args), 1)
        verdict = json.loads((self.tmp / "root" / "qa" / "s1.json").read_text())
        self.assertEqual((verdict["verdict"], verdict["source"]), ("inconclusive", "none"))


class LenientFenceTest(unittest.TestCase):
    """Fence shapes a model writes when it means the verdict block."""

    def status(self, text):
        return qa_gate.parse_review_verdict(text)["status"]

    def test_indented_fence_counts(self):
        self.assertEqual(self.status("  ```CODE_REVIEW_VERDICT_JSON\n  {\"findings\": []}\n  ```"), "pass")

    def test_tilde_fence_counts(self):
        self.assertEqual(self.status("~~~CODE_REVIEW_VERDICT_JSON\n{\"findings\": []}\n~~~"), "pass")

    def test_extra_words_after_the_label_count(self):
        self.assertEqual(self.status("```CODE_REVIEW_VERDICT_JSON json\n{\"findings\": []}\n```"), "pass")

    def test_label_on_the_line_above_a_json_fence_counts(self):
        for label in ("CODE_REVIEW_VERDICT_JSON", "**CODE_REVIEW_VERDICT_JSON**", "`CODE_REVIEW_VERDICT_JSON`:",
                      "### CODE_REVIEW_VERDICT_JSON"):
            for opener in ("```json", "```"):
                text = f"Done.\n\n{label}\n{opener}\n" + json.dumps({"findings": []}) + "\n```"
                self.assertEqual(self.status(text), "pass", (label, opener))

    def test_label_above_a_blocking_finding_still_fails(self):
        body = json.dumps({"findings": [{"file": "a", "line": 1, "severity": "important", "summary": "x"}]})
        self.assertEqual(self.status(f"CODE_REVIEW_VERDICT_JSON\n```json\n{body}\n```"), "fail")

    def test_a_json_fence_with_no_label_does_not_count(self):
        self.assertEqual(self.status("```json\n{\"findings\": []}\n```"), "none")

    def test_label_inside_prose_does_not_make_a_fence(self):
        self.assertEqual(self.status("I will add the CODE_REVIEW_VERDICT_JSON block.\n```json\n{\"findings\": []}\n```"),
                         "none")

    def test_mismatched_closing_fence_is_not_a_fence(self):
        self.assertEqual(self.status("~~~CODE_REVIEW_VERDICT_JSON\n{\"findings\": []}\n```"), "none")

    def test_last_fence_by_position_wins_across_shapes(self):
        clean = "CODE_REVIEW_VERDICT_JSON\n```json\n{\"findings\": []}\n```"
        self.assertEqual(self.status(ONE + "\n\n" + clean), "pass")
        self.assertEqual(self.status(clean + "\n\n" + ONE), "fail")


class SequenceRunner:
    """Replays one canned (rc, stdout) per call, in order, and records each call."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, argv, cwd, timeout):
        self.calls.append((argv, cwd, timeout))
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


SID = "0b6c1c9e-8d0e-4a8f-9c6b-1f2e3d4c5b6a"


def transcript_line(kind, content, **extra):
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}, **extra}) + "\n"


class FenceRecoveryTest(unittest.TestCase):
    """A finished review whose final message lacks the fence: transcript first, then one ask."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = unittest.mock.patch.dict(os.environ, {"ADVANCE_ROADMAP_CLAUDE_PROJECTS": str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ADVANCE_ROADMAP_QA_FENCE_FOLLOWUP", None)

    def write_transcript(self, *lines, sid=SID):
        d = self.tmp / "-Users-jake-code-dotfiles"
        d.mkdir(exist_ok=True)
        (d / f"{sid}.jsonl").write_text("".join(lines))

    def review(self, runner):
        return qa_gate.run_fallback_review("/repo", "origin/roadmap/x", runner=runner, timeout_s=5)

    def no_fence(self, text="Reviewed the branch; it looks fine.", **extra):
        return 0, cli_json(text, session_id=SID, num_turns=3, **extra)

    def test_fence_in_an_earlier_message_of_the_last_turn_is_recovered(self):
        self.write_transcript(
            transcript_line("user", "/code-review low origin/roadmap/x"),
            transcript_line("assistant", [{"type": "text", "text": "Found nothing.\n\n" + CLEAN}]),
            transcript_line("assistant", [{"type": "text", "text": "Signing off."}]),
        )
        runner = SequenceRunner(self.no_fence("Signing off."))
        v = self.review(runner)
        self.assertEqual((v["verdict"], v["source"], v["recovered_from"]), ("pass", "code_review", "transcript"))
        self.assertEqual(len(runner.calls), 1, "no follow-up when the transcript had the fence")

    def test_fence_inside_a_plan_mode_tool_call_is_recovered(self):
        self.write_transcript(
            transcript_line("user", "/code-review low origin/roadmap/x"),
            transcript_line("assistant", [{"type": "tool_use", "name": "ExitPlanMode",
                                           "input": {"plan": "Review result\n\n" + ONE}}]),
            transcript_line("user", [{"type": "tool_result", "content": "denied"}]),
            transcript_line("assistant", [{"type": "text", "text": "Plan mode stopped me."}]),
        )
        v = self.review(SequenceRunner(self.no_fence("Plan mode stopped me.")))
        self.assertEqual((v["verdict"], v["source"], v["recovered_from"]), ("fail", "code_review", "transcript"))
        self.assertEqual(len(v["findings"]), 1)

    def test_subagent_and_earlier_turn_fences_are_ignored(self):
        self.write_transcript(
            transcript_line("user", "an earlier prompt"),
            transcript_line("assistant", [{"type": "text", "text": CLEAN}]),
            transcript_line("user", "/code-review low origin/roadmap/x"),
            transcript_line("assistant", [{"type": "text", "text": CLEAN}], isSidechain=True),
            transcript_line("assistant", [{"type": "text", "text": "Something is off in calc.py."}]),
        )
        runner = SequenceRunner(self.no_fence("Something is off in calc.py."), (0, cli_json(ONE, session_id=SID)))
        v = self.review(runner)
        self.assertEqual((v["verdict"], v["recovered_from"]), ("fail", "follow-up"))

    def test_follow_up_resumes_the_same_session_read_only(self):
        runner = SequenceRunner(self.no_fence(), (0, cli_json(CLEAN, session_id=SID)))
        v = self.review(runner)
        self.assertEqual((v["verdict"], v["source"], v["recovered_from"]), ("pass", "code_review", "follow-up"))
        argv, cwd, timeout = runner.calls[1]
        self.assertEqual(argv[argv.index("--resume") + 1], SID)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "plan")
        self.assertEqual(argv[argv.index("--disallowedTools") + 1], "Edit,Write,NotebookEdit")
        self.assertIn("CODE_REVIEW_VERDICT_JSON", argv[argv.index("-p") + 1])
        self.assertEqual(cwd, "/repo")
        self.assertEqual(timeout, qa_gate.DEFAULT_FOLLOWUP_TIMEOUT_S)

    def test_follow_up_that_still_has_no_fence_stays_inconclusive(self):
        for second in ((0, cli_json("Still no block.", session_id=SID)),
                       (1, cli_json("boom", is_error=True)),
                       (0, cli_json("Failed to authenticate: expired", session_id=SID)),
                       (0, "not json"),
                       subprocess.TimeoutExpired("claude", 300)):
            v = self.review(SequenceRunner(self.no_fence(), second))
            self.assertEqual((v["verdict"], v["source"]), ("inconclusive", "none"), second)
            self.assertIn("asked again", v["reason"])
            self.assertFalse(qa_gate.is_pass(v))

    def test_follow_up_can_be_switched_off(self):
        with unittest.mock.patch.dict(os.environ, {"ADVANCE_ROADMAP_QA_FENCE_FOLLOWUP": "0"}):
            runner = SequenceRunner(self.no_fence())
            v = self.review(runner)
        self.assertEqual(v["verdict"], "inconclusive")
        self.assertEqual(len(runner.calls), 1)

    def test_no_session_id_means_no_recovery(self):
        runner = SequenceRunner((0, cli_json("Reviewed.")))
        self.assertEqual(self.review(runner)["verdict"], "inconclusive")
        self.assertEqual(len(runner.calls), 1)

    def test_unsafe_session_id_is_never_used_in_a_path_or_argv(self):
        for sid in ("../../etc/passwd", "a/b", "..", ""):
            runner = SequenceRunner((0, cli_json("Reviewed.", session_id=sid)))
            self.assertEqual(self.review(runner)["verdict"], "inconclusive")
            self.assertEqual(len(runner.calls), 1, sid)

    def test_review_that_never_ran_is_not_asked_again(self):
        for text in ("Failed to authenticate: this login reached its time limit and cannot be renewed.",
                     "Authentication error \u00b7 Claude Code isn't signed in",
                     "Not logged in \u00b7 Please run /login"):
            runner = SequenceRunner((0, cli_json(text, session_id=SID, num_turns=0)))
            v = self.review(runner)
            self.assertEqual(v["verdict"], "inconclusive")
            self.assertTrue(v["reason"].startswith("review never ran"), v["reason"])
            self.assertEqual(len(runner.calls), 1)

    def test_errored_review_is_not_asked_again(self):
        runner = SequenceRunner((1, cli_json("crash", is_error=True, session_id=SID)))
        self.assertEqual(self.review(runner)["verdict"], "fail")
        self.assertEqual(len(runner.calls), 1)

    def test_fence_instruction_is_also_in_the_system_prompt(self):
        runner = SequenceRunner((0, cli_json(CLEAN)))
        self.review(runner)
        argv = runner.calls[0][0]
        self.assertIn("CODE_REVIEW_VERDICT_JSON", argv[argv.index("--append-system-prompt") + 1])


if __name__ == "__main__":
    unittest.main()


class RoundCapTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        (Path(self.root) / "qa").mkdir()

    def write(self, stamp, **row):
        base = {"repo": "r", "branch": "roadmap/x", "verdict": "fail", "source": "code_review"}
        (Path(self.root) / "qa" / f"{stamp}.json").write_text(json.dumps({**base, **row}))

    def failing(self, source="code_review"):
        findings = [{"file": "a.py", "line": 1, "severity": "important", "summary": "bug"},
                    {"file": "b.py", "line": 2, "severity": "nit", "summary": "style"}]
        return {"repo": "r", "branch": "roadmap/x", "verdict": "fail", "source": source,
                "findings": findings, "reason": "1 blocking finding(s)"}

    def test_below_the_cap_stays_a_fail(self):
        self.write("s1")
        out = qa_gate.apply_round_cap(self.failing(), self.root, "s3")
        self.assertEqual(out["verdict"], "fail")
        self.assertNotIn("round_cap", out)

    def test_third_review_failure_ships_with_followups(self):
        self.write("s1")
        self.write("s2")
        out = qa_gate.apply_round_cap(self.failing(), self.root, "s3")
        self.assertTrue(qa_gate.is_pass(out))
        self.assertTrue(out["round_cap"])
        self.assertEqual(out["review_failures"], 3)
        self.assertEqual([f["file"] for f in out["followups"]], ["a.py"])

    def test_gate_errors_never_ship_or_count(self):
        self.write("s1", source="none")
        self.write("s2", source="none")
        self.write("s0")
        self.assertEqual(qa_gate.apply_round_cap(self.failing(), self.root, "s3")["verdict"], "fail")
        self.write("s4")
        self.assertEqual(qa_gate.apply_round_cap(self.failing("none"), self.root, "s5")["verdict"], "fail")

    def test_inconclusive_never_ships_or_counts(self):
        self.write("s1", verdict="inconclusive", source="none")
        self.write("s2")
        inconclusive = {**self.failing("none"), "verdict": "inconclusive"}
        self.assertEqual(qa_gate.apply_round_cap(inconclusive, self.root, "s3")["verdict"], "inconclusive")
        self.assertEqual(qa_gate.apply_round_cap(self.failing(), self.root, "s3")["verdict"], "fail")

    def test_other_branches_and_the_current_stamp_do_not_count(self):
        self.write("s1", branch="roadmap/other")
        self.write("s2", repo="other")
        self.write("s3")
        self.assertEqual(qa_gate.apply_round_cap(self.failing(), self.root, "s3")["verdict"], "fail")

    def test_cap_is_configurable(self):
        with unittest.mock.patch.dict(os.environ, {"ADVANCE_ROADMAP_QA_ROUND_CAP": "1"}):
            self.assertEqual(qa_gate.apply_round_cap(self.failing(), self.root, "s1")["verdict"], "pass")

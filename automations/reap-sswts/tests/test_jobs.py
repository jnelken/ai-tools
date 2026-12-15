"""The reap queue with temporary state and fixture Paradev, GitHub and reaper calls."""

from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("jobs", Path(__file__).resolve().parents[1] / "jobs.py")
jobs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(jobs)


def output(data, code=0):
    return subprocess.CompletedProcess([], code, json.dumps(data), "")


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        state = mock.patch.object(jobs, "STATE", Path(self.temp.name))
        state.start()
        self.addCleanup(state.stop)
        self.job = dict(host="local", workspace="00000000-0000-0000-0000-000000000007",
                        head="a" * 40, watch=False, repo=None, pr=None, caller=None)
        self.job["id"] = jobs.identity(self.job)
        self.console = io.StringIO()
        capture = redirect_stdout(self.console)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def enqueue(self, **fields):
        self.job.update(fields)
        self.job["id"] = jobs.identity(self.job)
        with mock.patch.object(jobs.subprocess, "Popen") as spawn:
            self.assertEqual(jobs.submit(self.job), 0)
            spawn.assert_called_once()
            self.assertTrue(spawn.call_args.kwargs["start_new_session"])
            self.assertEqual(spawn.call_args.kwargs["cwd"], "/")
        return self.job["id"]

    def retry_now(self, job_id):
        saved = jobs.load(job_id)
        saved["next"] = 0
        jobs.save(saved)

    def test_manual_preflight_blocks_without_creating_a_job(self):
        self.job["caller"] = "own-terminal"
        with mock.patch.object(jobs, "reap", return_value={"ok": False, "reason": "dirty worktree"}) as reap:
            self.assertEqual(jobs.submit(self.job), 1)
        reap.assert_called_once_with(self.job, check=True)
        self.assertFalse(list(jobs.STATE.glob("*.json")))

    def test_manual_job_is_recorded_before_spawn_and_waits_for_signoff(self):
        self.job["caller"] = "own-terminal"

        def spawn(argv, **kwargs):
            saved = jobs.load(self.job["id"])
            self.assertEqual(saved["caller"], "own-terminal")
            self.assertEqual(saved["status"], "queued")
            self.assertEqual(argv[-2:], ["--delay", str(jobs.SIGNOFF_SECONDS)])

        with mock.patch.object(jobs, "reap", return_value={"ok": True}), \
             mock.patch.object(jobs.subprocess, "Popen", side_effect=spawn):
            self.assertEqual(jobs.submit(self.job), 0)
        self.assertEqual(json.loads(self.console.getvalue())["status"], "queued")

    def test_watcher_tracks_open_merge_then_retries_an_active_tab(self):
        job_id = self.enqueue(repo="Acme/Example", pr=7, watch=True)
        active = jobs.result("blocked", "sibling tab is active", True)
        reaped = dict(jobs.result("reaped", "workspace and branch verified absent"), ok=True)
        with mock.patch.object(jobs, "run", side_effect=[output({"state": "OPEN"}),
                               output({"state": "MERGED"}), output(active, 1),
                               output({"state": "MERGED"}), output(reaped)]) as run:
            jobs.run_job(job_id)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(jobs.load(job_id)["status"], "waiting")
            self.retry_now(job_id)
            jobs.run_job(job_id)
            self.assertIn("--automatic", run.call_args.args)
            self.assertIn("Acme/Example#7", run.call_args.args)
            self.assertEqual(jobs.load(job_id)["reason"], "sibling tab is active")
            self.retry_now(job_id)
            jobs.run_job(job_id)
            self.assertEqual(jobs.load(job_id)["status"], "reaped")

    def test_watch_from_own_tab_names_that_tab_and_its_registration_time(self):
        job = dict(self.job, repo="Acme/Example", pr=7, watch=True, watcher="own-tab", created=1234.5)
        command = jobs.reap_command(job)
        self.assertEqual(command[command.index("--watcher-terminal") + 1], "own-tab")
        self.assertEqual(command[command.index("--watcher-since") + 1], "1234.5")
        self.assertNotIn("--caller-terminal", command)
        self.assertNotIn("--watcher-terminal", jobs.reap_command(dict(job, watcher=None)))
        self.assertEqual(jobs.identity(job), jobs.identity(dict(job, watcher=None)))

    def test_permanent_blocker_is_reported_without_retry(self):
        job_id = self.enqueue()
        with mock.patch.object(jobs, "run", return_value=output(jobs.result("blocked", "HEAD changed"), 1)) as run:
            jobs.run_job(job_id)
            self.retry_now(job_id)
            jobs.run_job(job_id)
        run.assert_called_once()
        self.assertEqual(jobs.load(job_id)["reason"], "HEAD changed")

    def test_explicit_job_waits_for_its_submitting_turn(self):
        job = dict(self.job, caller="own")
        def snapshot(state):
            return output({"workspaces": [{"id": job["workspace"], "terminals": [
                {"id": "own", "agent": {"state": state}},
            ]}]})
        with mock.patch.object(jobs, "run", side_effect=[snapshot("working"), snapshot("idle")]), \
             mock.patch.object(jobs.time, "sleep"), mock.patch.object(jobs, "reap") as reap:
            jobs.run_local(job)
            reap.assert_called_once_with(job)
        with mock.patch.object(jobs, "run", return_value=snapshot("blocked")), \
             mock.patch.object(jobs, "reap") as reap:
            self.assertEqual(jobs.run_local(job)["status"], "blocked")
            reap.assert_not_called()

    def test_remote_offline_then_receipt_and_cleanup_of_submission_terminal(self):
        job_id = self.enqueue(host="b" * 32, repo="Acme/Example", pr=7, watch=True)
        expected = jobs.identity(dict(self.job, host="local"))
        receipt = {"text": f'shell prompt\n{jobs.RECEIPT} {expected}\n'}
        with mock.patch.object(jobs, "run", side_effect=[output({}, 1), output({"terminalId": "transport"}),
                                                        output(receipt), output({})]) as run:
            jobs.run_job(job_id)
            self.assertEqual(jobs.load(job_id)["status"], "waiting")
            self.retry_now(job_id)
            jobs.run_job(job_id)
        self.assertIn(expected, jobs.load(job_id)["reason"])
        self.assertEqual(jobs.load(job_id)["status"], "forwarded")
        create = run.call_args_list[1].args
        self.assertIn("--cwd", create)
        self.assertNotIn("--caller-terminal", create[create.index("--command") + 1])
        self.assertIn(self.job["head"], create[create.index("--command") + 1])
        self.assertEqual(run.call_args.args[1:3], ("terminals", "close"))
        self.assertIn("transport", run.call_args.args)

    def test_unsigned_agent_block_is_rechecked_slowly_until_it_signs_off(self):
        job_id = self.enqueue()
        settling = jobs.result("blocked", "terminal t has an active follow-up or pending decision; settle it first")
        reaped = dict(jobs.result("reaped", "workspace and branch verified absent"), ok=True)
        with mock.patch.object(jobs, "run", side_effect=[output(settling, 1), output(reaped)]):
            before = time.time()
            jobs.run_job(job_id)
            saved = jobs.load(job_id)
            self.assertEqual(saved["status"], "waiting")
            self.assertGreaterEqual(saved["next"], before + jobs.SETTLING_RETRY_SECONDS)
            self.retry_now(job_id)
            jobs.run_job(job_id)
        self.assertEqual(jobs.load(job_id)["status"], "reaped")

    def forwarded_job(self):
        job_id = self.enqueue(host="b" * 32, repo="Acme/Example", pr=7)
        saved = jobs.load(job_id)
        saved.update(status="forwarded", next=0, transport="old")
        jobs.save(saved)
        return job_id, jobs.identity(dict(self.job, host="local"))

    def poll(self, job_id, expected, line):
        text = {"text": line.format(id=expected) if line else ""}
        def fake(*args, **kwargs):
            return output({"terminalId": "poll"} if args[1:3] == ("terminals", "create") else text)
        with mock.patch.object(jobs, "run", side_effect=fake), mock.patch.object(jobs.time, "sleep"):
            jobs.run_job(job_id)
        return jobs.load(job_id)

    def test_forwarded_job_adopts_the_owning_hosts_final_verdict(self):
        job_id, expected = self.forwarded_job()
        saved = self.poll(job_id, expected, "{id} ignored\nREAP_JOB_STATUS {id} reaped workspace removed\n")
        self.assertEqual((saved["status"], saved["reason"]), ("reaped", "owning host: workspace removed"))

    def test_forwarded_job_keeps_polling_while_the_owning_host_waits(self):
        job_id, expected = self.forwarded_job()
        saved = self.poll(job_id, expected, "REAP_JOB_STATUS {id} waiting another reap holds the lock\n")
        self.assertEqual(saved["status"], "forwarded")
        self.assertIn("waiting", saved["reason"])
        self.assertGreater(saved["next"], time.time())
        self.retry_now(job_id)
        saved = self.poll(job_id, expected, "")
        self.assertEqual(saved["status"], "forwarded")
        self.assertIn("unavailable", saved["reason"])

    def test_forwarded_job_the_owning_host_lost_is_resubmitted(self):
        job_id, expected = self.forwarded_job()
        saved = self.poll(job_id, expected, "REAP_JOB_STATUS {id} missing\n")
        self.assertEqual(saved["status"], "waiting")
        self.assertNotIn("transport", saved)

    def test_present_but_unverified_reap_result_is_failure(self):
        job_id = self.enqueue()
        with mock.patch.object(jobs, "run", return_value=output({"status": "reaped"}, 1)):
            jobs.run_job(job_id)
        self.assertEqual(jobs.load(job_id)["status"], "failed")

    def test_detached_watch_is_durable_across_separate_cli_invocations(self):
        root = Path(self.temp.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        queue = root / "jobs.py"
        queue.write_bytes(Path(jobs.__file__).read_bytes())
        gh = fake_bin / "gh"
        gh.write_text('#!/bin/sh\nprintf "%s\\n" \'{"state":"OPEN"}\'\n')
        gh.chmod(0o700)
        env = dict(os.environ, HOME=str(root), PATH=f"{fake_bin}:{os.environ['PATH']}")
        # The merged preflight is never reached while GitHub says the PR is open.
        cmd = [sys.executable, str(queue)]
        submitted = subprocess.run(cmd + ["submit", "--workspace", self.job["workspace"],
                                         "--expected-head", self.job["head"],
                                         "--repo", "Acme/Example", "--pr", "7", "--watch"],
                                   env=env, text=True, capture_output=True, check=True)
        job_id = json.loads(submitted.stdout)["id"]
        log = root / ".claude/state/reap-jobs/worker.log"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if "is still open" in log.read_text():
                break
            time.sleep(0.02)
        status = subprocess.run(cmd + ["status", job_id], env=env, capture_output=True,
                                text=True, check=True)
        self.assertEqual(json.loads(status.stdout)["status"], "waiting")


if __name__ == "__main__":
    unittest.main()

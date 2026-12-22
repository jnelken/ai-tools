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


ROOT = "00000000-0000-0000-0000-0000000000aa"


def listing(*ids, host="b" * 32):
    root = dict(id=ROOT, type="local", hostId=host, worktreeExists=True)
    return output([root] + [dict(id=i, type="worktree", hostId=host) for i in ids])


def output(data, code=0):
    return subprocess.CompletedProcess([], code, json.dumps(data), "")


class JobsTest(unittest.TestCase):
    def setUp(self):
        real = jobs.list_workspaces
        local = mock.patch.object(jobs, "list_workspaces",
                                  lambda host: (None, "") if host == "local" else real(host))
        local.start()
        self.addCleanup(local.stop)
        self.real_list = real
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
        present = listing(self.job["workspace"])
        offline = subprocess.CompletedProcess([], 1, "", "Error: host is not online")
        with mock.patch.object(jobs, "run", side_effect=[offline, present, output({"terminalId": "transport"}),
                                                        output(receipt), output({})]) as run:
            jobs.run_job(job_id)
            self.assertEqual(jobs.load(job_id)["status"], "waiting")
            self.retry_now(job_id)
            jobs.run_job(job_id)
        self.assertIn(expected, jobs.load(job_id)["reason"])
        self.assertEqual(jobs.load(job_id)["status"], "forwarded")
        create = run.call_args_list[2].args
        self.assertIn("--cwd", create)
        self.assertEqual(create[create.index("--workspace") + 1], ROOT)
        self.assertNotIn("transport", jobs.load(job_id))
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

    def poll(self, job_id, expected, line, rows=None):
        text = {"text": line.format(id=expected) if line else ""}
        rows = rows or listing(self.job["workspace"])
        self.targets = []
        def fake(*args, **kwargs):
            if args[1:3] == ("workspaces", "list"):
                return rows
            self.targets.append(args[args.index("--workspace") + 1])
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

    def test_status_is_asked_through_the_root_workspace(self):
        job_id, expected = self.forwarded_job()
        self.poll(job_id, expected, "REAP_JOB_STATUS {id} waiting held\n")
        self.assertEqual(set(self.targets), {ROOT})

    def test_removed_workspace_is_gone_and_the_owning_hosts_outcome_wins(self):
        for line, status in (("", "forwarded"), ("REAP_JOB_STATUS {id} missing\n", "gone"),
                             ("REAP_JOB_STATUS {id} queued accepted\n", "forwarded"),
                             ("REAP_JOB_STATUS {id} blocked workspace not found on this Mac\n", "gone"),
                             ("REAP_JOB_STATUS {id} blocked branch reappeared\n", "blocked"),
                             ("REAP_JOB_STATUS {id} reaped removed\n", "reaped"),
                             ("REAP_JOB_STATUS {id} failed live terminals\n", "failed")):
            with self.subTest(line=line):
                job_id, expected = self.forwarded_job()
                self.assertEqual(self.poll(job_id, expected, line, listing())["status"], status)
                (jobs.STATE / (job_id + ".json")).unlink()

    def test_a_listing_that_proves_nothing_never_counts_as_gone(self):
        for rows in (output([], 1), output([]), output({}), output("x"),
                     output([dict(id="w", type="worktree", hostId="b" * 32)]),
                     listing(host="c" * 32)):
            with self.subTest(rows=rows.stdout):
                job_id, expected = self.forwarded_job()
                self.assertEqual(self.poll(job_id, expected, "", rows)["status"], "forwarded")
                (jobs.STATE / (job_id + ".json")).unlink()

    def test_a_timed_out_status_query_keeps_the_job_forwarded(self):
        job_id, _ = self.forwarded_job()
        with mock.patch.object(jobs, "run", side_effect=subprocess.TimeoutExpired("superset", 30)):
            jobs.run_job(job_id)
        self.assertEqual(jobs.load(job_id)["status"], "forwarded")

    def test_local_job_for_a_removed_workspace_is_gone_without_running_the_reaper(self):
        job_id = self.enqueue()
        with mock.patch.object(jobs, "list_workspaces", self.real_list), \
                mock.patch.object(jobs, "run", return_value=listing(host="local")) as run:
            jobs.run_job(job_id)
        self.assertEqual(jobs.load(job_id)["status"], "gone")
        run.assert_called_once()

    def test_resubmission_does_not_reuse_an_old_submission_terminal(self):
        job_id, _ = self.forwarded_job()
        saved = jobs.load(job_id)
        saved.update(status="blocked")
        jobs.save(saved)
        self.enqueue()
        self.assertNotIn("transport", jobs.load(job_id))

    def test_long_reason_survives_the_brief_status_round_trip(self):
        reason = "terminal 3572c93f-88fc-4459-98bc-529e42e2d60d has pending input or an unknown prompt " * 3
        job_id, expected = self.forwarded_job()
        owner = dict(jobs.load(job_id), id=expected, status="blocked", reason=reason)
        jobs.save(owner)
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(sys, "argv", ["jobs.py", "status", "--brief", expected]):
            jobs.main()
        self.assertTrue(all(len(line) < 100 for line in out.getvalue().splitlines()))
        saved = self.poll(job_id, expected, out.getvalue().replace(expected, "{id}"))
        self.assertEqual(saved["reason"], "owning host: " + reason.strip())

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
        superset = fake_bin / "superset"
        superset.write_text("#!/bin/sh\nprintf '%s\\n' '" + json.dumps(
            [dict(id=ROOT, type="local"), dict(id=self.job["workspace"], type="worktree")]) + "'\n")
        superset.chmod(0o700)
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

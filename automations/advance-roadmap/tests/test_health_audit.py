import json
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import health_audit as audit


class HealthAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_previous_day_counts_exclude_undated_and_other_day_events(self):
        logs = self.root / "logs"
        logs.mkdir()
        (logs / "quota-scheduler.out.log").write_text(
            "snapshot-unavailable\n"
            "2026-11-30T09:15:00-05:00 snapshot-unavailable\n"
            "2026-12-01T09:15:00-05:00 waiting\n"
        )
        (logs / "run-20261130-091500.log").write_text("=== worker exit=1 ===\n")
        self.assertEqual(audit.yesterday_activity(self.root, date(2026, 11, 30)), {
            "dated_scheduler_events": {"snapshot-unavailable": 1},
            "attempt_outcomes": {},
            "run_logs": 1,
            "run_log_errors": {"nonzero-worker-exit": 1},
        })

    def test_recovered_snapshot_requests_a_retry_only_after_probe(self):
        schedule = {"reason": "fresh Linear snapshot unavailable", "wake_at": 9999999999}
        with audit.workqueue.Store(self.root) as store:
            store.set("quota_scheduler_enabled", True)
            store.set("quota_schedule", schedule)
            with patch.object(audit.scheduler, "refresh_snapshot", side_effect=RuntimeError):
                self.assertIn("still unavailable", audit.repair_inputs(self.root))
            self.assertEqual(store.get("quota_schedule"), schedule)
            with patch.object(audit.scheduler, "refresh_snapshot") as refresh:
                self.assertIn("requested recheck", audit.repair_inputs(self.root))
                refresh.assert_called_once_with(self.root, force=True)
            self.assertLess(store.get("quota_schedule")["wake_at"], schedule["wake_at"])

    def test_hold_prevents_repair(self):
        (self.root / "session-hold.json").write_text(json.dumps({"reason": "manual hold"}))
        with audit.workqueue.Store(self.root) as store:
            store.set("quota_scheduler_enabled", True)
        with patch.object(audit.scheduler, "refresh_snapshot") as refresh:
            self.assertEqual(audit.repair_inputs(self.root), "scheduler held")
            refresh.assert_not_called()

    def record(self, **extra):
        return {"reviewed_day": "2026-12-20", "dated_scheduler_events": {"waiting": 3},
                "attempt_outcomes": {"unit-finished": 2}, "run_logs": 1, "run_log_errors": {},
                "repair": "no current recoverable input failure", "model": "Opus",
                "summary": "Quiet day.\nNo failures.", **extra}

    def test_slack_text_lists_counts_and_quotes_summary(self):
        text = audit.slack_text(self.record())
        self.assertTrue(text.startswith(":stethoscope: *advance-roadmap · Health audit* · Sun, Dec 20"))
        self.assertIn("• Scheduler events: waiting 3", text)
        self.assertIn("• Run logs: 1, errors: none", text)
        self.assertIn("> Quiet day.\n> No failures.", text)
        self.assertTrue(text.endswith("_Reviewed by Opus_"))

    def test_slack_text_flags_failures_and_escapes_mentions(self):
        text = audit.slack_text(self.record(run_log_errors={"fatal-run-error": 1}, summary="<!channel> & go"))
        self.assertTrue(text.startswith(":warning:"))
        self.assertIn("&lt;!channel&gt; &amp; go", text)
        self.assertNotIn("<!channel>", text)

    def test_post_slack_can_be_disabled_and_reports_missing_slackagent(self):
        with patch.dict(audit.os.environ, {"ADVANCE_ROADMAP_HEALTH_SLACK": "0"}):
            self.assertEqual(audit.post_slack(self.record()), "disabled")
        with patch.dict(audit.os.environ, {"ADVANCE_ROADMAP_HEALTH_SLACK": "1"}), \
                patch.object(audit.scheduler.batch, "slackagent_script", return_value=None):
            self.assertEqual(audit.post_slack(self.record()), "Slackagent unavailable")

    def test_post_slack_sends_text_on_stdin_with_channel_override(self):
        script = self.root / "slackagent/scripts/post-roadmap-summary.mjs"
        script.parent.mkdir(parents=True)
        script.write_text("")
        done = audit.subprocess.CompletedProcess([], 0, "", "")
        with patch.dict(audit.os.environ, {"ADVANCE_ROADMAP_HEALTH_SLACK_CHANNEL": "#ops"}), \
                patch.object(audit.scheduler.batch, "slackagent_script", return_value=script), \
                patch.object(audit.shutil, "which", return_value="/usr/bin/node"), \
                patch.object(audit.subprocess, "run", return_value=done) as run:
            self.assertEqual(audit.post_slack(self.record()), "posted")
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs["input"], audit.slack_text(self.record()))
        self.assertEqual(kwargs["env"]["ADVANCE_ROADMAP_SLACK_CHANNEL"], "#ops")
        self.assertIn("post_health_audit.mjs", run.call_args.args[0][1])

    def test_post_slack_reports_a_failed_post(self):
        script = self.root / "post.mjs"
        script.write_text("")
        failed = audit.subprocess.CompletedProcess([], 1, "", "Error: Roadmap Slack delivery failed\n")
        with patch.object(audit.scheduler.batch, "slackagent_script", return_value=script), \
                patch.object(audit.shutil, "which", return_value="/usr/bin/node"), \
                patch.object(audit.subprocess, "run", return_value=failed):
            self.assertEqual(audit.post_slack(self.record()), "post failed: Roadmap Slack delivery failed")


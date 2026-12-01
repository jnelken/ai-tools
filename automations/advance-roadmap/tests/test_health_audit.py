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

#!/usr/bin/env python3
"""Review yesterday's roadmap scheduler activity and retry recoverable input failures."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

import scheduler  # Loads the shared roadmap helpers.
import procrun
import workqueue


ROOT = Path.home() / ".claude/automations/advance-roadmap"
TOOLS = Path(os.environ.get("AI_TOOLS_HOME", Path.home() / ".ai-tools"))
OUTCOMES = {
    "waiting", "controller-active", "held", "disabled", "worker-active",
    "no-eligible-work", "snapshot-unavailable", "waiting-for-quota",
    "workspace-unavailable", "unit-finished",
}


def yesterday_activity(root, day):
    logs = root / "logs"
    ticks = Counter()
    for name in ("quota-scheduler.out.log", "quota-scheduler.err.log"):
        path = logs / name
        if not path.is_file():
            continue
        with path.open(errors="replace") as stream:
            for line in stream:
                if not line.startswith(day.isoformat() + "T") or " " not in line:
                    continue
                event = line.split(" ", 1)[1].strip()
                if event in OUTCOMES:
                    ticks[event] += 1
                elif event.startswith("linear-snapshot-unavailable:"):
                    ticks["linear-snapshot-error"] += 1
                elif event.startswith("quota scheduler error:"):
                    ticks["scheduler-error"] += 1
    run_logs = list(logs.glob(f"run-{day:%Y%m%d}-*.log"))
    run_errors = Counter()
    for log in run_logs:
        with log.open(errors="replace") as stream:
            for line in stream:
                if line.startswith("linear: snapshot FAILED"):
                    run_errors["linear-snapshot-error"] += 1
                elif re.fullmatch(r"=== worker exit=[1-9]\d* ===\s*", line):
                    run_errors["nonzero-worker-exit"] += 1
                elif line.startswith("FATAL:") or (line.startswith("=== advance-roadmap ") and ": FATAL " in line):
                    run_errors["fatal-run-error"] += 1
    attempts = Counter()
    db = root / "workqueue.sqlite3"
    if db.is_file():
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
            prefix = day.strftime("%Y%m%d")
            for outcome, count in connection.execute(
                "SELECT outcome, COUNT(*) FROM attempts WHERE stamp LIKE ? GROUP BY outcome", (prefix + "-%",)
            ):
                bucket = outcome if outcome and re.fullmatch(r"[a-z][a-z-]{0,40}", outcome) else "unrecorded"
                attempts[bucket] += count
    return {"dated_scheduler_events": dict(ticks), "attempt_outcomes": dict(attempts),
            "run_logs": len(run_logs), "run_log_errors": dict(run_errors)}


def repair_inputs(root):
    if not (root / "workqueue.sqlite3").is_file():
        return "scheduler database missing"
    if scheduler.batch.shared.session_held(root):
        return "scheduler held"
    # Use the same controller lock as the quota tick so the scheduler cannot replace
    # the snapshot or wake time while this audit is repairing them.
    with (root / "run.lock.f").open("a") as lock:
        try:
            fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "scheduler already active"
        with workqueue.Store(root) as store:
            if not store.get("quota_scheduler_enabled", False):
                return "scheduler disabled"
            schedule = store.get("quota_schedule", {})
            reason = schedule.get("reason")
            snapshot = workqueue.read(root / "scheduler-snapshot.json", {}) or {}
            need_linear = reason == "fresh Linear snapshot unavailable" or (
                reason == "no eligible work" and snapshot.get("truncated")
            )
            need_workspace = reason == "workspace service unavailable"
            if not (need_linear or need_workspace):
                return "no current recoverable input failure"
            source = "Linear" if need_linear else "workspace service"
            try:
                if need_linear:
                    scheduler.refresh_snapshot(root, force=True)
                elif scheduler.batch.shared.py("workspaces.py", "available", timeout=30).returncode:
                    return f"{source} still unavailable"
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                return f"{source} still unavailable"
            # A Slack decision can update this setting even with the controller lock
            # held. Keep that wake-up, any new hold, and any disable in place.
            with store.db:
                store.db.execute("BEGIN IMMEDIATE")
                if ((root / "session-hold.json").exists()
                        or not store.get("quota_scheduler_enabled", False)
                        or store.get("quota_schedule", {}) != schedule):
                    return f"verified {source} recovery; scheduler state changed"
                updated = {**schedule, "wake_at": time.time(), "reason": f"{source} recovered"}
                store.db.execute("UPDATE settings SET value=? WHERE key='quota_schedule'",
                                 (json.dumps(updated),))
            return f"verified {source} recovery; requested recheck on next scheduler tick"


def review(activity):
    prompt = (
        "Review these advance-roadmap health metrics in at most four short sentences. "
        "Name operational failures, distinguish normal idle/quota states from failures, and "
        "suggest a concrete follow-up if needed. Use only this evidence. A scheduler unit can "
        "include multiple attempts, and blocked-no-item does not establish that the roadmap is "
        "empty. Missing dated events do not establish that the scheduler did not run.\n"
        + json.dumps(activity)
    )
    for name, command in (
        ("Opus", ["claude", "-p", "--model", "opus", prompt]),
        ("GPT-6.2 Sol", ["codex", "exec", "--model", "gpt-6.2-sol", "--skip-git-repo-check", prompt]),
    ):
        try:
            result = procrun.run(
                [str(TOOLS / "bin/agent-run"), "--profile", "runtime/text", "--", *command],
                cwd="/private/tmp", timeout=150,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and result.stdout.strip():
            return {"model": name, "summary": result.stdout.strip()[:4000]}
    return {"model": None, "summary": "Both review models were unavailable. See the recorded checks."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--dry-run", action="store_true", help="inspect without repair, models, or a completion record")
    args = parser.parse_args()
    today = datetime.now().astimezone().date()
    day = today - timedelta(days=1)
    root = args.root.resolve()
    if args.dry_run:
        print(json.dumps({"reviewed_day": str(day), **yesterday_activity(root, day)}, indent=2))
        return
    directory = root / "health"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = directory / f"{today}.json"
    with (directory / "audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if result.exists():
            print(f"Already reviewed {day}: {result}")
            return
        activity = {"reviewed_day": str(day), **yesterday_activity(root, day),
                    "repair": repair_inputs(root)}
        record = {**activity, **review(activity), "finished_at": datetime.now().astimezone().isoformat()}
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as staged:
            json.dump(record, staged, indent=2)
            staged.write("\n")
        Path(staged.name).replace(result)
        print(f"Reviewed {day}: {result}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Submit and retry exact workspace reap jobs on the owning Paradev host."""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".claude/state/reap-jobs"
RETRY_SECONDS = 300
MAX_AGE_SECONDS = 30 * 86400
SIGNOFF_SECONDS = 5
RECEIPT_SECONDS = 15
PENDING = {"queued", "waiting"}
# A forwarded job is still open: the owning host decides the outcome, so keep asking it.
POLLED = PENDING | {"forwarded"}
RECEIPT = "REAP_JOB_ACCEPTED"
STATUS_LINE = "REAP_JOB_STATUS"
# An agent that has not signed off yet, or an unfinished turn, settles by itself or after a
# nudge, so these blocks are rechecked (slowly) instead of ending the job.
SETTLING_BLOCKS = ("active follow-up or pending decision", "incomplete turn or pending input")
SETTLING_RETRY_SECONDS = 1800


def run(*args, timeout=30):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def result(status, reason, retryable=False):
    return {"status": status, "reason": reason, "retryable": retryable}


def save(job):
    path = STATE / (job["id"] + ".json")
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE, delete=False) as out:
        temp_path = Path(out.name)
        try:
            json.dump(job, out)
            out.flush()
            os.fsync(out.fileno())
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def load(job_id):
    return json.loads((STATE / (job_id + ".json")).read_text())


@contextlib.contextmanager
def job_lock(job_id, *, wait=False):
    with (STATE / (job_id + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def reap_command(job):
    command = [sys.executable, str(HERE / "reap.py"), "--workspace", job["workspace"],
               "--expected-head", job["head"]]
    if job["repo"]:
        command += ["--expected-pr", f"{job['repo']}#{job['pr']}"]
    if job["caller"]:
        command += ["--caller-terminal", job["caller"]]
    if job.get("watcher"):
        command += ["--watcher-terminal", job["watcher"], "--watcher-since", str(job["created"])]
    if job["watch"]:
        command.append("--automatic")
    return command


def reap(job, *, check=False):
    command = reap_command(job) + (["--check"] if check else [])
    try:
        process = run(*command, timeout=90)
    except subprocess.TimeoutExpired:
        return result("failed", "reap outcome unconfirmed after timeout. Inspect before retrying.")
    try:
        verdict = json.loads(process.stdout)
    except ValueError:
        return result("failed", "reaper did not return a verdict")
    if not isinstance(verdict, dict) or not verdict.get("status"):
        return result("failed", "reaper returned an incomplete verdict")
    if verdict["status"] in {"eligible", "reaped"} and (process.returncode or verdict.get("ok") is not True):
        return result("failed", "reaper did not verify success")
    return verdict


def wait_for_signoff(job):
    for _ in range(5):
        process = run("superset", "snapshot", "--workspace", job["workspace"], "--json")
        if process.returncode:
            return result("waiting", "current workspace state unavailable", True)
        workspace = next((w for w in json.loads(process.stdout).get("workspaces", [])
                          if w.get("id") == job["workspace"]), None)
        if workspace is None or not isinstance(workspace.get("terminals"), list):
            return result("waiting", "current workspace terminal snapshot is incomplete", True)
        terminal = next((t for t in workspace["terminals"]
                         if t.get("id") == job["caller"]), None)
        state = ((terminal or {}).get("agent") or {}).get("state")
        if state == "idle" or terminal is None:
            return None
        if state not in {"working", "starting"}:
            return result("blocked", "the submitting terminal needs input or its state is unknown")
        time.sleep(1)
    return result("waiting", "the submitting session has not finished its turn", True)


def run_local(job):
    if job["repo"]:
        n = str(job["pr"])
        process = run("gh", "pr", "view", n, "--repo", job["repo"], "--json", "state")
        if process.returncode:
            return result("waiting", f"could not read {job['repo']}#{n}", True)
        state = json.loads(process.stdout).get("state")
        if state == "OPEN" and job["watch"]:
            return result("waiting", f"{job['repo']}#{n} is still open", True)
        if state != "MERGED":
            return result("blocked", f"{job['repo']}#{n} has state {state or 'unknown'}")
    if job["caller"]:
        blocker = wait_for_signoff(job)
        if blocker:
            return blocker
    return reap(job)


def submission_args(job):
    argv = ["receive", "--workspace", job["workspace"], "--expected-head", job["head"]]
    if job["repo"]:
        argv += ["--repo", job["repo"], "--pr", str(job["pr"])]
    if job["watch"]:
        argv.append("--watch")
    return argv


def remote_status(job, target, terminal):
    """The owning host's own verdict for a forwarded job, from its terminal output."""
    expected = identity(dict(job, host="local"))
    proc = run("superset", "terminals", "create", *target, "--cwd", "/", "--command",
               'exec python3 "$HOME/.ai-tools/automations/reap-sswts/jobs.py" status --brief ' + expected,
               "--json")
    if proc.returncode:
        return None
    poll = json.loads(proc.stdout).get("terminalId")
    if not poll:
        return None
    verdict = None
    for _ in range(5):
        text = run("superset", "terminals", "read", *target, "--terminal", poll,
                   "--max-lines", "24", "--json")
        if text.returncode == 0:
            for line in json.loads(text.stdout).get("text", "").splitlines():
                parts = line.strip().split(" ", 3)
                if len(parts) >= 3 and parts[0] == STATUS_LINE and parts[1] == expected:
                    verdict = (parts[2], parts[3] if len(parts) > 3 else "")
        if verdict:
            break
        time.sleep(1)
    run("superset", "terminals", "close", *target, "--terminal", poll)
    return verdict


def poll_remote(job):
    target = ["--host", job["host"], "--workspace", job["workspace"]]
    verdict = remote_status(job, target, job.get("transport"))
    if verdict is None:
        return result("forwarded", "owning host status unavailable, will ask again")
    status, reason = verdict
    if status == "missing":
        job.pop("transport", None)
        return result("waiting", "owning host lost the job; resubmitting", True)
    if status in {"reaped", "blocked", "failed"}:
        return result(status, f"owning host: {reason}".strip(": "))
    return result("forwarded", f"owning host job is {status}: {reason}".strip(": "))


def forward(job):
    if job["status"] == "forwarded":
        return poll_remote(job)
    target = ["--host", job["host"], "--workspace", job["workspace"]]
    terminal = job.get("transport")
    if not terminal:
        command = ('exec python3 "$HOME/.ai-tools/automations/reap-sswts/jobs.py" '
                   + shlex.join(submission_args(job)))
        proc = run("superset", "terminals", "create", *target, "--cwd", "/",
                   "--command", command, "--json")
        if proc.returncode:
            error = proc.stderr.casefold()
            if "host is not online" in error or "host is offline" in error:
                return result("waiting", "owning host is offline", True)
            if "workspace not found" in error:
                return result("blocked", "workspace was not found on the owning host")
            return result("waiting", "owning host could not start the reap submission", True)
        terminal = json.loads(proc.stdout).get("terminalId")
        if not terminal:
            return result("waiting", "owning host did not return a submission terminal", True)
        job["transport"] = terminal
        save(job)
    expected = identity(dict(job, host="local"))
    for _ in range(5):
        proc = run("superset", "terminals", "read", *target,
                   "--terminal", terminal, "--max-lines", "24", "--json")
        if proc.returncode:
            break
        text = json.loads(proc.stdout).get("text", "")
        if any(line.strip() == f"{RECEIPT} {expected}" for line in text.splitlines()):
            closed = run("superset", "terminals", "close", *target, "--terminal", terminal)
            note = "" if closed.returncode == 0 else " (submission terminal close unconfirmed)"
            return result("forwarded", f"owning host accepted job {expected}{note}")
        time.sleep(1)
    # After a lost reply, retry the same idempotent submission from a fresh terminal.
    run("superset", "terminals", "close", *target, "--terminal", terminal)
    job.pop("transport", None)
    return result("waiting", "owning host did not confirm the reap submission", True)


def run_job(job_id):
    with job_lock(job_id) as acquired:
        if not acquired:
            return
        job = load(job_id)
        now = time.time()
        if job["status"] not in POLLED or job["next"] > now:
            return
        if now - job["created"] >= MAX_AGE_SECONDS:
            verdict = result("blocked", f"reap request expired. Last result was {job['reason']}")
        else:
            try:
                verdict = run_local(job) if job["host"] == "local" else forward(job)
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                verdict = result("waiting", f"reap check unavailable ({type(error).__name__})", True)
        settling = (verdict["status"] == "blocked" and not verdict.get("retryable")
                    and any(text in verdict.get("reason", "") for text in SETTLING_BLOCKS))
        if settling:
            verdict = dict(verdict, retryable=True)
        job.update(status="waiting" if verdict.get("retryable") else verdict["status"],
                   reason=verdict.get("reason") or verdict["status"],
                   next=now + (SETTLING_RETRY_SECONDS if settling else RETRY_SECONDS))
        for field in ("branch", "recovery_ref", "recovery_log"):
            if verdict.get(field):
                job[field] = verdict[field]
        save(job)
        print(f"{job_id} {job['status']} {job['reason']}", flush=True)


def identity(job):
    fields = [job[key] for key in ("host", "workspace", "head", "repo", "pr", "watch", "caller")]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:24]


def build_job(args, parser):
    if args.current:
        if args.workspace or args.expected_head or args.host != "local":
            parser.error("--current uses the workspace, HEAD and host of this session")
        args.workspace = os.environ.get("SUPERSET_WORKSPACE_ID")
        if not args.workspace:
            parser.error("--current requires the current workspace ID")
        workspace = run("superset", "workspaces", "get", args.workspace, "--local", "--json")
        checkout = run("git", "rev-parse", "--show-toplevel")
        if workspace.returncode or checkout.returncode:
            parser.error("could not verify the current worktree")
        metadata = json.loads(workspace.stdout)
        worktree = metadata.get("worktreePath")
        if (metadata.get("id") != args.workspace or metadata.get("type") != "worktree" or
                not worktree or Path(worktree).resolve() != Path(checkout.stdout.strip()).resolve()):
            parser.error("current workspace does not match this Git worktree")
        args.expected_head = run("git", "rev-parse", "--verify", "HEAD").stdout.strip()
    try:
        workspace = str(uuid.UUID(args.workspace or ""))
    except ValueError:
        parser.error("an exact workspace UUID is required")
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", args.expected_head or ""):
        parser.error("the full expected local HEAD is required")
    if args.host != "local" and not re.fullmatch(r"[0-9a-f]{32}", args.host):
        parser.error("use the owning Paradev host ID or local")
    if ((args.repo is None) != (args.pr is None) or
            (args.repo and (not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo, re.ASCII) or args.pr < 1)) or
            (args.watch and args.repo is None)):
        parser.error("use --repo OWNER/REPO with --pr N; --watch requires both")
    caller = None
    if args.close_current:
        if not args.current or args.watch:
            parser.error("--close-current requires --current and a completed PR")
        try:
            caller = str(uuid.UUID(os.environ.get("SUPERSET_TERMINAL_ID", "")))
        except ValueError:
            parser.error("--close-current requires the current terminal ID")
    job = dict(host=args.host, workspace=workspace, head=args.expected_head,
               repo=args.repo, pr=args.pr, watch=args.watch, caller=caller)
    job["id"] = identity(job)
    # A watch registered from the worktree's own tab speaks for that tab once the PR merges,
    # if nothing is typed into it afterwards (terminal_policy.watch_released). Not part of
    # the identity, so a resubmission from the same workspace finds the existing job.
    if args.watch and args.current:
        try:
            job["watcher"] = str(uuid.UUID(os.environ.get("SUPERSET_TERMINAL_ID", "")))
        except ValueError:
            pass
    return job


def submit(job, *, receive=False):
    # Only the current session can authorize closing its own tab. Show a concrete
    # blocker before it signs off, then run the same checks again in the worker.
    if job["caller"]:
        preflight = reap(job, check=True)
        if not preflight.get("ok"):
            print(json.dumps(preflight))
            return 1
    timestamp = time.time()
    delay = SIGNOFF_SECONDS if job["caller"] else RECEIPT_SECONDS if receive else 0
    job_id = job["id"]
    with job_lock(job_id, wait=True):
        try:
            previous = load(job_id)
        except FileNotFoundError:
            previous = {}
        if previous.get("status") in PENDING | {"reaped", "forwarded"}:
            job = previous
        else:
            job.update(created=timestamp, next=timestamp + delay,
                       status="queued", reason="reap job accepted")
            if previous.get("transport"):
                job["transport"] = previous["transport"]
            save(job)
            with (STATE / "worker.log").open("a") as log:
                subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "run", job_id,
                     "--delay", str(delay)],
                    cwd="/", start_new_session=True, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=log,
                )
    if receive:
        print(f"{RECEIPT} {job_id}", flush=True)
    else:
        print(json.dumps(job))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("submit", "receive"):
        command = commands.add_parser(action)
        command.add_argument("--workspace")
        command.add_argument("--expected-head")
        command.add_argument("--repo")
        command.add_argument("--pr", type=int)
        command.add_argument("--watch", action="store_true")
        if action == "submit":
            command.add_argument("--host", default="local")
            command.add_argument("--current", action="store_true")
            command.add_argument("--close-current", action="store_true")
        else:
            command.set_defaults(host="local", current=False, close_current=False)
    command = commands.add_parser("run")
    command.add_argument("id")
    command.add_argument("--delay", type=int, choices=(0, SIGNOFF_SECONDS, RECEIPT_SECONDS), default=0)
    command = commands.add_parser("status")
    command.add_argument("id")
    command.add_argument("--brief", action="store_true")
    commands.add_parser("run-due")
    args = parser.parse_args()
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.action in {"submit", "receive"}:
        try:
            return submit(build_job(args, parser), receive=args.action == "receive")
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            print(json.dumps(result("failed", f"could not submit reap job ({type(error).__name__})")))
            return 1
    if args.action == "run-due":
        due = []
        for path in STATE.glob("*.json"):
            try:
                job = load(path.stem)
            except (OSError, ValueError) as error:
                print(f"{path.stem} failed reading reap job ({type(error).__name__})", file=sys.stderr)
                continue
            if job["status"] in POLLED and job["next"] <= time.time():
                due.append((job["next"], path.stem))
        for _, job_id in sorted(due)[:20]:
            run_job(job_id)
        return 0
    if not re.fullmatch(r"[0-9a-f]{24}", args.id):
        parser.error("an exact job ID is required")
    if args.action == "status" and args.brief:
        try:
            job = load(args.id)
            print(f"{STATUS_LINE} {args.id} {job['status']} {job['reason'][:60]}", flush=True)
        except (OSError, ValueError):
            print(f"{STATUS_LINE} {args.id} missing", flush=True)
        return 0
    if args.action == "status":
        try:
            print(json.dumps(load(args.id)))
        except (OSError, ValueError):
            print(json.dumps(result("failed", "reap job could not be read on this host")))
            return 1
    else:
        time.sleep(args.delay)
        run_job(args.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

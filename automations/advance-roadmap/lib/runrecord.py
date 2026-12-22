#!/usr/bin/env python3
"""The one structured record per advance-roadmap run, and the alert built on it.

run.sh calls `append` exactly once per run — every skip path, the normal end, and
an EXIT trap for aborts — so runs.jsonl has a row even when an agent crashed or
was killed before reporting. Outcomes come from exit codes run.sh observed and
from result files the agents wrote; nothing here reads the run log.

  runrecord.py --root R append --stamp S --status ran|skipped-backoff|skipped-quota|skipped-lock|skipped-unchanged|skipped-superset|skipped-claimed|aborted
               [--detail TEXT] [--orch-provider P] [--orch-exit N] [--orch-result FILE]
               [--worker-status FILE] [--worker-result FILE] [--usage-log FILE] [--quota-gates FILE] [--exit N]
  runrecord.py --root R alert        # prints a Slack line when the error streak warrants one
"""
import argparse
import fcntl
import hashlib
import json
import os
import socket
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tokens  # noqa: E402

# dispatch-rejected: run.sh refused the planner's assignment, so nothing was checked or shipped.
ERROR_OUTCOMES = ("error", "failed", "incomplete", "shipped-deploy-failed", "dispatch-rejected")
SKIP_OUTCOMES = ("skipped-backoff", "skipped-quota", "skipped-lock", "skipped-unchanged", "skipped-superset",
                 "skipped-claimed")
# A provider's usage ran out mid-run (planner banner, every worker over its gate or limited).
# Not a tooling failure: it neither counts toward nor breaks an error streak, and never alerts.
QUOTA_OUTCOMES = ("quota-paused",)
# Alert on the 2nd consecutive error, then again every 4 more (~8h at the 2h cadence).
ALERT_FIRST, ALERT_EVERY = 2, 4


def load_json(path):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def work_id(plan):
    repo, item, action = plan.get('repo'), plan.get('linear_id') or plan.get('item'), plan.get('action')
    if not repo or not item or action not in ('dispatch_worker', 'resume_worker'):
        return None
    return hashlib.sha256(json.dumps([repo, item], ensure_ascii=False).encode()).hexdigest()[:32]


def json_lines(path):
    try:
        with open(path, encoding='utf-8') as stream:
            for line in stream:
                try:
                    value = json.loads(line)
                    if isinstance(value, dict):
                        yield value
                except ValueError:
                    continue
    except OSError:
        return


def stamp_epoch(stamp):
    try:
        return datetime.strptime(stamp, "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return None


def no_work_report(orch, snapshot, target):
    """Describe the scoped snapshot and planner's reasons without inferring missing data."""
    repo = target or orch.get("repo")
    complete = (isinstance(snapshot, dict) and snapshot.get("ok") is True
                and snapshot.get("truncated") is False and isinstance(snapshot.get("issues"), list))
    assessment = {"status": "unknown", "repo": repo, "unfinished_count": None}
    if repo and complete:
        issues = snapshot["issues"]
        # Malformed rows cannot prove an empty backlog.
        if all(isinstance(i, dict) and isinstance(i.get("labels"), list)
               and isinstance(i.get("state_type"), str) for i in issues):
            count = sum(1 for i in issues if f"repo/{repo}" in i["labels"]
                        and i["state_type"] not in ("completed", "canceled"))
            assessment.update(status="unfinished" if count else "empty", unfinished_count=count)
    if assessment["status"] == "unfinished":
        headline = f"{repo}: {assessment['unfinished_count']} unfinished repo-labeled Linear ticket(s) remain."
    elif assessment["status"] == "empty":
        headline = f"{repo}: no unfinished repo-labeled Linear tickets in the snapshot."
    else:
        headline = "Unfinished Linear backlog could not be verified for this run."
    reasons = [s.strip() for s in (orch.get("considered") or []) if isinstance(s, str) and s.strip()]
    for blocker in (orch.get("blockers") or []):
        if isinstance(blocker, dict) and blocker.get("detail"):
            reasons.append(": ".join(filter(None, [blocker.get("linear_id"), blocker["detail"]])))
    summary = (orch.get("summary") or "").strip()
    lines = [headline]
    if summary:
        lines.append(summary)
    lines.extend(f"• {reason}" for reason in dict.fromkeys(reasons))
    return assessment, "\n".join(lines)


def derive(a, orch, wstatus, wresult):
    """(outcome, detail) from what run.sh observed plus what the agents wrote."""
    if a.status in SKIP_OUTCOMES:
        return a.status, a.detail or ""
    if a.status == "aborted":
        return "incomplete", a.detail or f"run.sh exited {a.exit} before finishing"

    action = (orch or {}).get("action") or ""
    if orch is None:
        return "error", "orchestrator result unreadable"
    perr = orch.get("planner_error") or {}
    if perr.get("kind") == "quota":
        reset = f", resets {perr['reset_at']}" if perr.get("reset_at") else ""
        return "quota-paused", f"planner {perr.get('provider') or '?'} hit its usage limit{reset}; nothing dispatched"
    if orch.get("parse_error"):
        return "error", f"orchestrator: {orch['parse_error']}"

    w_exit = (wstatus or {}).get("exit")
    if wstatus is None:
        return "error", "worker.sh left no status"
    if wstatus.get("fatal"):
        return "error", f"worker.sh: {wstatus['fatal']}"
    lifecycle = wstatus.get('lifecycle') or {}
    if lifecycle.get('forced'):
        return 'yielded', f"worker stopped by {lifecycle.get('reason') or 'signal'}; continuation retained"
    # A leased provider can hit a live limit and stop without writing a result: worker.sh
    # records it as `used` so the batch does not spend an unleased fallback. Preserve that
    # quota pause instead of treating its non-zero exit as a worker crash.
    if w_exit not in (0, None) and not wresult:
        used = wstatus.get("used")
        if used and any(limit.get("provider") == used and limit.get("state") == "limited"
                        for limit in wstatus.get("limited") or () if isinstance(limit, dict)):
            return "quota-paused", f"worker {used} hit its usage limit; no unleased fallback was used"
    if not wstatus.get("used"):
        if wstatus.get("limited") and not wstatus.get("missing"):
            names = ", ".join(l.get("provider") or "?" for l in wstatus["limited"])
            return "quota-paused", f"every worker provider was over its usage gate or limited ({names})"
        return "error", "every worker provider was limited or missing"

    if wresult:
        o = wresult.get("outcome") or ""
        if o == "bookkeeping":
            token = orch.get("outcome_token") or "blocked-no-item"
            return token, (wresult.get("summary") or "")[:200] if token == "dispatch-rejected" else ""
        if o == "blocked-branch-left":
            return "blocked", wresult.get("summary", "")[:200]
        if o == "limit_hit":
            return "quota-paused", f"worker hit a limit: {wresult.get('limit_text') or '?'}"
        if o in ("shipped", "failed", "archive-only", "yielded"):
            return o, ""
        if o == "shipped-deploy-failed":
            d = wresult.get("deploy") or {}
            return o, f"deploy {d.get('status') or 'failed'}: {d.get('url') or '?'}"
        return "error", f"unknown worker outcome {o!r}"

    if w_exit not in (0, None):
        return "error", f"worker exited {w_exit} without a result"
    if action in ("dispatch_worker", "resume_worker"):
        return "incomplete", "worker exited 0 without writing a result"
    # Bookkeeping runs may legitimately skip the result file.
    return (orch.get("outcome_token") or "blocked-no-item"), "no worker result (bookkeeping)"


def quota_info(orch, wstatus, wresult):
    """Who ran out, when it resets and the CLI's own words — for a quota-paused run."""
    perr = (orch or {}).get("planner_error") or {}
    if perr.get("kind") == "quota":
        info = {"role": "orchestrator", "provider": perr.get("provider"), "reset_epoch": perr.get("reset_epoch"),
                "reset_at": perr.get("reset_at"), "cause": perr.get("limit_text"), "tried": perr.get("tried")}
        limits = [l for l in perr.get("limits") or [] if isinstance(l, dict)]
        if limits:
            info["providers"] = limits  # every planner that ran out, when one failed over to another
        return info
    # worker.sh wrote `usage.py quota-record --role worker` into its status: every worker provider.
    w = wstatus or {}
    quota = recorded_quota(w.get("quota"))
    if quota:
        return quota
    # No record (usage.py failed): rebuild it from the gates and limits worker.sh logged itself,
    # and still say who stopped and why.
    limit_hit = (wresult or {}).get("outcome") == "limit_hit"
    primary = (wresult.get("provider") or w.get("used")) if limit_hit else None
    quota = attempts_quota("worker", w.get("limited"), primary)
    if limit_hit:
        if quota is None or (primary and quota["provider"] != primary):
            quota = {"role": "worker", "provider": primary, "reset_epoch": None, "reset_at": None,
                     "cause": None, "providers": (quota or {}).get("providers", [])}
        quota["cause"] = quota["cause"] or wresult.get("limit_text")
    return quota


def recorded_quota(record):
    """A `usage.py quota-record` result as the row's quota, or None when nobody in it is out."""
    return record if isinstance(record, dict) and record.get("provider") else None


def attempts_quota(role, attempts, primary=None):
    """`usage.py quota-record`'s shape from only the attempts a lane saw ({provider, state,
    cause/reason, reset_epoch, reset_at}), or None when none names a provider. `provider` is
    `primary` when it is among them, else the one that frees up first."""
    seen = {}
    for a in attempts or ():
        if isinstance(a, dict) and a.get("provider"):
            seen[a["provider"]] = {
                "provider": a["provider"],
                "state": a.get("state") if a.get("state") in ("over", "limited") else "limited",
                "cause": a.get("cause") or a.get("reason"),
                "reset_epoch": a.get("reset_epoch"), "reset_at": a.get("reset_at")}
    out = list(seen.values())
    if not out:
        return None
    first = seen.get(primary)
    if first is None:
        resets = [p for p in out if isinstance(p["reset_epoch"], (int, float))]
        first = min(resets, key=lambda p: p["reset_epoch"]) if resets else out[0]
    if first["provider"] == primary:
        cause = first["cause"]
    else:
        cause = "; ".join(f"{p['provider']}: {p['cause'] or p['state']}" for p in out)
    return {"role": role, "provider": first["provider"], "reset_epoch": first["reset_epoch"],
            "reset_at": first["reset_at"], "cause": cause, "providers": out}


def read_reviews(worker_result_path):
    """Step 5b rounds, from the log review.sh writes beside the worker result."""
    if not worker_result_path:
        return []
    path = os.path.join(os.path.dirname(worker_result_path), "reviews.jsonl")
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []


def review_limits(reviews):
    """Every reviewer a limit banner stopped in Step 5b (provider, cause, reset), the latest per
    provider — straight from the review log, whatever happened to the shared usage file."""
    latest = {}
    for r in reviews:
        hits = r.get("limited") if isinstance(r, dict) else None
        for hit in hits if isinstance(hits, list) else ():
            if isinstance(hit, dict) and hit.get("provider"):
                latest[hit["provider"]] = hit
    return list(latest.values())


def cmd_append(a):
    orch = load_json(a.orch_result)
    wstatus = load_json(a.worker_status)
    wresult = load_json(a.worker_result)
    outcome, detail = derive(a, orch, wstatus, wresult)
    reviews = read_reviews(a.worker_result)
    if outcome in ("shipped", "shipped-deploy-failed") and a.expect_pr and not (wresult or {}).get("pr_url"):
        # Only a merged PR from the workspace counts on the leaderboard; flag a ship without one.
        detail = "shipped without a PR URL — not credited"
    if outcome in ("shipped", "shipped-deploy-failed") and not detail:
        if not reviews:
            detail = "merged without a logged review"
        elif reviews[-1].get("verdict") == "unavailable" or not reviews[-1].get("reviewer"):
            detail = "merged unreviewed: every reviewer was limited"
    started = stamp_epoch(a.stamp)
    now = time.time()
    w = wresult or {}
    o = orch or {}
    run_dir = os.path.join(a.root, 'runs', a.stamp)
    allocation = load_json(os.path.join(run_dir, 'batch-budget.json')) or {}
    continuation = load_json(os.path.join(run_dir, f"continuation-{(wstatus or {}).get('used')}.json"))
    lifecycle = (wstatus or {}).get('lifecycle')
    admissions = list(json_lines(os.path.join(run_dir, 'admission.jsonl')))
    incremental = None
    if allocation.get('phase'):
        active = (lifecycle or {}).get('elapsed_seconds')
        total = int(now - started) if started else None
        incremental = {'work_id': work_id(o), 'phase': allocation.get('phase'),
                       'job_override': allocation.get('job_override', False),
                       'continuation': continuation, 'lifecycle': lifecycle,
                       'admission': admissions[-1] if admissions else None,
                       'active_seconds': active,
                       'milestone': (w.get('summary') or '')[:500] if outcome == 'yielded'
                                    and (wstatus or {}).get('exit') == 0 else None,
                       'milestone_observed_by_seconds': active if outcome == 'yielded'
                                    and (wstatus or {}).get('exit') == 0 else None,
                       'waiting_and_other_seconds': max(0, total - active)
                       if total is not None and isinstance(active, (int, float)) else None}
    rec = {
        "stamp": a.stamp,
        "started_at": datetime.fromtimestamp(started).isoformat(timespec="seconds") if started else None,
        "finished_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "duration_s": int(now - started) if started else None,
        "status": a.status,
        "lane": a.lane,  # set when supervisor.py ran this as one of several parallel lanes
        # Which machine ran it, once schedulers run on more than one (ADR 0012).
        "host": os.environ.get("ADVANCE_ROADMAP_HOST") or socket.gethostname().split(".")[0],
        "outcome": outcome,
        "detail": detail,
        "exit": a.exit,
        "orchestrator": a.orch_provider or None,
        "orchestrator_exit": a.orch_exit,
        "action": o.get("action"),
        "worker": (wstatus or {}).get("used"),
        "worker_exit": (wstatus or {}).get("exit"),
        "worker_session": (wstatus or {}).get("session_id"),
        "incremental": incremental,
        "worker_result_source": w.get("_source") or ("agent" if wresult else None),
        "repo": a.repo or w.get("repo") or o.get("repo") or None,
        "assigned_repo": a.repo or None,
        "reported_repo": w.get("repo") or o.get("repo"),
        "item": w.get("item") or o.get("item"),
        "work_kind": o.get("work_kind") or "feature",
        "branch": w.get("branch") or o.get("branch"),
        "merge_commit": w.get("merge_commit"),
        # The merged PR (Superset credits it to the workspace the worker ran in).
        "pr_url": w.get("pr_url"),
        "linear_id": w.get("linear_id") or o.get("linear_id"),
        "review_rounds": len(reviews),
        "reviewer": reviews[-1].get("reviewer") if reviews else None,
        "review_strategy": reviews[-1].get("strategy") if reviews else None,
        "review_verdict": reviews[-1].get("verdict") if reviews else None,
        "review_sessions": [r["session_id"] for r in reviews if r.get("session_id")],
        "review_unresolved": (w.get("review") or {}).get("unresolved"),
        "review_limits": review_limits(reviews),
        # WORKER.md Step 5a: each added/edited test shown to fail without the change.
        "fail_first": w.get("fail_first") if isinstance(w.get("fail_first"), list) else None,
        "summary": ((o.get("summary") if w.get("provider") == "none" and w.get("outcome") == "bookkeeping"
                     else w.get("summary")) or o.get("summary") or "")[:1000],
        "slack_summary": (w.get("slack_summary") or "")[:400] or None,
        "quota": (quota_info(orch, wstatus, wresult) if outcome in QUOTA_OUTCOMES
                  else recorded_quota(load_json(a.quota_gates)) if outcome == "skipped-quota" else None),
        # Tokens this run spent, per (role, review round, model): see lib/tokens.py.
        "tokens": tokens.summarize(a.usage_log),
    }
    if outcome in ("blocked-no-item", "nothing-qualified"):
        rec["backlog"], rec["slack_summary"] = no_work_report(o, load_json(a.linear_snapshot), a.target_repo)
    path = os.path.join(a.root, "runs.jsonl")
    # Parallel lanes append concurrently; one writer at a time keeps every record whole.
    with open(path + ".lock", "w") as lk:
        fcntl.lockf(lk, fcntl.LOCK_EX)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    print(f"recorded {a.stamp}: {outcome}" + (f" ({detail})" if detail else ""))


def read_records(root):
    out = []
    try:
        with open(os.path.join(root, "runs.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def error_streak(records):
    """Consecutive error runs, newest first; skipped ticks and quota pauses are not evidence."""
    n = 0
    for r in reversed(records):
        if r.get("outcome") in SKIP_OUTCOMES + QUOTA_OUTCOMES:
            continue
        if r.get("outcome") in ERROR_OUTCOMES:
            n += 1
            continue
        break
    return n


def work_identity(record):
    """Unknown targets cannot be proven recovered by a later unrelated planner."""
    repo = record.get("repo")
    if not repo:
        return (None, record.get("stamp"))
    return (repo, record.get("linear_id") or record.get("branch") or record.get("item"))


def verified_recovery(records):
    # Keep outstanding work independent of the global arrival-order error streak:
    # a parallel lane's no-op, quota skip or unrelated success proves nothing about it.
    pending, alerted = {}, set()
    streak = 0
    recovery = None
    for record in records:
        outcome = record.get("outcome")
        if outcome in SKIP_OUTCOMES + QUOTA_OUTCOMES:
            continue
        recovery = None
        key = work_identity(record)
        if outcome in ERROR_OUTCOMES:
            pending[key] = pending.get(key, 0) + 1
            streak += 1
            if streak >= ALERT_FIRST:
                alerted.update(pending)
            continue
        streak = 0
        if not all(key) or outcome != "shipped" or record.get("worker_exit") != 0 or not record.get("worker"):
            continue
        count = pending.pop(key, 0)
        if count and key in alerted:
            recovery = (key, count, bool(pending))
        alerted.discard(key)
    return recovery


def alert_text(records):
    ran = [r for r in records if r.get("outcome") not in SKIP_OUTCOMES + QUOTA_OUTCOMES]
    if not ran:
        return ""
    streak = error_streak(records)
    last = ran[-1]
    if streak >= ALERT_FIRST and (streak - ALERT_FIRST) % ALERT_EVERY == 0:
        return (f"<!here> :rotating_light: advance-roadmap has failed {streak} runs in a row — "
                f"latest `{last['stamp']}`: {last.get('detail') or last.get('outcome')}")
    recovery = verified_recovery(ran)
    if recovery:
        key, count, remaining = recovery
        scope = key[0] + (f" · {key[1]}" if key[1] else "")
        suffix = "; other failed work remains unresolved" if remaining else ""
        runs = "run" if count == 1 else "runs"
        return (f":white_check_mark: advance-roadmap recovered {scope} after {count} failed {runs} — "
                f"`{last['stamp']}` verified shipped worker{suffix}")
    return ""


def cmd_alert(a):
    t = alert_text(read_records(a.root))
    if t:
        print(t)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    ap = sub.add_parser("append")
    ap.add_argument("--stamp", required=True)
    ap.add_argument("--status", required=True,
                    choices=("ran", "aborted") + SKIP_OUTCOMES)
    ap.add_argument("--detail", default="")
    ap.add_argument("--exit", type=int, default=None)
    ap.add_argument("--orch-provider", default="")
    ap.add_argument("--orch-exit", type=int, default=None)
    ap.add_argument("--orch-result", default="")
    ap.add_argument("--worker-status", default="")
    ap.add_argument("--worker-result", default="")
    ap.add_argument("--usage-log", default="")
    ap.add_argument("--quota-gates", default="",
                    help="usage.py quota-record output saved when the run skipped for quota")
    ap.add_argument("--repo", default="", help="target repo, including skips before planning")
    ap.add_argument("--lane", type=int, default=None)
    ap.add_argument("--linear-snapshot", default="")
    ap.add_argument("--target-repo", default="")
    ap.add_argument("--expect-pr", action="store_true",
                    help="the worker ran in a Superset workspace, so a ship must name its PR")
    sub.add_parser("alert")
    a = p.parse_args(argv)
    {"append": cmd_append, "alert": cmd_alert}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

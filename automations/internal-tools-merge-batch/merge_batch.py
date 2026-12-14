#!/usr/bin/env python3
"""Land internal-tools PRs together: one main push, one Koyeb deploy per slot.

Every push to Concentro-Inc/internal-tools main redeploys all services. launchd
ticks every five minutes, but slots are locked to :00/:15/:30/:45 by default.
Only ONE Mac (jake1) loads the plist: flock serializes local processes, not
machines. jake2 may enqueue because the label and SHA marker live on GitHub.

Order, under one blocking flock for real ticks:
  1. Finish a pending rollup before considering another slot. Wait for CI;
     revalidate members and reject failed, stale, or changed rollups. Verify
     delivery to main before reconciling. Our merge consumes this tick's slot,
     even with --now; a hand merge may fall through to a new slot.
  2. Cross a slot boundary (first tick only starts the clock), recording it
     before doing work. No boundary means no gh calls unless one was pending.
  3. List merge-queued PRs. Adopt hand-labeled PRs by writing a body marker.
     Wait for queuedAt <= latest boundary minus settleMin (default three).
  4. Revalidate state, draft, base, head, reviews and CI. Invalid/red PRs are
     dequeued with an explanation; transient errors and pending CI hold.
     Absent CI is green after settleMin since queuedAt (rollups: createdAt).
  5. Directly merge one survivor. For several, clone, merge oldest first,
     skip conflicts with one comment per head, and test/build the combined
     tree before pushing a rollup PR. Persist pending.state=creating before
     pushing, then open after PR creation; recover interrupted creation first.
     Its CI must pass on a later tick.
  5b. After a PR lands on main (direct merge, or a verified rollup member), queue
     its #pr-review post in cfg["postMerged"]. Every tick, before and after the
     slot work, drains that list through flush.py --post-merged, so the channel
     records what merged and a failed post retries without reposting.
  6. Pending rollups time out after 30 minutes. Failure closes the rollup,
     deletes its branch and keeps members queued for another slot; there is
     no automatic sequence of individual merges after a rollup failure.

    merge_batch.py enqueue <number or repository PR URL>
    merge_batch.py [--dry-run] [--now]
    merge_batch.py --status

enqueue writes/replaces only the hidden SHA/queuedAt marker, then labels the
PR. An unchanged labeled head keeps its original timestamp. --now skips slot
timing and its settle cutoff, never CI (including absent CI's age gate) or a pending
rollup. --dry-run performs only gh reads, previews a slot even if not due,
takes no lock and writes nothing.
--status prints config, queue, pending age and the next slot.

State: ~/.claude/state/merge-batch.json (slotMin, settleMin, lastSlotAt,
pending, notified, postMerged; unknown keys survive atomic replacement), merge-batch.lock.
Env: MERGE_BATCH_STATE_DIR overrides that directory at call time;
MERGE_BATCH_FLUSH overrides the flush.py used for the merged posts;
MERGE_BATCH_LOG_DIR overrides the pnpm failure-log directory
(~/.claude/automations/internal-tools-merge-batch/logs); MERGE_BATCH_NOW
supplies epoch seconds for deterministic tests. Subprocesses
get CI=true and GIT_TERMINAL_PROMPT=0; pnpm also gets mise/Homebrew in PATH
because script-automation launches python3 -I with launchd's limited PATH.
"""

import argparse
import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

REPO = "Concentro-Inc/internal-tools"
LABEL = "merge-queued"
DEFAULT_SLOT_MIN = 15
DEFAULT_SETTLE_MIN = 3
ROLLUP_TIMEOUT_MIN = 30
GH_TIMEOUT = 60
LONG_TIMEOUT = 1800
PNPM_LOG_KEEP = 10
POST_MAX_ATTEMPTS = 12  # one attempt per five-minute tick: about an hour before giving up
FLUSH = Path(__file__).resolve().parent.parent / "pr-review-batch" / "flush.py"
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
# (step name, label for logs, pnpm args). The root `pnpm test` runs every workspace's vitest suite at once,
# and that CPU contention times out healthy tests, so the test step is serial and gets one retry.
PNPM_STEPS = (
    ("install", "pnpm install --frozen-lockfile", ("install", "--frozen-lockfile")),
    ("test", "pnpm test", ("--recursive", "--workspace-concurrency=1", "--if-present", "test")),
    ("build", "pnpm run build", ("run", "build")),
)
MARKER_RE = re.compile(r"<!--[ \t\r\n]*merge-queued\s+sha\s*=\s*(\S+?)\s+queuedAt\s*=\s*(\S+?)\s*-->")
PR_URL_RE = re.compile(r"https://github\.com/Concentro-Inc/internal-tools/pull/([1-9]\d*)/?", re.I)


def log(msg):
    print(f"{dt.datetime.now():%F %T} {msg}", flush=True)


def now_epoch():
    return float(os.environ.get("MERGE_BATCH_NOW") or time.time())


def iso(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def state_dir():
    return Path(os.environ.get("MERGE_BATCH_STATE_DIR") or Path.home() / ".claude" / "state")


def log_dir():
    return Path(os.environ.get("MERGE_BATCH_LOG_DIR")
                or Path.home() / ".claude" / "automations" / "internal-tools-merge-batch" / "logs")


def read_config():
    try:
        with (state_dir() / "merge-batch.json").open(encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(cfg):
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".merge-batch.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
        os.replace(tmp, directory / "merge-batch.json")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def minutes(cfg, key, default):
    try:
        value = float(cfg.get(key, default))
        return max(value, 0) if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def slot_min(cfg):
    return minutes(cfg, "slotMin", DEFAULT_SLOT_MIN)


def settle_min(cfg):
    return minutes(cfg, "settleMin", DEFAULT_SETTLE_MIN)


def boundary_crossed(now, last, window_minutes):
    if window_minutes <= 0:
        return True
    if last is None:
        return False
    w = window_minutes * 60
    return int(now // w) > int(last // w)


def boundary(now, cfg):
    w = slot_min(cfg) * 60
    return (now // w) * w if w > 0 else now


def next_slot(now, cfg):
    w = slot_min(cfg) * 60
    at = (now // w + 1) * w if w > 0 else now
    return dt.datetime.fromtimestamp(at).astimezone().strftime("%Y-%m-%d %H:%M %Z")


def run(*cmd, input=None, cwd=None, timeout=GH_TIMEOUT):
    """CompletedProcess, or None on timeout / missing binary. Sole command runner."""
    env = dict(os.environ, CI="true", GIT_TERMINAL_PROMPT="0")
    if cmd[0] == "pnpm":
        env["PATH"] = f"{Path.home()}/.local/share/mise/shims:/opt/homebrew/bin:{env.get('PATH', '')}"
    try:
        return subprocess.run(cmd, input=input, cwd=cwd, timeout=timeout,
                              capture_output=True, text=True, env=env)
    except (subprocess.TimeoutExpired, OSError):
        return None


def err(res):
    if res is None:
        return "timed out or not found"
    return ((res.stdout or "") + "\n" + (res.stderr or "")).strip().replace("\n", " ")[-1000:] or "command failed"


def full_output(res):
    if res is None:
        return "timed out or not found"
    return (res.stdout or "") + (("\n" if res.stdout and res.stderr else "") + (res.stderr or ""))


def tail(text, size=300):
    return " ".join(ANSI_RE.sub("", text).split())[-size:] or "command failed"


def save_pnpm_log(step, stamp, attempts):
    """Write each failed attempt's full output; keep the newest PNPM_LOG_KEEP logs. Path, or None."""
    try:
        directory = log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"pnpm-{step}-{stamp}.log"
        path.write_text("".join(f"=== attempt {i} of pnpm {step} ===\n{text}\n" for i, text in enumerate(attempts, 1)),
                        encoding="utf-8")
        old = sorted(directory.glob("pnpm-*-*.log"), key=lambda f: (f.stat().st_mtime, f.name), reverse=True)
        for stale in old[PNPM_LOG_KEEP:]:
            stale.unlink(missing_ok=True)
        return path
    except OSError as ex:
        log(f"!!! could not save pnpm {step} log: {ex}")
        return None


def ok(res):
    return res is not None and res.returncode == 0


def pr_call(action, number, *args):
    return run("gh", "pr", action, str(number), "--repo", REPO, *args)


def view(number, fields):
    res = pr_call("view", number, "--json", fields)
    if ok(res):
        try:
            value = json.loads(res.stdout)
            if isinstance(value, dict) and all(k in value for k in fields.split(",")):
                return value
        except ValueError:
            pass
    log(f"hold #{number}: gh pr view: {err(res) if not ok(res) else 'bad JSON or missing fields'}")
    return None


def stack_member(number):
    """True/False for native-stack membership; None when the lookup failed transiently.
    gh pr merge (all this script's merges) is refused for stack members, so they are skipped.
    A repo without the native-stack schema fields has no members."""
    owner, name = REPO.split("/")
    query = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){"
             "pullRequest(number:$n){stackEntry{position}}}}")
    res = run("gh", "api", "graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}",
              "-F", f"n={number}")
    text = "" if res is None else (res.stderr or "") + (res.stdout or "")
    if re.search(r"doesn't exist on type|cannot query field|undefinedField", text, re.I):
        return False
    if not ok(res):
        return None
    try:
        pr = json.loads(res.stdout)["data"]["repository"]["pullRequest"]
        return pr["stackEntry"] is not None
    except (ValueError, KeyError, TypeError):
        return None


def marker(body):
    match = MARKER_RE.search(body or "")
    if match and parse_iso(match[2]) is not None:
        return {"sha": match[1], "queuedAt": match[2]}
    return None


def with_marker(body, sha, now):
    """Replace marker spans only: all other body bytes, including newlines, survive."""
    tag = f"<!-- merge-queued sha={sha} queuedAt={iso(now)} -->"
    if MARKER_RE.search(body):
        return MARKER_RE.sub(lambda _: tag, body)
    return body + "\n\n" + tag + "\n"


def edit_body(number, body):
    fd, path = tempfile.mkstemp(prefix="merge-batch-body-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(body)
        return pr_call("edit", number, "--body-file", path)
    finally:
        os.unlink(path)


def parse_pr(value):
    if re.fullmatch(r"[1-9]\d*", value):
        return int(value)
    match = PR_URL_RE.fullmatch(value)
    if match:
        return int(match[1])
    raise argparse.ArgumentTypeError(f"expected a PR number or https://github.com/{REPO}/pull/<number>")


def enqueue(number, expected_head=None):
    pr = view(number, "state,isDraft,baseRefName,headRefOid,body,title,labels")
    if pr is None:
        return 1
    if pr["state"] != "OPEN" or pr["isDraft"] or pr["baseRefName"] != "main":
        log(f"!!! cannot enqueue #{number}: requires an OPEN, non-draft PR targeting main")
        return 1
    if expected_head is not None and pr["headRefOid"] != expected_head:
        log(f"!!! cannot enqueue #{number}: head moved after review")
        return 1
    body = pr["body"] or ""
    tag = marker(body)
    labeled = any((x.get("name") if isinstance(x, dict) else x) == LABEL for x in pr["labels"])
    if not (tag and tag["sha"] == pr["headRefOid"] and labeled):
        res = edit_body(number, with_marker(body, pr["headRefOid"], now_epoch()))
        if not ok(res):
            log(f"!!! enqueue #{number}: body edit failed: {err(res)}")
            return 1
    if not labeled:
        res = pr_call("edit", number, "--add-label", LABEL)
        if not ok(res):
            log(f"!!! enqueue #{number}: adding label failed: {err(res)}")
            if "label" in err(res).lower() and any(x in err(res).lower() for x in ("not found", "does not exist", "could not resolve")):
                log(f"one-time fix: gh label create {LABEL} -R {REPO}")
            return 1
    log(f"Queued #{number}; next slot {next_slot(now_epoch(), read_config())}")
    return 0


def queued_prs():
    fields = "number,title,body,headRefOid,headRefName,isDraft,baseRefName,reviewDecision,url"
    res = run("gh", "pr", "list", "--repo", REPO, "--state", "open", "--label", LABEL,
              "--json", fields, "--limit", "100")
    if ok(res):
        try:
            prs = json.loads(res.stdout)
            if isinstance(prs, list) and all(isinstance(p, dict) and all(k in p for k in fields.split(",")) for p in prs):
                return prs
        except ValueError:
            pass
    log(f"!!! gh pr list: {err(res) if not ok(res) else 'bad JSON or missing fields'}")
    return None


def checks_gate(number, since, now, settle_seconds):
    """('green'|'fail'|'pending'|'error', reason); empty CI is green after settle."""
    empty_result = (("green", "no checks reported (no CI applies)") if now - since >= settle_seconds
                    else ("pending", "no checks reported (younger than settleMin)"))
    res = pr_call("checks", number, "--json", "bucket,name")
    if res is None:
        return "error", f"gh pr checks: {err(res)}"
    if "no checks reported" in (res.stderr + res.stdout).lower():
        return empty_result
    if res.returncode not in (0, 1, 8):
        return "error", f"gh pr checks: {err(res)}"
    try:
        checks = json.loads(res.stdout)
        if not isinstance(checks, list) or any(not isinstance(c, dict) or "bucket" not in c or "name" not in c for c in checks):
            raise ValueError
    except ValueError:
        return "error", f"gh pr checks: {err(res) if res.returncode else 'bad JSON'}"
    failing = sorted(str(c["name"]) for c in checks if c["bucket"] in ("fail", "cancel"))
    if failing:
        return "fail", f"checks failing ({', '.join(failing)})"
    if not checks:
        return empty_result
    if any(c["bucket"] not in ("pass", "skipping") for c in checks):
        return "pending", "checks pending"
    return "green", "all checks green"


def drop_notified(cfg, number):
    notified = cfg.setdefault("notified", {})
    for key in list(notified):
        if key.startswith(f"{number}:"):
            del notified[key]


def queue_merged_post(cfg, number, via=None):
    """Remember that a landed PR still has to be announced in #pr-review."""
    items = cfg.setdefault("postMerged", [])
    if not any(i.get("number") == number for i in items):
        items.append({"number": number, "via": via, "attempts": 0})
        write_config(cfg)


def drain_merged_posts(cfg):
    """Post each queued merged PR once; flush.py dedups, so a retry never double posts."""
    items = cfg.get("postMerged") or []
    if not items:
        return
    flush = os.environ.get("MERGE_BATCH_FLUSH") or str(FLUSH)
    keep = []
    for item in items:
        number, via = item["number"], item.get("via")
        cmd = [sys.executable, "-I", flush, "--post-merged", f"https://github.com/{REPO}/pull/{number}", "--landed"]
        if via:
            cmd += ["--note", f"Merged in rollup <https://github.com/{REPO}/pull/{via}|#{via}>"]
        res = run(*cmd, timeout=GH_TIMEOUT * 3)
        code = None if res is None else res.returncode
        if code == 0:
            log(f"posted merged #{number} to #pr-review")
            continue
        attempts = int(item.get("attempts", 0)) + 1
        if code == 2 or attempts >= POST_MAX_ATTEMPTS:
            log(f"!!! giving up on the #pr-review post for merged #{number}: "
                f"{'refused' if code == 2 else f'{attempts} failed attempts'}: {err(res)}")
            continue
        log(f"hold merged post #{number} (attempt {attempts}): {err(res)}")
        keep.append(dict(item, attempts=attempts))
    cfg["postMerged"] = keep
    if not keep:
        cfg.pop("postMerged")
    write_config(cfg)


def comment_once(cfg, number, sha, kind, text):
    key = f"{number}:{sha}"
    if cfg.setdefault("notified", {}).get(key) == kind:
        return
    res = pr_call("comment", number, "--body", f"merge-queue: {text}")
    if ok(res):
        cfg["notified"][key] = kind
        write_config(cfg)
    else:
        log(f"!!! comment #{number}: {err(res)}")


def remove_label(number):
    res = pr_call("edit", number, "--remove-label", LABEL)
    if not ok(res):
        log(f"!!! remove label #{number}: {err(res)}")
    return ok(res)


def revalidate(candidate, cfg, now):
    number = candidate["number"]
    pr = view(number, "state,isDraft,baseRefName,headRefOid,reviewDecision,headRefName,title,url")
    if pr is None:
        return "hold", "transient PR lookup error", None
    if pr["state"] in ("MERGED", "CLOSED"):
        return "finished", f"PR is {pr['state']}", pr
    if pr["state"] != "OPEN":
        return "hold", "unknown PR state", pr
    if pr["isDraft"]:
        return "dequeue", "PR is draft", pr
    if pr["baseRefName"] != "main":
        return "dequeue", "base is not main", pr
    if pr["headRefOid"] != candidate["marker"]["sha"]:
        return "dequeue", "head moved; re-run enqueue after CI is green on the new head", pr
    member = stack_member(number)
    if member is None:
        return "hold", "transient native-stack lookup error", pr
    if member:
        return "hold", "native-stack member: gh pr merge is unsupported; skipped (merge with gh stack merge or unstack it)", pr
    if pr["reviewDecision"] == "CHANGES_REQUESTED":
        return "dequeue", "review has CHANGES_REQUESTED", pr
    gate, reason = checks_gate(number, parse_iso(candidate["marker"]["queuedAt"]), now, settle_min(cfg) * 60)
    return ("eligible" if gate == "green" else "dequeue" if gate == "fail" else "hold"), reason, pr


def direct_merge(pr, cfg):
    number, sha = pr["number"], pr["headRefOid"]
    res = pr_call("merge", number, "--merge", "--match-head-commit", sha)
    if ok(res):
        remove_label(number)
        drop_notified(cfg, number)
        queue_merged_post(cfg, number)
        log(f"merged #{number} directly")
    else:
        log(f"!!! merge #{number} failed: {err(res)}")
        comment_once(cfg, number, sha, "merge-failed", f"merge failed on {sha}: {err(res)}; will retry next slot")


def build_rollup(prs, cfg, now):
    tmp = tempfile.mkdtemp(prefix="merge-batch-")
    repo = os.path.join(tmp, "repo")
    creating = False

    def command(*cmd, cwd=None):
        res = run(*cmd, cwd=cwd, timeout=LONG_TIMEOUT)
        if not ok(res):
            raise RuntimeError(f"{' '.join(cmd)}: {err(res)}")
        return res.stdout.strip()

    def git(*args):
        return command("git", "-C", repo, *args)

    try:
        command("gh", "repo", "clone", REPO, repo)
        git("fetch", "origin", "main")
        stamp = dt.datetime.fromtimestamp(boundary(now, cfg), dt.timezone.utc).strftime("%Y%m%d-%H%M")
        stem = f"rollup/{stamp}"
        branch, suffix = stem, 1
        while git("ls-remote", "--heads", "origin", f"refs/heads/{branch}"):
            suffix += 1
            branch = f"{stem}-{suffix}"
        git("checkout", "-b", branch, "origin/main")
        members = []
        for pr in prs:
            number, sha = pr["number"], pr["headRefOid"]
            git("fetch", "origin", f"pull/{number}/head")
            if git("rev-parse", "FETCH_HEAD") != sha:
                log(f"hold #{number}: fetched head moved; stays queued")
                continue
            res = run("git", "-C", repo, "merge", "--no-ff", "-m",
                      f"Merge #{number}: {pr['title']}", sha, timeout=LONG_TIMEOUT)
            if not ok(res):
                unmerged = git("diff", "--name-only", "--diff-filter=U")
                if not unmerged:
                    # No conflicted paths: the merge failed for another reason (identity, disk...),
                    # so it must not be blamed on the PR.
                    run("git", "-C", repo, "merge", "--abort")
                    raise RuntimeError(f"git merge #{number} failed without conflicts: {err(res)}")
                # Abort must succeed before another member can touch this tree.
                git("merge", "--abort")
                log(f"hold #{number}: merge conflict; stays queued")
                comment_once(cfg, number, sha, "conflict", "conflicts with the combined rollup; resolve and re-enqueue")
                continue
            members.append(pr)
        if not members:
            log("no members merged cleanly; no rollup")
            return
        if len(members) == 1:
            direct_merge(members[0], cfg)
            return
        for step, label, args in PNPM_STEPS:
            attempts = []
            for attempt in range(2 if step == "test" else 1):
                res = run("pnpm", *args, cwd=repo, timeout=LONG_TIMEOUT)
                if ok(res):
                    break
                attempts.append(full_output(res))
                if step == "test" and attempt == 0:
                    log(f"!!! {label} failed once; retrying")
            else:
                saved = save_pnpm_log(step, stamp, attempts)
                raise RuntimeError(f"{label} failed (full log: {saved or 'not saved'}): {tail(attempts[-1])}")
        head = git("rev-parse", "HEAD")
        cfg["pending"] = {"state": "creating", "rollupPr": None, "rollupBranch": branch, "headSha": head,
                          "members": [p["number"] for p in members],
                          "memberShas": {str(p["number"]): p["headRefOid"] for p in members},
                          "createdAt": iso(now)}
        write_config(cfg)
        creating = True
        git("push", "origin", branch)
        title = "Rollup: " + ", ".join(f"#{p['number']}" for p in members)
        body = ("Created by internal-tools-merge-batch; will be merged automatically once CI is green.\n\n"
                + "\n".join(f"- #{p['number']} {p['title']}" for p in members)
                + "\n\n<!-- merge-batch-rollup -->\n")
        body_path = os.path.join(tmp, "rollup.md")
        Path(body_path).write_text(body, encoding="utf-8")
        url = command("gh", "pr", "create", "--repo", REPO, "--base", "main", "--head", branch,
                      "--title", title, "--body-file", body_path)
        match = PR_URL_RE.fullmatch(url)
        if not match:
            raise RuntimeError(f"cannot parse created rollup URL: {url}")
        cfg["pending"].update(rollupPr=int(match[1]), state="open")
        write_config(cfg)
        log(f"created #{match[1]} {title}; waiting for rollup CI")
    except RuntimeError as ex:
        log(f"!!! rollup failed; members stay queued: {ex}")
        if creating:
            recover_creating(cfg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def delete_branch(pending):
    branch = quote(pending["rollupBranch"], safe="/")
    res = run("gh", "api", "-X", "DELETE", f"repos/{REPO}/git/refs/heads/{branch}")
    if ok(res) or (res is not None and any(x in err(res).lower() for x in
                                         ("404", "reference does not exist", "not found"))):
        return True
    log(f"!!! delete {pending['rollupBranch']}: {err(res)}")
    return False


def recover_creating(cfg, dry=False):
    """Recover the persisted intent after a dead creator, or a failed push/create."""
    pending = cfg["pending"]
    branch = pending["rollupBranch"]
    if dry:
        log(f"dry-run: would recover creating rollup {branch}")
        return
    res = run("gh", "pr", "list", "--repo", REPO, "--head", branch, "--state", "all",
              "--json", "number,state,headRefOid")
    try:
        prs = json.loads(res.stdout) if ok(res) else None
        if not isinstance(prs, list) or any(not isinstance(p, dict) or
                                          not all(k in p for k in ("number", "state", "headRefOid")) for p in prs):
            raise ValueError
    except ValueError:
        log(f"hold creating rollup {branch}: PR lookup: {err(res) if not ok(res) else 'bad JSON or missing fields'}")
        return
    if prs:
        pending.update(rollupPr=prs[0]["number"], state="open")
        write_config(cfg)
        log(f"adopted rollup #{pending['rollupPr']} for creating intent {branch}")
    elif delete_branch(pending):
        cfg.pop("pending")
        write_config(cfg)
        log(f"cleared creating rollup {branch}; members stay queued")


def reject_rollup(cfg, reason, dry):
    pending = cfg["pending"]
    number = pending["rollupPr"]
    if dry:
        log(f"dry-run: would comment, close rollup #{number}, delete {pending['rollupBranch']}: {reason}; members stay queued")
        cfg.pop("pending")
        return
    log(f"!!! rollup #{number}: {reason}; members stay queued")
    res = pr_call("comment", number, "--body", f"merge-queue: {reason}; closing rollup, members stay queued for another slot")
    if not ok(res):
        log(f"!!! comment rollup #{number}: {err(res)}")
    res = pr_call("close", number)
    if not ok(res):
        log(f"!!! close rollup #{number}: {err(res)}")
        return  # Never forget a rollup that might still be open.
    delete_branch(pending)
    cfg.pop("pending")
    write_config(cfg)


def delivery_problem(pending, rollup):
    """Return a reason, '' if delivered, or None on a transient compare error."""
    if rollup["baseRefName"] != "main":
        return f"base is {rollup['baseRefName']}, not main"
    problem = ""
    for number, sha in pending["memberShas"].items():
        res = run("gh", "api", f"repos/{REPO}/compare/main...{sha}", "--jq", ".status")
        if not ok(res):
            log(f"hold rollup #{pending['rollupPr']}: compare main...{sha}: {err(res)}")
            return None
        status = res.stdout.strip()
        if status not in ("behind", "identical"):
            problem = f"member #{number} saved SHA {sha} is not contained in main (compare: {status})"
    return problem


def reconcile(cfg, rollup, dry):
    """Own and hand merges must prove delivery here before any member mutation."""
    pending = cfg["pending"]
    problem = delivery_problem(pending, rollup)
    if problem is None:
        return None, set()
    if problem:
        text = (f"rollup #{pending['rollupPr']} not delivered: {problem}; members stay queued; "
                "clearing pending for this rare merged-rollup case, leaving its branch alone")
        if dry:
            log(f"dry-run: would report {text}")
        else:
            log(f"!!! {text}")
            res = pr_call("comment", pending["rollupPr"], "--body", f"merge-queue: {text}")
            if not ok(res):
                log(f"comment rollup #{pending['rollupPr']} failed: {err(res)}")
        cfg.pop("pending")
        if not dry:
            write_config(cfg)
        return False, set()
    complete = True
    reconciled = set()
    for number in pending["members"]:
        pr = view(number, "state,headRefOid,body,labels")
        if pr is None:
            complete = False
            continue
        sha = pending["memberShas"][str(number)]
        tag = marker(pr["body"])
        if pr["state"] == "OPEN" and tag and tag["sha"] != sha:
            key = f"{number}:{sha}"
            if cfg.get("notified", {}).get(key) != "new-generation":
                log(f"hold #{number}: newer enqueue generation wins; stays queued untouched")
                if not dry:
                    cfg.setdefault("notified", {})[key] = "new-generation"
            continue
        reconciled.add(number)
        if dry:
            log(f"dry-run: would remove label from #{number}")
            if pr["state"] == "OPEN":
                action = f"close with Merged via #{pending['rollupPr']}" if pr["headRefOid"] == sha else "comment that new commits require re-enqueue"
                log(f"dry-run: would {action} on #{number}")
            continue
        remove_label(number)
        if pr["state"] == "MERGED" or pr["headRefOid"] == sha:
            queue_merged_post(cfg, number, pending["rollupPr"])  # its saved commit is on main
        if pr["state"] == "OPEN":
            if pr["headRefOid"] == sha:
                res = pr_call("close", number, "--comment", f"Merged via #{pending['rollupPr']}")
                if not ok(res):
                    log(f"!!! reconcile #{number}: {err(res)}")
                    complete = False
            else:
                comment_once(cfg, number, pr["headRefOid"], "new-commits",
                             f"new commits were not part of rollup #{pending['rollupPr']}; re-run enqueue after CI is green")
    if complete:
        for number in pending["members"]:
            drop_notified(cfg, number)
        cfg.pop("pending")
        log(f"{'dry-run: would reconcile' if dry else 'reconciled'} rollup #{pending['rollupPr']}")
    if not dry:
        write_config(cfg)
    return True, reconciled


def process_pending(cfg, now, dry=False):
    """Return (outcome, reconciled members), or None while held/rejected."""
    pending = cfg["pending"]
    number = pending["rollupPr"]
    pr = view(number, "state,mergedAt,headRefOid,reviewDecision,baseRefName")
    if pr is None:
        return
    if pr["state"] == "MERGED":
        delivered, reconciled = reconcile(cfg, pr, dry)
        return ("undelivered" if delivered is False else "reconciled"), reconciled
    if pr["state"] == "CLOSED":
        log(f"!!! {'dry-run: would clear' if dry else 'clear'} rollup #{number} closed without merging; members stay queued")
        if not dry:
            delete_branch(pending)
        else:
            log(f"dry-run: would delete branch {pending['rollupBranch']}")
        cfg.pop("pending")
        if not dry:
            write_config(cfg)
        return
    if pr["state"] != "OPEN":
        log(f"hold rollup #{number}: unknown state")
        return
    if pr["baseRefName"] != "main":
        reject_rollup(cfg, "rollup base is not main", dry)
        return
    created = parse_iso(pending.get("createdAt"))
    if created is None or now - created >= ROLLUP_TIMEOUT_MIN * 60:
        reject_rollup(cfg, "30-minute timeout (or invalid createdAt)", dry)
        return
    gate, checks_reason = checks_gate(number, created, now, settle_min(cfg) * 60)
    if gate == "fail" or pr["reviewDecision"] == "CHANGES_REQUESTED":
        reject_rollup(cfg, checks_reason if gate == "fail" else "review has CHANGES_REQUESTED", dry)
        return
    if gate != "green":
        log(f"hold rollup #{number}: {checks_reason}")
        return
    if pr["headRefOid"] != pending["headSha"]:
        reject_rollup(cfg, "rollup head moved", dry)
        return
    for member in pending["members"]:
        info = view(member, "state,headRefOid,isDraft,baseRefName,reviewDecision,labels")
        if info is None:
            return
        reason = ""
        if info["state"] not in ("OPEN", "MERGED"):
            reason = f"is no longer OPEN/MERGED ({info['state']})"
        elif info["headRefOid"] != pending["memberShas"][str(member)]:
            reason = "head moved"
        elif info["state"] == "OPEN":
            if info["isDraft"]:
                reason = "is draft"
            elif info["baseRefName"] != "main":
                reason = "base is not main"
            elif info["reviewDecision"] == "CHANGES_REQUESTED":
                reason = "review has CHANGES_REQUESTED"
            elif not any(x.get("name") == LABEL for x in info["labels"]):
                reason = f"lost {LABEL} label"
        if reason:
            reject_rollup(cfg, f"member #{member} {reason}", dry)
            return
    if checks_reason == "no checks reported (no CI applies)":
        log(f"eligible rollup #{number}: {checks_reason}")
    if dry:
        log(f"dry-run: would merge rollup #{number} and delete its branch; slot consumed; new PRs wait")
        return "merged", set()
    res = pr_call("merge", number, "--merge", "--delete-branch", "--match-head-commit", pending["headSha"])
    if not ok(res):
        log(f"!!! merge rollup #{number}: {err(res)}; retry next tick")
        return
    log(f"merged rollup #{number}")
    _, reconciled = reconcile(cfg, pr, False)
    return "merged", reconciled


def run_slot(cfg, now, force=False, dry=False, reconciled=()):
    """False when the queue could not be listed (the slot did not really run)."""
    queued = queued_prs()
    if queued is None:
        return False
    candidates = []
    for pr in queued:
        if pr["number"] in reconciled:
            continue  # Dry-run's simulated label removals are not visible in GitHub reads.
        tag = marker(pr["body"])
        if not tag:
            log(f"{'dry-run: would adopt' if dry else 'adopt'} #{pr['number']}; queuedAt={iso(now)}")
            if not dry:
                res = edit_body(pr["number"], with_marker(pr["body"] or "", pr["headRefOid"], now))
                if not ok(res):
                    log(f"!!! adopt #{pr['number']}: {err(res)}")
                    continue
            tag = {"sha": pr["headRefOid"], "queuedAt": iso(now)}
        candidates.append(dict(pr, marker=tag))
    candidates.sort(key=lambda p: (parse_iso(p["marker"]["queuedAt"]), p["number"]))
    eligible = []
    cutoff = boundary(now, cfg) - settle_min(cfg) * 60
    for candidate in candidates:
        number = candidate["number"]
        if not force and parse_iso(candidate["marker"]["queuedAt"]) > cutoff:
            log(f"hold #{number}: settle window; waits for next slot")
            continue
        outcome, reason, pr = revalidate(candidate, cfg, now)
        if outcome in ("dequeue", "finished"):
            log(f"{'dry-run: would dequeue' if dry else 'dequeue'} #{number}: {reason}")
            if not dry:
                if outcome == "dequeue":
                    comment_once(cfg, number, candidate["marker"]["sha"], "dequeued", reason)
                if remove_label(number):
                    drop_notified(cfg, number)
        elif outcome == "eligible":
            eligible.append(dict(pr, number=number))
            log(f"eligible #{number}: {reason}")
        else:
            log(f"hold #{number}: {reason}")
    if dry:
        if len(eligible) == 1:
            log(f"dry-run: would directly merge #{eligible[0]['number']} with --merge")
        elif eligible:
            log("dry-run: would clone, merge oldest first, run pnpm install --frozen-lockfile / pnpm test / pnpm run build, "
                + "push and create " + "Rollup: " + ", ".join(f"#{p['number']}" for p in eligible))
        return True
    if len(eligible) == 1:
        direct_merge(eligible[0], cfg)
    elif eligible:
        build_rollup(eligible, cfg, now)
    return True


def tick(cfg, now, force=False, dry=False):
    try:
        return slot_tick(cfg, now, force, dry)
    finally:
        if not dry:
            drain_merged_posts(cfg)


def slot_tick(cfg, now, force=False, dry=False):
    last = parse_iso(cfg.get("lastSlotAt"))
    crossed = boundary_crossed(now, last, slot_min(cfg))
    if dry:
        log(f"dry-run: slot {'due' if crossed else 'not due, showing what the slot would do'}; "
            f"lastSlotAt={cfg.get('lastSlotAt', 'never')}, slotMin={slot_min(cfg):g}, settleMin={settle_min(cfg):g}, now={iso(now)}")
    reconciled = set()
    if (cfg.get("pending") or {}).get("state", "open") == "creating":
        recover_creating(cfg, dry)
        if (cfg.get("pending") or {}).get("state", "open") == "creating":
            log("pending rollup blocks a new slot")
            return 0
    if cfg.get("pending"):
        outcome, reconciled = process_pending(cfg, now, dry) or ("", set())
        if outcome == "merged":
            if not dry:
                cfg["lastSlotAt"] = iso(now)
                write_config(cfg)
                log("rollup merge consumed slot; new PRs wait for the next boundary")
            return 0
        if outcome == "undelivered":
            return 0
        if cfg.get("pending"):
            log("pending rollup blocks a new slot")
            return 0
    if not dry and not force:
        if last is None:
            cfg["lastSlotAt"] = iso(now)
            write_config(cfg)
            return 0
        if not crossed:
            return 0
    previous = cfg.get("lastSlotAt")
    if not dry:
        cfg["lastSlotAt"] = iso(now)
        write_config(cfg)
    try:
        ran = run_slot(cfg, now, force, dry, reconciled if dry else ())
        if not ran and not dry:
            # The queue could not be listed: retry on the next tick instead of skipping the slot.
            if previous is None:
                cfg.pop("lastSlotAt", None)
            else:
                cfg["lastSlotAt"] = previous
    finally:
        if not dry:
            write_config(cfg)
    return 0


def status(cfg, now):
    log(f"slotMin={slot_min(cfg):g}, settleMin={settle_min(cfg):g}, lastSlotAt={cfg.get('lastSlotAt', 'never')}")
    for pr in queued_prs() or []:
        tag = marker(pr["body"])
        wait = tag is None or parse_iso(tag["queuedAt"]) > boundary(now, cfg) - settle_min(cfg) * 60
        log(f"#{pr['number']} {pr['title']}; marker sha={tag['sha'] if tag else 'missing'}; "
            f"queuedAt={tag['queuedAt'] if tag else 'missing (will adopt)'}; settle={'wait' if wait else 'ready'}")
    if cfg.get("pending"):
        p = cfg["pending"]
        created = parse_iso(p.get("createdAt"))
        age = f"{(now - created) / 60:.1f} min" if created is not None else "unknown"
        name = f"#{p['rollupPr']}" if p.get("rollupPr") else f"creating on {p['rollupBranch']}"
        log(f"pending rollup {name}; members={p['members']}; age={age}")
    log(f"next slot {next_slot(now, cfg)}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    flags = ap.add_mutually_exclusive_group()
    flags.add_argument("--dry-run", action="store_true")
    flags.add_argument("--status", action="store_true")
    ap.add_argument("--now", action="store_true")
    sub = ap.add_subparsers(dest="command")
    enq = sub.add_parser("enqueue")
    enq.add_argument("pr", type=parse_pr)
    enq.add_argument("--expected-head", help="refuse if the reviewed commit has moved")
    try:
        args = ap.parse_args(argv)
        if args.command and (args.dry_run or args.status or args.now):
            ap.error("enqueue cannot be combined with tick/status flags")
        if args.status and args.now:
            ap.error("--status cannot be combined with --now")
    except SystemExit as ex:
        return ex.code
    if args.command:
        if args.expected_head is not None and not re.fullmatch(r"[a-f0-9]{40}", args.expected_head):
            log("!!! expected head must be a full lowercase commit SHA")
            return 1
        return enqueue(args.pr, args.expected_head)
    if args.status:
        return status(read_config(), now_epoch())
    if args.dry_run:
        return tick(read_config(), now_epoch(), args.now, True)
    state_dir().mkdir(parents=True, exist_ok=True)
    with (state_dir() / "merge-batch.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return tick(read_config(), now_epoch(), args.now)


if __name__ == "__main__":
    sys.exit(main())

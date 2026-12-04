#!/usr/bin/env python3
"""Reap Superset sessions whose work is done: a ⛏️ sign-off, or a merged PR.

Launched once a day (10:00) by launchd (com.jake.reap-sswts). For every Claude tab
on this machine whose transcript ends on a ⛏️ sign-off that is at least
--grace-min old (default 60), and that is idle, with nothing typed since:

- A verified handoff's tab-only sign-off closes just that tab after the grace period,
  even when a successor is working in the same workspace. It never tears down the
  workspace in that sweep.
- sswt (a worktree workspace): tear down the whole workspace with
  self-destruct's teardown.sh, but only if every other tab in it is also a
  ⛏️ Claude tab or an idle shell prompt, the tree is clean, the branch's PR is
  MERGED (none OPEN), HEAD is the commit that PR carried, and no gitignored
  IN_PROGRESS.md would be lost. The ⛏️ is a model's claim; these checks are
  what actually gate the delete.
  Merge-driven pass (Jake, 2026-12-02: "always reap completed work"): an sswt none of
  whose tabs signed off ⛏️ is still reaped when every Claude tab is idle with no
  transcript activity for --grace-min, the rest are idle shell prompts, and the same
  gates hold (clean tree, branch's PR MERGED, none OPEN, HEAD carried by it). That
  covers a PR announced to #pr-review, which merges long after its run ended. Root
  checkouts are never touched by this pass.
- root checkout (type != worktree, the project's own path, or main/master):
  close the tab's terminal only, like /self-destruct in a root checkout. The workspace is never touched.

Anything that fails a check is logged and left alone. Local host only.

    reap.py [--dry-run] [--grace-min N]
    reap.py --workspace ID [--check] [--dry-run]   # one workspace, for the sswt board's Reap

--workspace skips the sign-off and grace checks (Jake clicked Reap) but keeps every other
gate: a worktree, no tab busy, and worktree_blocker. It prints the gate checklist as JSON;
--check stops there and never tears down.

Env (tests): REAP_SSWTS_NOW (epoch seconds), REAP_SSWTS_TEARDOWN (script path).
"""

import argparse
import datetime as dt
import fcntl
import glob
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".claude", "state")
TEARDOWN = os.environ.get(
    "REAP_SSWTS_TEARDOWN",
    os.path.join(HOME, ".claude", "skills", "self-destruct", "scripts", "teardown.sh"),
)
PR_LEDGER = os.path.join(STATE, "pr-review-posted.jsonl")
TAIL_BYTES = 2 * 1024 * 1024
REAPABLE = "⛏"
HANDOFF_SIGNOFF = "⛏️ Handoff complete — this tab is reapable"
SHELL_PROMPT = re.compile(r"^\S+@\S+:")  # zsh's idle-prompt tab title: user@host:path
ROOT_BRANCHES = {"main", "master"}


def log(msg):
    print(f"{dt.datetime.now():%F %T} {msg}", flush=True)


def run(*cmd, cwd=None, check=False):
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])}…: {(res.stderr or res.stdout).strip()[:300]}")
    return res


def sjson(*args):
    return json.loads(run("superset", *args, "--json", check=True).stdout)


# --- Transcripts -------------------------------------------------------------

def bindings():
    """terminal_id -> transcript path, from every org's host.db."""
    out = {}
    for db in glob.glob(os.path.join(HOME, ".superset", "host", "*", "host.db")):
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = conn.execute(
                "select terminal_id, transcript_path, agent_session_id from terminal_agent_bindings"
            ).fetchall()
            conn.close()
        except sqlite3.Error:
            continue
        for term, path, session in rows:
            if not path and session:
                hits = glob.glob(os.path.join(HOME, ".claude", "projects", "*", f"{session}.jsonl"))
                path = max(hits, key=os.path.getmtime) if hits else None
            if path:
                out[term] = path
    return out


def tail_entries(path):
    with open(path, "rb") as f:
        size = os.path.getsize(path)
        if size > TAIL_BYTES:
            f.seek(size - TAIL_BYTES)
            f.readline()
        lines = f.read().decode("utf-8", "replace").splitlines()
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return entries


def final_signoff(path):
    """(glyph_line, epoch) of the transcript's last turn when it ends on assistant
    text, else (None, None). Any later user entry (a prompt or a tool result)
    means the session moved on."""
    last = None
    for e in tail_entries(path):
        if e.get("type") in ("user", "assistant") and not e.get("isSidechain") and not e.get("isMeta"):
            last = e
    if not last or last.get("type") != "assistant":
        return None, None
    texts = [
        b.get("text", "")
        for b in last.get("message", {}).get("content") or []
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    lines = [ln.strip() for ln in "\n".join(texts).splitlines() if ln.strip()]
    if not lines:
        return None, None
    ts = last.get("timestamp")
    try:
        when = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        when = os.path.getmtime(path)
    return lines[-1], when


# --- Git / GitHub checks -----------------------------------------------------

def repo_slug(root):
    url = run("git", "-C", root, "remote", "get-url", "origin").stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def worktree_blocker(wt, root, branch):
    """None if the worktree is safe to tear down, else (reason, pr_number)."""
    if not os.path.isdir(wt):
        return "worktree folder missing", None
    status = run("git", "-C", wt, "status", "--porcelain")
    if status.returncode or status.stdout.strip():
        return ("git status failed" if status.returncode else "uncommitted changes"), None
    stashes = run("git", "-C", wt, "stash", "list", "--format=%gs")
    if stashes.returncode:
        return "stash lookup failed", None
    if any(entry.startswith((f"On {branch}:", f"WIP on {branch}:"))
           for entry in stashes.stdout.splitlines()):
        return "branch has stashed changes", None
    for rel in (".claude/IN_PROGRESS.md", "IN_PROGRESS.md"):
        if os.path.exists(os.path.join(wt, rel)) and run("git", "-C", wt, "check-ignore", "-q", rel).returncode == 0:
            return f"gitignored {rel} would be lost", None
    slug = repo_slug(root)
    if not slug:
        return "origin is not a GitHub repo", None
    res = run("gh", "pr", "list", "--repo", slug, "--head", branch, "--state", "all",
              "--json", "number,state,headRefOid", "--limit", "20")
    if res.returncode != 0:
        return f"gh pr list failed: {res.stderr.strip()[:120]}", None
    bases = run("gh", "pr", "list", "--repo", slug, "--base", branch, "--state", "open",
                "--json", "number", "--limit", "1")
    if bases.returncode:
        return "open dependent PR lookup failed", None
    try:
        prs, dependents = json.loads(res.stdout), json.loads(bases.stdout)
    except json.JSONDecodeError:
        return "PR lookup returned invalid data", None
    if not isinstance(prs, list) or not isinstance(dependents, list):
        return "PR lookup returned incomplete data", None
    if dependents:
        return "an OPEN PR uses this branch as base", None
    if any(p["state"] == "OPEN" for p in prs):
        return "branch has an OPEN PR", None
    merged = [p for p in prs if p["state"] == "MERGED"]
    if not merged:
        return "no MERGED PR for the branch", None
    head = run("git", "-C", wt, "rev-parse", "HEAD").stdout.strip()
    for p in merged:
        if p["headRefOid"] == head:
            return None, (slug, p["number"])
    for p in merged:
        shas = run("gh", "api", f"repos/{slug}/pulls/{p['number']}/commits", "--paginate", "--jq", ".[].sha").stdout.split()
        if head in shas:
            return None, (slug, p["number"])
    return "HEAD has commits no merged PR carried", None


def drop_ledger_entry(slug, number, dry):
    if not os.path.exists(PR_LEDGER):
        return
    with open(PR_LEDGER, encoding="utf-8") as f:
        lines = f.readlines()
    keep = []
    for line in lines:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            keep.append(line)
            continue
        if not (e.get("repo") == slug and e.get("pr") == number):
            keep.append(line)
    if len(keep) != len(lines) and not dry:
        with open(PR_LEDGER, "w", encoding="utf-8") as f:
            f.writelines(keep)


# --- Sweep -------------------------------------------------------------------

def last_activity(path):
    """Epoch of the transcript's last user or assistant entry (None if there is none)."""
    when = None
    for e in tail_entries(path):
        if e.get("type") in ("user", "assistant") and not e.get("isSidechain") and not e.get("isMeta"):
            try:
                when = dt.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
            except (KeyError, AttributeError, ValueError):
                pass
    return when


def classify_terminal(t, bind, now, grace, glyph_required=True):
    """('reapable', label) | ('shell', None) | ('blocker', reason).
    glyph_required=False is the merge-driven pass: an idle Claude tab with no
    transcript activity for `grace` counts, whatever it last said."""
    agent = t.get("agent")
    if not agent:
        if SHELL_PROMPT.match(t.get("title") or ""):
            return "shell", None
        return "blocker", f"non-agent tab {t.get('title')!r}"
    if agent.get("id") != "claude":
        return "blocker", f"{agent.get('id')} tab"
    if agent.get("state") != "idle":
        return "blocker", f"claude {agent.get('state')}"
    path = bind.get(t["id"])
    if not path or not os.path.exists(path):
        return "blocker", "no transcript"
    if not glyph_required:
        when = last_activity(path)
        if when is None:
            return "blocker", "no transcript activity"
        if now - when < grace:
            return "blocker", f"active {int((now - when) / 60)}m ago"
        return "reapable", "merge-driven"
    line, when = final_signoff(path)
    if not line or not line.startswith(REAPABLE):
        return "blocker", f"last line {(line or '')[:30]!r}"
    if now - when < grace:
        return "blocker", f"⛏️ only {int((now - when) / 60)}m old"
    return "reapable", line


def sweep(dry, grace_min):
    now = float(os.environ.get("REAP_SSWTS_NOW") or time.time())
    grace = grace_min * 60
    me = os.environ.get("SUPERSET_TERMINAL_ID")
    snap = sjson("snapshot")
    meta = {w["id"]: w for w in sjson("workspaces", "list", "--local")}
    roots = {p["id"]: p.get("path") for p in sjson("projects", "list", "--local")}
    bind = bindings()

    for ws in snap.get("workspaces", []):
        terms = [t for t in ws.get("terminals", []) if t["id"] != me]
        verdicts = {t["id"]: classify_terminal(t, bind, now, grace) for t in terms}
        reapable = [t for t in terms if verdicts[t["id"]][0] == "reapable"]
        handoffs = [t for t in reapable if verdicts[t["id"]][1] == HANDOFF_SIGNOFF]
        if handoffs:
            for t in handoffs:
                log(f"{'DRY ' if dry else ''}close handoff tab: {ws.get('project') or '-'}/{ws.get('name')} [{t.get('title')}]")
                if not dry:
                    res = run("superset", "terminals", "close", "--workspace", ws["id"], "--terminal", t["id"], "--local")
                    if res.returncode != 0:
                        log(f"  close failed: {(res.stderr or res.stdout).strip()[:200]}")
            # Never turn a tab-only handoff marker into workspace deletion in this sweep.
            continue
        merge_driven = False
        if not reapable:
            verdicts = {t["id"]: classify_terminal(t, bind, now, grace, glyph_required=False) for t in terms}
            reapable = [t for t in terms if verdicts[t["id"]][0] == "reapable"]
            merge_driven = bool(reapable)
        if not reapable:
            continue
        w = meta.get(ws["id"], {})
        name = w.get("name") or ws.get("name")
        root = roots.get(w.get("projectId"))
        wt = w.get("worktreePath")
        branch = w.get("branch") or ws.get("branch")
        is_root = (
            w.get("type") != "worktree" or not wt or not root
            or os.path.realpath(wt) == os.path.realpath(root) or branch in ROOT_BRANCHES
        )

        if is_root:
            if merge_driven:
                continue
            for t in reapable:
                log(f"{'DRY ' if dry else ''}close root tab: {ws.get('project') or '-'}/{name} [{t.get('title')}]")
                if not dry:
                    res = run("superset", "terminals", "close", "--workspace", ws["id"], "--terminal", t["id"], "--local")
                    if res.returncode != 0:
                        log(f"  close failed: {(res.stderr or res.stdout).strip()[:200]}")
            continue

        blockers = [v[1] for v in verdicts.values() if v[0] == "blocker"]
        if blockers:
            log(f"skip {ws.get('project') or '-'}/{name}: other tab not reapable ({blockers[0]})")
            continue
        reason, pr = worktree_blocker(wt, root, branch)
        if reason:
            log(f"skip {ws.get('project') or '-'}/{name}: {reason}")
            continue
        sha = run("git", "-C", wt, "rev-parse", "HEAD").stdout.strip()
        log(f"{'DRY ' if dry else ''}reap {ws.get('project') or '-'}/{name}: {branch} (#{pr[1]} merged{', merge-driven' if merge_driven else ''}) @ {sha[:9]}")
        drop_ledger_entry(pr[0], pr[1], dry)
        env = dict(os.environ, SELF_DESTRUCT_DELAY="0")
        if dry:
            env.update(SELF_DESTRUCT_DRY_RUN="1", SELF_DESTRUCT_LOG="/dev/stdout")
        subprocess.run(["sh", TEARDOWN, ws["id"], reapable[0]["id"], root, wt, branch, sha], env=env)


def reap_one(ws_id, dry, check):
    """The board's one-click Reap: gates for one workspace, then the sweep's teardown."""
    ws = next((w for w in sjson("snapshot").get("workspaces", []) if w["id"] == ws_id), {})
    w = next((x for x in sjson("workspaces", "list", "--local") if x["id"] == ws_id), None)
    if not w:
        print(json.dumps({"ok": False, "gates": [["workspace on this Mac", False, "not found"]]}))
        return 1
    root = {p["id"]: p.get("path") for p in sjson("projects", "list", "--local")}.get(w.get("projectId"))
    wt, branch, terms = w.get("worktreePath"), w.get("branch"), ws.get("terminals", [])
    is_root = (w.get("type") != "worktree" or not wt or not root
               or os.path.realpath(wt) == os.path.realpath(root) or branch in ROOT_BRANCHES)
    busy = [t.get("title") for t in terms if (t.get("agent") or {}).get("state") in ("working", "starting", "blocked")
            or (not t.get("agent") and not SHELL_PROMPT.match(t.get("title") or ""))]
    reason, pr = ("root checkout", None) if is_root else worktree_blocker(wt, root, branch)
    gates = [["worktree, not a root checkout", not is_root, wt or "-"],
             ["no tab working, waiting or running a command", not busy, f"busy: {busy[0]!r}" if busy else f"{len(terms)} tab(s) idle"],
             ["clean tree, nothing to lose, PR merged, none open, HEAD carried", reason is None,
              reason or f"{pr[0]}#{pr[1]} merged"]]
    ok = all(g[1] for g in gates)
    print(json.dumps({"ok": ok, "workspace": ws_id, "branch": branch, "gates": gates}), flush=True)
    if check or not ok:
        return 0 if ok else 1
    sha = run("git", "-C", wt, "rev-parse", "HEAD").stdout.strip()
    log(f"{'DRY ' if dry else ''}reap {ws.get('project') or '-'}/{w.get('name')}: {branch} (#{pr[1]} merged, board) @ {sha[:9]}")
    drop_ledger_entry(pr[0], pr[1], dry)
    env = dict(os.environ, SELF_DESTRUCT_DELAY="0")
    if dry:
        env.update(SELF_DESTRUCT_DRY_RUN="1", SELF_DESTRUCT_LOG="/dev/stdout")
    if terms:
        subprocess.run(["sh", TEARDOWN, ws_id, terms[0]["id"], root, wt, branch, sha], env=env)
    else:  # teardown.sh needs a tab; with none, call the script it hands off to
        env.update(REAP_DRY_RUN=env.get("SELF_DESTRUCT_DRY_RUN", ""))
        subprocess.run(["sh", os.path.join(os.path.dirname(TEARDOWN), "reap-workspace.sh"), ws_id, root, wt, branch, "", sha], env=env)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--grace-min", type=int, default=int(os.environ.get("REAP_SSWTS_GRACE_MIN", "60")))
    ap.add_argument("--workspace", help="reap just this workspace id (the sswt board's Reap)")
    ap.add_argument("--check", action="store_true", help="with --workspace: print the gates, never tear down")
    args = ap.parse_args()
    if args.check and not args.workspace:
        ap.error("--check needs --workspace")
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "reap-sswts.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log("another sweep is running")
            return 0
        try:
            if args.workspace:
                return reap_one(args.workspace, args.dry_run, args.check)
            sweep(args.dry_run, args.grace_min)
        except (RuntimeError, json.JSONDecodeError) as e:
            log(f"sweep aborted: {e}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

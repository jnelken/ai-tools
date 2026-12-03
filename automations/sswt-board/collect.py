"""Facts for every sswt on every online Superset host, one dict per workspace (a "card").

Per host: `paradev snapshot`, `workspaces list` and `projects list`. Per repo: two light
`gh pr list` calls (open PRs with body and checks; every state without them), cached 60 s.
Local hosts add host.db (permission prompts, transcript paths), git (dirty, net-new vs
main, post-pr marks) and the transcript tail; remote hosts add a screen read for Decisions.
Every subprocess has a timeout. A failing host or repo becomes a banner, its last good data
is reused and marked stale, and its cards are flagged incomplete so overrides hold.
"""
import glob
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import decisions

PARADEV = os.environ.get("SSWT_BOARD_PARADEV", "paradev")
HOME = os.path.expanduser("~")
PR_TTL_S = 60
TAIL_BYTES = 2 * 1024 * 1024
MAIN_CANDIDATES = ("origin/main", "origin/master", "main", "master")
ROOT_BRANCHES = {"main", "master"}
OPEN_FIELDS = "number,headRefName,state,isDraft,body,autoMergeRequest,reviewDecision,statusCheckRollup,labels,baseRefName,mergedAt,url,title"
ALL_FIELDS = "number,headRefName,state,isDraft,baseRefName,mergedAt,url,title"
_lock = threading.Lock()
_pr_cache = {}      # slug -> (fetched_at, {branch: [pr]}, error)
_host_cache = {}    # host id -> last good host data
_tail_cache = {}    # transcript path -> ((mtime, size), facts)
_screen_cache = {}  # terminal id -> ((title, state), parsed)


def run(argv, timeout=20, cwd=None):
    """(rc, stdout, stderr); rc None when it couldn't run or timed out."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout or "", p.stderr or ""
    except FileNotFoundError:
        return None, "", f"{argv[0]} not installed"
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {timeout}s"
    except OSError as e:
        return None, "", str(e)


def pjson(*args, timeout=20):
    rc, out, err = run([PARADEV, *args, "--json"], timeout=timeout)
    if rc != 0:
        raise RuntimeError((err or out).strip()[:200] or f"exit {rc}")
    return json.loads(out)


class Host:
    def __init__(self, hid, name, local, online):
        self.id, self.name, self.local, self.online = hid, name, local, online

    @property
    def flags(self):
        return ["--local"] if self.local else ["--host", self.id]


def list_hosts():
    rows = pjson("hosts", "list")
    try:
        local_id = pjson("status").get("hostId")
    except (RuntimeError, ValueError):
        local_id = None
    return [Host(r["id"], r.get("name") or r["id"], r.get("online") == "local" or r["id"] == local_id,
                 r.get("online") in ("local", "yes", True)) for r in rows]


# glyph_of: copied from skills/unblock-sessions/unblock.py
def glyph_of(title):
    if not title:
        return None
    first = title.split(" ", 1)[0]
    return first if not first.isascii() else None


# cli_snapshot: copied from apps/agent-count/collector.py (adapted to the Host flags)
def cli_snapshot(host):
    result = pjson("snapshot", *([] if host.local else ["--host", host.id]))
    if not isinstance(result, dict) or not isinstance(result.get("workspaces"), list):
        raise ValueError("Invalid host snapshot")
    return result


def repo_slug(url):
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", url or "")
    return m.group(1) if m else None


def host_data(host):
    with ThreadPoolExecutor(3) as pool:
        snap = pool.submit(cli_snapshot, host)
        wss = pool.submit(pjson, "workspaces", "list", *host.flags)
        projs = pool.submit(pjson, "projects", "list", *host.flags)
        return {"snapshot": snap.result(), "workspaces": wss.result(), "projects": projs.result()}


# ── GitHub ───────────────────────────────────────────────────────────────────

# best_pr: copied from skills/reap-adv-roadmap-sswts/scripts/survey.py, ranked open > merged > closed per the spec
def best_pr(prs):
    if not prs:
        return None

    def rank(pr):
        return {"OPEN": 0, "MERGED": 1, "CLOSED": 2}.get((pr.get("state") or "").upper(), 9)

    return sorted(prs, key=rank)[0]


def ci_state(rollup):
    states = set()
    for c in rollup or []:
        if c.get("__typename") == "StatusContext":
            s = (c.get("state") or "").upper()
            states.add("fail" if s in ("FAILURE", "ERROR") else "pending" if s in ("PENDING", "EXPECTED") else "pass")
        elif (c.get("status") or "").upper() != "COMPLETED":
            states.add("pending")
        else:
            bad = (c.get("conclusion") or "").upper() in ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE")
            states.add("fail" if bad else "pass")
    for s in ("fail", "pending", "pass"):
        if s in states:
            return s
    return None


def normalize_pr(p):
    return {"number": p.get("number"), "state": p.get("state"), "isDraft": bool(p.get("isDraft")),
            "body": p.get("body") or "", "autoMerge": bool(p.get("autoMergeRequest")),
            "reviewDecision": p.get("reviewDecision"), "labels": [lb.get("name") for lb in p.get("labels") or []],
            "baseRefName": p.get("baseRefName"), "checks": ci_state(p.get("statusCheckRollup")),
            "mergedAt": p.get("mergedAt"), "url": p.get("url"), "title": p.get("title")}


# bulk_prs_by_branch: adapted from skills/reap-adv-roadmap-sswts/scripts/survey.py (split in two: one
# heavy all-state call with bodies and checks returned 502s and took ~17 s on a busy repo)
def bulk_prs_by_branch(slug):
    base = ["gh", "pr", "list", "--repo", slug, "--json"]
    rc1, out1, err1 = run([*base, OPEN_FIELDS, "--state", "open", "--limit", "100"], timeout=30)
    rc2, out2, err2 = run([*base, ALL_FIELDS, "--state", "all", "--limit", "200"], timeout=30)
    if rc1 != 0 or rc2 != 0:
        raise RuntimeError((err1 or err2 or "gh failed").strip()[:200])
    by_num = {p["number"]: p for p in json.loads(out2)}
    by_num.update({p["number"]: p for p in json.loads(out1)})
    out = {}
    for p in by_num.values():
        out.setdefault(p.get("headRefName") or "", []).append(normalize_pr(p))
    return out


def prs_for(slug, now):
    """(branch -> [pr], error). Fresh for 60 s; on failure the last good data with the error."""
    with _lock:
        hit = _pr_cache.get(slug)
    if hit and now - hit[0] < PR_TTL_S and not hit[2]:
        return hit[1], None
    try:
        data = bulk_prs_by_branch(slug)
        with _lock:
            _pr_cache[slug] = (now, data, None)
        return data, None
    except (RuntimeError, ValueError) as e:
        stale = hit[1] if hit else None
        with _lock:
            _pr_cache[slug] = (hit[0] if hit else 0, stale, str(e))
        return stale, str(e)


# ── local extras ─────────────────────────────────────────────────────────────

def bindings():
    """terminal id -> host.db binding row, from every org's host.db (SQL as in workspaces.py)."""
    out = {}
    for db in glob.glob(os.path.join(HOME, ".superset", "host", "*", "host.db")):
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = conn.execute("select terminal_id, workspace_id, transcript_path, agent_session_id, "
                                "last_event_type, ended_at, last_event_at from terminal_agent_bindings").fetchall()
            conn.close()
        except sqlite3.Error:
            continue
        for term, ws, path, session, ev, ended, at in rows:
            prev = out.get(term)
            if not prev or (at or 0) > prev["at"]:
                out[term] = {"workspace": ws, "path": path, "session": session, "event": ev, "ended": ended, "at": at or 0}
    return out


# net_new_vs_main: copied from skills/reap-adv-roadmap-sswts/scripts/survey.py (condensed)
def net_new_vs_main(wt, branch, main_ref):
    rc, out, err = run(["git", "-C", wt, "merge-tree", "--write-tree", "--name-only", main_ref, branch], timeout=15)
    lines = out.splitlines()
    tree = lines[0].strip() if lines else ""
    if rc not in (0, 1) or not tree:
        return "error"
    conflicts = []
    for ln in lines[1:]:
        if not ln.strip():
            break
        conflicts.append(ln.strip())
    excludes = [f":(top,exclude){f}" for f in conflicts]
    rc2, delta, _ = run(["git", "-C", wt, "diff", "--stat", main_ref, tree, "--", ":/", *excludes], timeout=15)
    if rc2 != 0 or (rc != 0 and not conflicts):
        return "error"
    return "net-new" if delta.strip() else "conflicts" if conflicts else "empty"


def git_facts(wt, branch, need_net_new):
    if not wt or not os.path.isdir(wt):
        return {"dirty": None, "net_new": None, "post_pr_marks": False, "missing": True}
    rc, out, _ = run(["git", "-C", wt, "status", "--porcelain"], timeout=10)
    facts = {"dirty": bool(out.strip()) if rc == 0 else None, "net_new": None, "post_pr_marks": False}
    rc, gd, _ = run(["git", "-C", wt, "rev-parse", "--absolute-git-dir"], timeout=5)
    if rc == 0:
        facts["post_pr_marks"] = os.path.exists(os.path.join(gd.strip(), "post-pr-marks"))
    if need_net_new:
        ref = next((r for r in MAIN_CANDIDATES
                    if run(["git", "-C", wt, "rev-parse", "--verify", "-q", r], timeout=5)[0] == 0), None)
        facts["net_new"] = net_new_vs_main(wt, branch, ref) if ref else "error"
    return facts


# tail_entries: copied from automations/reap-sswts/reap.py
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
    return entries, any("ExitPlanMode" in ln or "plan_file_reference" in ln for ln in lines)


def transcript_facts(path):
    """{decisions, ask_user, plan, at} from the transcript's last turn, cached by mtime and size."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    key = (st.st_mtime, st.st_size)
    hit = _tail_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    entries, plan = tail_entries(path)
    last = None
    for e in entries:
        if e.get("type") in ("user", "assistant") and not e.get("isSidechain") and not e.get("isMeta"):
            last = e
    facts = {"decisions": None, "ask_user": None, "plan": plan, "at": st.st_mtime}
    if last and last.get("type") == "assistant":
        blocks = [b for b in last.get("message", {}).get("content") or [] if isinstance(b, dict)]
        facts["decisions"] = decisions.parse("\n".join(b.get("text", "") for b in blocks if b.get("type") == "text"))
        ask = next((b for b in blocks if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion"), None)
        if ask:
            qs = (ask.get("input") or {}).get("questions") or [{}]
            facts["ask_user"] = qs[0].get("question") or "question dialog"
    _tail_cache[path] = (key, facts)
    return facts


def screen_decisions(host, ws_id, term, refresh=False):
    """Decisions from the rendered screen (remote hosts, non-Claude tabs), cached per tab title."""
    key = (term.get("title"), term.get("state"))
    hit = _screen_cache.get(term["id"])
    if hit and hit[0] == key and not refresh:
        return hit[1]
    rc, out, _ = run([PARADEV, "terminals", "read", *host.flags, "--workspace", ws_id, "--terminal", term["id"],
                      "--max-lines", "150", "--json"], timeout=30)
    parsed = None
    if rc == 0:
        try:
            parsed = decisions.parse(json.loads(out).get("text") or "")
        except ValueError:
            parsed = None
    _screen_cache[term["id"]] = (key, parsed)
    return parsed

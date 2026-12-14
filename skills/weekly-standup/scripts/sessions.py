#!/usr/bin/env python3
"""Open-sessions collector for the weekly-standup skill (moved from the retired session-report skill).

Prints one JSON object: every open agent session (a Paradev terminal with a
Claude or Codex agent) on Jake's online hosts, with the facts the model needs
to say what each one is doing.

- Hosts, snapshots and remote transcripts go through the `superset`/`paradev`
  CLI helpers in ../unblock-sessions/unblock.py (shared, not copied).
- On this machine each terminal maps to its exact provider session id through
  Paradev's host.db `terminal_agent_bindings` (opened read-only). Claude and
  Codex transcripts are parsed from their local JSONL; memex supplies the
  session label and last activity.
- Dormant tabs count as open: after a GUI restart Paradev reattaches only some
  tabs and leaves the rest detached (in host.db, absent from `snapshot`) until
  Jake opens their pane, which resumes the session. Local agent tabs in that
  state get rows with `state: dormant`. jake2's host.db is out of reach, so its
  dormant tabs are not listed.
- A remote host's disk and memex index are out of reach, so its rows carry a
  tail of `agents read --host` and `memex: null`.

Skips the terminal running this script, workspaces tagged `weekly-standup`, and
the dedicated workspace the scheduled runs use (id in
~/.claude/automations/weekly-standup/state/workspace-id).

Usage: sessions.py [--no-index] [--host NAME_OR_ID ...] [--out FILE]
       sessions.py --digest FILE
"""

import argparse
import glob
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "unblock-sessions"))
import unblock as U  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "hooks"))
import agent_tree as AT  # noqa: E402

HOME = os.path.expanduser("~")
# launchd and `skill-automation` give a bare PATH; the Paradev CLI wrappers live here.
os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + os.path.join(HOME, ".paradev", "bin")
SELF_TAG = "weekly-standup"
STATE_DIR = os.path.join(HOME, ".claude", "automations", "weekly-standup", "state")


def own_workspace():
    """The dedicated workspace the scheduled runs open their tabs in."""
    try:
        with open(os.path.join(STATE_DIR, "workspace-id")) as f:
            return f.read().strip() or None
    except OSError:
        return None
REMOTE_TAIL_CHARS = 4000


def trunc(text, limit):
    return U.trunc(text, limit)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z") if ms else None


# --- Local bindings -------------------------------------------------------------

def bindings():
    """terminal id -> latest live binding across every org's host.db."""
    out = {}
    dbs = set()
    for root in (".paradev", ".superset"):
        dbs.update(os.path.realpath(p) for p in glob.glob(os.path.join(HOME, root, "host", "*", "host.db")))
    for db in dbs:
        try:
            with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
                rows = conn.execute(
                    "select b.terminal_id, b.agent_id, b.agent_session_id, b.transcript_path, b.last_event_type, "
                    "b.last_event_at, b.started_at, b.ended_at, t.ended_at, t.dispose_requested_at "
                    "from terminal_agent_bindings b left join terminal_sessions t on t.id = b.terminal_id"
                ).fetchall()
        except sqlite3.Error:
            continue
        for term, agent, sid, path, event, at, started, ended, t_ended, disposing in rows:
            if term in out and (at or 0) <= out[term]["last_event_at"]:
                continue
            out[term] = {"agent": agent, "session_id": sid, "transcript": path, "last_event": event,
                         "last_event_at": at or 0, "started_at": started,
                         "ended": bool(ended or t_ended or disposing)}
    return out


def dormant_terminals(seen):
    """Local tabs Paradev keeps open but detached: after a GUI restart only some tabs
    reattach, and the rest stay `status='active'` in host.db, absent from `snapshot`,
    until Jake opens their pane (which runs `--resume`). Returns
    {terminal id: (workspace id, custom title, resumed-into id)} for tabs not in `seen`."""
    out = {}
    dbs = set()
    for root in (".paradev", ".superset"):
        dbs.update(os.path.realpath(p) for p in glob.glob(os.path.join(HOME, root, "host", "*", "host.db")))
    for db in dbs:
        try:
            with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
                rows = conn.execute(
                    "select t.id, t.origin_workspace_id, t.custom_title, "
                    "(select b.resumed_into_terminal_id from terminal_agent_bindings b where b.terminal_id = t.id "
                    " order by coalesce(b.last_event_at, 0) desc limit 1) "
                    "from terminal_sessions t where t.status = 'active' and t.dispose_requested_at is null"
                ).fetchall()
        except sqlite3.Error:
            continue
        for tid, ws_id, title, resumed in rows:
            if tid not in seen and resumed not in seen:
                out[tid] = (ws_id, title, resumed)
    return out


# --- memex ----------------------------------------------------------------------

def memex(*args, timeout=120):
    try:
        res = subprocess.run(["memex", *args, "--non-interactive", "--no-update-check"],
                             capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    return res, None


def memex_index():
    res, err = memex("index", timeout=600)
    if err or res.returncode != 0:
        return err or (res.stderr.strip() or res.stdout.strip())[:300]
    return None


def memex_sessions(ids):
    """session id -> memex session row (label, cwd, git, last_at, resume_cmd)."""
    if not ids:
        return {}
    args = ["sessions"]
    for sid in ids:
        args += ["--session-id", sid]
    res, err = memex(*args)
    rows = {}
    if err or res.returncode != 0:
        return rows
    for line in res.stdout.splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        keep = {k: r.get(k) for k in ("label", "cwd", "git_root", "git_branch", "started_at", "last_at",
                                      "message_count", "resume_cmd", "source_path") if r.get(k) is not None}
        rows[r.get("session_id")] = keep
    return rows


# --- Transcripts ----------------------------------------------------------------

def tail_lines(path, nbytes=U.TAIL_BYTES):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if size > nbytes:
            f.seek(size - nbytes)
            f.readline()
        return f.read().decode("utf-8", "replace").splitlines()


def codex_summary(path):
    first = None
    with open(path, "rb") as f:
        for _ in range(400):
            line = f.readline()
            if not line:
                break
            first = first or codex_user_text(line)
    last_user, last_assistant = None, None
    for line in tail_lines(path):
        u = codex_user_text(line)
        if u:
            last_user, last_assistant = u, None
            continue
        a = codex_assistant_text(line)
        if a:
            last_assistant = a
    return {"first_prompt": trunc(first, 1500), "last_user_message": trunc(last_user, 1500),
            "final_message": trunc(last_assistant, 4000)}


def _load(line):
    try:
        return json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return None


def codex_user_text(line):
    e = _load(line)
    if not e:
        return None
    p = e.get("payload") or {}
    if e.get("type") == "event_msg" and p.get("type") == "user_message":
        text = p.get("message")
    elif e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
        text = "\n".join(b.get("text", "") for b in p.get("content") or [] if b.get("type") == "input_text")
    else:
        return None
    text = (text or "").strip()
    return None if not text or text.startswith("<") else text


def codex_assistant_text(line):
    e = _load(line)
    if not e:
        return None
    p = e.get("payload") or {}
    if e.get("type") == "event_msg" and p.get("type") == "agent_message":
        return (p.get("message") or "").strip() or None
    if e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
        text = "\n".join(b.get("text", "") for b in p.get("content") or [] if b.get("type") == "output_text")
        return text.strip() or None
    return None


def local_summary(agent, binding):
    path = binding.get("transcript")
    if not path or not os.path.exists(path):
        sid = binding.get("session_id")
        path = U.transcript_path(sid) if sid and agent == "claude" else None
    if not path or not os.path.exists(path):
        return {}, None
    if agent == "codex":
        return codex_summary(path), path
    s = U.summarize_transcript(path)
    return {k: s.get(k) for k in ("first_prompt", "last_user_message", "earlier_turn_text", "final_message",
                                  "pending_tool_use")}, path


def remote_summary(host, ws_id, term_id):
    res = U.superset("agents", "read", *host.flags, "--workspace", ws_id, "--terminal", term_id, check=False)
    if res.returncode != 0:
        return {"read_error": (res.stderr.strip() or res.stdout.strip())[:300]}
    try:
        text = json.loads(res.stdout).get("text")
    except json.JSONDecodeError:
        text = res.stdout
    return {"transcript_tail": text[-REMOTE_TAIL_CHARS:] if text else None}


# --- Main -----------------------------------------------------------------------

def role_of(wtype, branch, title):
    """orchestrator: a root checkout (`local`) or a project-less session (`session`).
    In a worktree: reviewer for review branches or review tabs, else worker."""
    if wtype in ("local", "session"):
        return "orchestrator"
    if wtype == "worktree":
        text = f"{branch or ''} {title or ''}".lower()
        return "reviewer" if branch and branch.startswith("review/") or "review" in text else "worker"
    return "unknown"


def link_parents(rows):
    """Attach each session's origin from the global agent tree (hooks/agent_tree.py):
    who started it, Jake or another agent. Spawns that predate the hooks are first
    backfilled from recent local transcripts (deduplicated in the log)."""
    try:
        AT.backfill_recent()
    except OSError:
        pass
    tree = AT.Tree()
    by_session = {r["session_id"]: r for r in rows if r.get("session_id")}
    by_terminal = {r["terminal_id"]: r for r in rows}
    for r in rows:
        o = tree.origin(r.get("session_id"), r["terminal_id"], r["workspace_id"])
        parent = by_terminal.get(o.get("parent_terminal_id")) or by_session.get(o.get("parent_session_id"))
        if parent is r:
            parent = None
        r["origin"] = o["origin"]
        r["origin_evidence"] = o.get("evidence")
        r["parent_session_id"] = o.get("parent_session_id")
        r["parent_label"] = o.get("parent_label")
        r["parent_terminal_id"] = parent["terminal_id"] if parent else None


def workspace_meta(host):
    res = U.superset("workspaces", "list", *host.snapshot_flags, check=False)
    try:
        rows = json.loads(res.stdout) if res.returncode == 0 else []
    except json.JSONDecodeError:
        rows = []
    rows = rows if isinstance(rows, list) else rows.get("workspaces", [])
    return {r["id"]: r for r in rows}


def dormant_rows(host, snap, meta, binds, me, own_ws):
    """Rows for this machine's detached agent tabs (see dormant_terminals). A tab with
    no agent binding is a plain shell and is skipped."""
    seen = {t["id"] for ws in snap.get("workspaces", []) for t in ws.get("terminals", [])}
    rows = []
    for tid, (ws_id, title, _) in sorted(dormant_terminals(seen).items()):
        wmeta = meta.get(ws_id)
        b = binds.get(tid) or {}
        tags = [t for t in ((wmeta or {}).get("tags") or "").split(",") if t]
        if (not wmeta or wmeta.get("archivedAt") or tid == me or ws_id == own_ws or SELF_TAG in tags
                or b.get("agent") not in ("claude", "codex")):
            continue
        row = {
            "host": host.name,
            "local": True,
            "workspace_id": ws_id,
            "workspace": wmeta.get("name"),
            "project": wmeta.get("projectName"),
            "branch": wmeta.get("branch"),
            "worktree": wmeta.get("worktreePath"),
            "workspace_tags": tags,
            "terminal_id": tid,
            "title": title,
            "glyph": U.glyph_of(title),
            "agent": b["agent"],
            "state": "dormant",
            "dormant": True,
            "session_id": b.get("session_id"),
            "bound_event": b.get("last_event"),
            "bound_last_event_at": iso(b.get("last_event_at")),
            "workspace_type": wmeta.get("type"),
            "role": role_of(wmeta.get("type"), wmeta.get("branch"), title),
            "link": f"paradev://v2-workspace/{ws_id}?terminalId={tid}",
            "web_url": (wmeta.get("webUrl") or f"https://app.paradev.com/workspaces/{ws_id}") + f"?terminalId={tid}",
        }
        summary, path = local_summary(b["agent"], b)
        row["transcript"] = path
        row.update(summary)
        rows.append(row)
    return rows


def collect(selectors, do_index):
    me = os.environ.get("PARADEV_TERMINAL_ID") or os.environ.get("SUPERSET_TERMINAL_ID")
    own_ws = own_workspace()
    warnings = []
    if do_index:
        err = memex_index()
        if err:
            warnings.append(f"memex index failed: {err}")
    hosts = U.list_hosts()
    if selectors:
        picked = [U.match_host(hosts, s) for s in selectors]
        hosts = [h for h in picked if h]
    skipped = [{"host": h.name, "reason": "offline"} for h in hosts if not h.online]
    binds = bindings()
    rows = []
    for host in [h for h in hosts if h.online]:
        snap = U.superset("snapshot", *host.snapshot_flags, check=False)
        if snap.returncode != 0 or not snap.stdout.strip():
            skipped.append({"host": host.name, "reason": (snap.stderr.strip() or "empty snapshot")[:200]})
            continue
        meta = workspace_meta(host)
        for ws in json.loads(snap.stdout).get("workspaces", []):
            wmeta = meta.get(ws["id"], {})
            tags = [t for t in (wmeta.get("tags") or "").split(",") if t]
            if SELF_TAG in tags or ws["id"] == own_ws:
                continue
            for t in ws.get("terminals", []):
                agent = t.get("agent") or {}
                if not agent or t["id"] == me:
                    continue
                b = binds.get(t["id"], {}) if host.local else {}
                row = {
                    "host": host.name,
                    "local": host.local,
                    "workspace_id": ws["id"],
                    "workspace": ws.get("name"),
                    "project": ws.get("project") or wmeta.get("projectName"),
                    "branch": ws.get("branch"),
                    "worktree": wmeta.get("worktreePath"),
                    "workspace_tags": tags,
                    "terminal_id": t["id"],
                    "title": t.get("title"),
                    "glyph": U.glyph_of(t.get("title")),
                    "agent": agent.get("id"),
                    "state": agent.get("state"),
                    "session_id": b.get("session_id"),
                    "bound_event": b.get("last_event"),
                    "bound_last_event_at": iso(b.get("last_event_at")),
                    "workspace_type": wmeta.get("type"),
                    "role": role_of(wmeta.get("type"), ws.get("branch"), t.get("title")),
                    "link": f"paradev://v2-workspace/{ws['id']}?terminalId={t['id']}",
                    "web_url": (wmeta.get("webUrl") or f"https://app.paradev.com/workspaces/{ws['id']}")
                               + f"?terminalId={t['id']}",
                }
                if host.local:
                    summary, path = local_summary(agent.get("id"), b)
                    row["transcript"] = path
                    row.update(summary)
                else:
                    row.update(remote_summary(host, ws["id"], t["id"]))
                rows.append(row)
        if host.local:
            rows += dormant_rows(host, json.loads(snap.stdout), meta, binds, me, own_ws)
    mx =memex_sessions(sorted({r["session_id"] for r in rows if r.get("session_id")}))
    for r in rows:
        r["memex"] = mx.get(r.get("session_id")) if r["local"] else None
    link_parents(rows)
    open_ids = {r.get("session_id") for r in rows}
    closed = sorted({r["parent_session_id"] for r in rows
                     if r.get("parent_session_id") and r["parent_session_id"] not in open_ids})
    labels = memex_sessions(closed)
    for r in rows:
        if r.get("parent_session_id") in labels and not r.get("parent_terminal_id"):
            r["parent_closed_label"] = labels[r["parent_session_id"]].get("label")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "hosts": [{"name": h.name, "id": h.id, "local": h.local, "online": h.online} for h in hosts],
        "skipped": skipped,
        "warnings": warnings,
        "count": len(rows),
        "sessions": rows,
    }


def digest(path):
    """Compact plain-text view of a collected file, sized for the model's context
    (about 1.5 KB per session) instead of the full excerpts."""
    data = json.load(open(path))
    print(f"generated_at {data['generated_at']}  sessions {data['count']}  skipped {data['skipped']}  "
          f"warnings {data['warnings']}")
    for s in data["sessions"]:
        mx = s.get("memex") or {}
        print("\n## " + " | ".join(str(x) for x in (
            s["terminal_id"], s["host"], s.get("role"), s["agent"], s["state"], s.get("project"), s.get("branch"),
            (s.get("session_id") or "remote")[:8])))
        print("title:", s.get("title"))
        if mx.get("label"):
            print("memex label:", trunc(mx["label"], 200), "| last_at:", mx.get("last_at"))
        for key, limit in (("first_prompt", 300), ("last_user_message", 400), ("final_message", 700)):
            if s.get(key):
                print(f"{key}:", " ".join(trunc(s[key], limit).split()))
        print("origin:", s.get("origin"), "| parent terminal:", s.get("parent_terminal_id") or "-",
              "| parent session:", (s.get("parent_session_id") or "-")[:8], "|", s.get("origin_evidence"))
        if s.get("pending_tool_use"):
            print("pending_tool_use:", (s["pending_tool_use"] or {}).get("name"))
        if s.get("transcript_tail"):
            print("tail:", " ".join(s["transcript_tail"][-900:].split()))


def summary(path):
    """A few lines for the standup: counts plus each session waiting on Jake (title glyph 🙏 or 🤷,
    or a pending tool call). Far smaller than the digest."""
    data = json.load(open(path))
    rows = data["sessions"]
    # A dormant tab's pending tool call died with the GUI, not a prompt for Jake; its glyph still counts.
    waiting = [s for s in rows if (s.get("glyph") in ("🙏", "🤷"))
               or (s.get("pending_tool_use") and not s.get("dormant"))]
    working = [s for s in rows if s.get("state") == "working"]
    dormant = [s for s in rows if s.get("dormant")]
    print(f"open sessions {len(rows)}  working {len(working)}  dormant {len(dormant)}  waiting on Jake {len(waiting)}")
    for s in waiting:
        print("-", " | ".join(str(x) for x in (s.get("title"), s.get("project"), s.get("branch"), s.get("host"),
                                               "dormant" if s.get("dormant") else None) if x))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-index", action="store_true", help="skip refreshing the memex index first")
    ap.add_argument("--host", action="append", help="only this host (name, id or 'local'); repeatable")
    ap.add_argument("--digest", metavar="FILE", help="print a compact text view of a collected FILE and exit")
    ap.add_argument("--summary", metavar="FILE", help="print counts and who is waiting on Jake from a collected FILE and exit")
    ap.add_argument("--out", metavar="FILE", help="write the JSON here instead of stdout")
    args = ap.parse_args()
    if args.digest:
        digest(args.digest)
        return
    if args.summary:
        summary(args.summary)
        return
    data = collect(args.host, not args.no_index)
    if args.out:
        with open(args.out, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(json.dumps({"out": args.out, "count": data["count"], "skipped": data["skipped"],
                          "warnings": data["warnings"]}))
    else:
        U.out(data)


if __name__ == "__main__":
    main()

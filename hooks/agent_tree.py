#!/usr/bin/env python3
"""Global agent tree: who started each agent session, Jake or another agent.

One append-only log per machine, ~/.claude/state/agent-tree/events.jsonl
(AGENT_TREE_LOG overrides), shared by Claude and Codex. Two kinds of event:

  boot   written by a SessionStart hook in every new or resumed session:
         session id, harness, source, cwd, and the Paradev terminal and
         workspace it runs in (from PARADEV_/SUPERSET_ env).
  spawn  written when an agent starts another agent session through the
         Paradev CLI (`workspaces create --agent`, `agents create`,
         `sessions create`, `terminals create --command claude|codex`):
         the parent's session id, terminal and workspace, and the child's
         workspace and terminal ids parsed from the command's JSON output.
         Claude records it from a PostToolUse(Bash) hook, Codex from its
         post_tool_use hook; `backfill` recovers spawns from transcripts
         written before the hooks existed; automations call record_spawn().

A session's origin is then: the spawn whose child terminal is the session's
terminal (or whose child workspace is its workspace, booted within minutes
of the spawn) -> that parent; a boot with no matching spawn -> Jake; no boot
record at all (older than the log, or another machine) -> unknown.

The hook never blocks or prints: any error is swallowed so a session starts
and every tool call proceeds regardless.

Usage:
  agent_tree.py hook --harness claude|codex     (stdin: the hook's JSON)
  agent_tree.py backfill [TRANSCRIPT...] [--days N]  (default: recent transcripts)
  agent_tree.py origin --session ID [--terminal ID] [--workspace ID]
"""

import argparse
import json
import os
import re
import socket
import sys
import time

LOG = os.environ.get("AGENT_TREE_LOG") or os.path.expanduser("~/.claude/state/agent-tree/events.jsonl")
WS_ONLY_WINDOW_S = 900

SPAWN_RE = re.compile(
    r"\b(?:paradev|superset)\s+(?:"
    r"(?:workspaces|ws)\s+create\b(?=.*--agent\b)"
    r"|agents\s+create\b"
    r"|sessions\s+create\b"
    r"|terminals\s+create\b(?=.*--command\b.*\b(?:claude|codex)\b)"
    r")", re.S)
ARG_RE = r"--{name}(?:=|\s+)(?:'([^']*)'|\"([^\"]*)\"|(\S+))"


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def env(*names):
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return None


def append(event):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = json.dumps(event, ensure_ascii=False) + "\n"
    fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode())
    finally:
        os.close(fd)


# --- Parsing a spawn command and its output -------------------------------------

def arg(command, name):
    m = re.search(ARG_RE.format(name=name), command)
    v = next((g for g in m.groups() if g), None) if m else None
    return None if v and v.startswith("$") else v  # a shell variable, not a value


def first_json(text):
    if not text:
        return None
    text = text.strip()
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        try:
            d = json.loads(candidate)
            if isinstance(d, dict):
                return d
        except (json.JSONDecodeError, ValueError):
            continue
    return None


def spawn_event(command, output, parent, harness, ts=None):
    """Spawn record for a Paradev CLI command that started an agent, else None."""
    if not command or not SPAWN_RE.search(command):
        return None
    d = first_json(output) or {}
    ws = (d.get("workspace") or {}).get("id") if isinstance(d.get("workspace"), dict) else None
    ws = ws or d.get("workspaceId") or arg(command, "workspace")
    terms = []
    for t in d.get("terminals") or []:
        if isinstance(t, dict) and t.get("id"):
            terms.append(t["id"])
    for a in d.get("agents") or []:
        if isinstance(a, dict):
            terms.append(a.get("terminalId") or a.get("sessionId"))
    if d.get("kind") == "terminal" and d.get("sessionId"):
        terms.append(d["sessionId"])
    terms.append(d.get("terminalId"))
    terms = sorted({t for t in terms if t})
    if not ws and not terms:
        return None  # failed command: nothing was started
    return {"event": "spawn", "ts": ts or now(), "harness": harness, **parent,
            "host_arg": arg(command, "host") or ("local" if "--local" in command else None),
            "child_workspace_id": ws, "child_terminal_ids": terms,
            "child_agent": arg(command, "agent"), "command": command[:300]}


# --- Hooks ----------------------------------------------------------------------

def hook(harness, payload):
    event = payload.get("hook_event_name") or payload.get("hookEventName") or ""
    sid = payload.get("session_id") or payload.get("sessionId") or env("CODEX_SESSION_ID")
    where = {"terminal_id": env("PARADEV_TERMINAL_ID", "SUPERSET_TERMINAL_ID"),
             "workspace_id": env("PARADEV_WORKSPACE_ID", "SUPERSET_WORKSPACE_ID")}
    if event.lower().replace("_", "") == "sessionstart":
        append({"event": "boot", "ts": now(), "harness": harness, "session_id": sid,
                "source": payload.get("source"), "cwd": payload.get("cwd") or os.getcwd(),
                "machine": socket.gethostname().split(".")[0], **where})
        return
    if event.lower().replace("_", "") != "posttooluse":
        return
    ti = payload.get("tool_input") or {}
    command = ti.get("command") if isinstance(ti, dict) else None
    command = command or (ti.get("cmd") if isinstance(ti, dict) else None)
    if isinstance(command, list):
        command = " ".join(map(str, command))
    resp = payload.get("tool_response") or payload.get("tool_output") or payload.get("output")
    if isinstance(resp, dict):
        resp = resp.get("stdout") or resp.get("output") or json.dumps(resp)
    parent = {"parent_session_id": sid, "parent_terminal_id": where["terminal_id"],
              "parent_workspace_id": where["workspace_id"], "machine": socket.gethostname().split(".")[0]}
    ev = spawn_event(command, resp if isinstance(resp, str) else None, parent, harness)
    if ev:
        append(ev)


def record_spawn(parent_label, command, output):
    """For non-agent launchers (launchd automations): parent is a label, not a session."""
    ev = spawn_event(command, output, {"parent_session_id": None, "parent_label": parent_label,
                                       "machine": socket.gethostname().split(".")[0]}, "automation")
    if ev:
        append(ev)
    return ev


# --- Backfill from transcripts -----------------------------------------------------

def backfill(path):
    """Spawn events found in one Claude or Codex transcript."""
    sid, tws, calls, out = None, None, {}, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            p = e.get("payload") or {}
            if e.get("type") == "session_meta":
                sid = p.get("session_id") or p.get("id")
                continue
            if e.get("type") == "event_msg" and p.get("type") == "item_completed":
                it = p.get("item") or {}
                if it.get("type") == "CommandExecution":
                    cmd = it.get("command")
                    cmd = cmd[-1] if isinstance(cmd, list) and cmd else cmd
                    ev = spawn_event(cmd, it.get("aggregated_output"),
                                     {"parent_session_id": sid, "parent_terminal_id": None,
                                      "parent_workspace_id": None}, "codex", e.get("timestamp"))
                    if ev:
                        out.append({**ev, "backfill": True})
                continue
            sid = sid or e.get("sessionId")
            content = (e.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("name") == "Bash":
                    calls[b.get("id")] = (b.get("input") or {}).get("command")
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                    content = b.get("content")
                    if isinstance(content, list):
                        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
                    ev = spawn_event(calls.pop(b["tool_use_id"]), content,
                                     {"parent_session_id": sid, "parent_terminal_id": None,
                                      "parent_workspace_id": None}, "claude", e.get("timestamp"))
                    if ev:
                        out.append({**ev, "backfill": True})
    return out


def backfill_into_log(*paths):
    """Append spawns found in these transcripts that the log doesn't have yet."""
    seen = {(e.get("parent_session_id"), e.get("child_workspace_id"), tuple(e.get("child_terminal_ids") or []))
            for e in load() if e.get("event") == "spawn"}
    added = 0
    for p in paths:
        for ev in backfill(p):
            key = (ev.get("parent_session_id"), ev.get("child_workspace_id"), tuple(ev.get("child_terminal_ids") or []))
            if key not in seen:
                seen.add(key)
                append(ev)
                added += 1
    return added


SPAWN_HINTS = (b"agents create", b"workspaces create", b"ws create", b"sessions create", b"terminals create")
TRANSCRIPT_ROOTS = ("~/.claude/projects", "~/.codex/sessions")
INDEX = os.path.join(os.path.dirname(LOG), "backfill-index.json")


def backfill_recent(days=21):
    """Backfill every Claude/Codex transcript touched in the last `days` that mentions a
    spawn command. A size+mtime index skips files already scanned unchanged."""
    try:
        with open(INDEX) as f:
            index = json.load(f)
    except (OSError, json.JSONDecodeError):
        index = {}
    cutoff = time.time() - days * 86400
    todo = []
    for root in TRANSCRIPT_ROOTS:
        for dirpath, _, files in os.walk(os.path.expanduser(root)):
            for name in files:
                if not name.endswith(".jsonl"):
                    continue
                path = os.path.join(dirpath, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_mtime < cutoff:
                    continue
                stamp = f"{st.st_size}:{int(st.st_mtime)}"
                if index.get(path) == stamp:
                    continue
                index[path] = stamp
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    continue
                if any(h in data for h in SPAWN_HINTS):
                    todo.append(path)
    added = backfill_into_log(*todo)
    index = {k: v for k, v in index.items() if os.path.exists(k)}
    os.makedirs(os.path.dirname(INDEX), exist_ok=True)
    with open(INDEX, "w") as f:
        json.dump(index, f)
    return {"scanned": len(todo), "added": added}


# --- Reading the tree -----------------------------------------------------------

def load(path=LOG):
    events = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return events


def _epoch(ts):
    try:
        return time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (TypeError, ValueError):
        return None


class Tree:
    def __init__(self, events=None):
        events = load() if events is None else events
        self.spawns = [e for e in events if e.get("event") == "spawn"]
        self.boots = {}
        for e in events:
            if e.get("event") == "boot" and e.get("session_id"):
                cur = self.boots.get(e["session_id"])
                if cur is None or (e.get("ts") or "") < (cur.get("ts") or ""):
                    self.boots[e["session_id"]] = e

    def origin(self, session_id=None, terminal_id=None, workspace_id=None):
        """{"origin": "agent"|"automation"|"jake"|"unknown", parent ids, evidence}."""
        boot = self.boots.get(session_id) if session_id else None
        terminal_id = terminal_id or (boot or {}).get("terminal_id")
        workspace_id = workspace_id or (boot or {}).get("workspace_id")
        hit = None
        if terminal_id:
            hit = next((s for s in reversed(self.spawns) if terminal_id in (s.get("child_terminal_ids") or [])), None)
        if not hit and workspace_id:
            b = _epoch((boot or {}).get("ts"))
            # Workspace-only match: only for spawns that recorded no terminal ids, and only
            # when this session's boot is logged close after the spawn. Without a boot time
            # any later tab Jake opened in the same workspace would look agent-spawned.
            for s in reversed(self.spawns) if b is not None else []:
                if s.get("child_workspace_id") != workspace_id or s.get("child_terminal_ids"):
                    continue
                st = _epoch(s.get("ts"))
                if st is not None and -60 <= b - st <= WS_ONLY_WINDOW_S:
                    hit = s
                    break
        if hit:
            kind = "automation" if hit.get("parent_label") else "agent"
            return {"origin": kind, "parent_session_id": hit.get("parent_session_id"),
                    "parent_terminal_id": hit.get("parent_terminal_id"), "parent_label": hit.get("parent_label"),
                    "evidence": "spawn log" + (" (backfilled from transcript)" if hit.get("backfill") else "")}
        if boot and boot.get("source") in (None, "startup", "clear"):
            return {"origin": "jake", "evidence": "booted with no spawn record"}
        return {"origin": "unknown", "evidence": "no boot record" if not boot else "resumed session, first boot not logged"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook")
    h.add_argument("--harness", default="claude")
    b = sub.add_parser("backfill")
    b.add_argument("paths", nargs="*", help="transcripts; none = every recent one (--days)")
    b.add_argument("--days", type=int, default=21)
    o = sub.add_parser("origin")
    o.add_argument("--session")
    o.add_argument("--terminal")
    o.add_argument("--workspace")
    a = ap.parse_args()
    if a.cmd == "hook":
        try:
            hook(a.harness, json.load(sys.stdin))
        except Exception:  # noqa: BLE001 - a hook must never break the session
            pass
        return
    if a.cmd == "backfill":
        res = {"added": backfill_into_log(*a.paths)} if a.paths else backfill_recent(a.days)
        print(json.dumps({**res, "log": LOG}))
        return
    print(json.dumps(Tree().origin(a.session, a.terminal, a.workspace), indent=2))


if __name__ == "__main__":
    main()

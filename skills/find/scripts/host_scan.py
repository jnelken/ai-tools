#!/usr/bin/env python3
"""Read-only /find scan of THIS machine: memex search -> main sessions -> live check.

Run on the other host through a throwaway Paradev terminal (see SKILL.md step 1b):

    python3 -I ~/.claude/skills/find/scripts/host_scan.py "<topic>" ["<identifier spelling>"]

Prints one JSON object between FIND_BEGIN and FIND_END so a terminal read can slice it out of
the shell noise, then FIND_EXIT=<code>. Never writes, resumes, kills or messages anything.
"""
import json
import os
import socket
import subprocess
import sys

MEMEX = ["memex", "--no-update-check"]
FIELDS = "score,session_id,project,ts,source,snippet,rolled_up_to"


def run(args, timeout=90):
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def search(query, mode):
    return run(
        MEMEX
        + ["search", query, "--non-interactive", "--content", "conversations", "--mode", mode,
           "--limit", "15", "--format", "jsonl", "--fields", FIELDS]
    )


def session_info(session_id):
    rows = run(
        MEMEX
        + ["sessions", "--non-interactive", "--session-id", session_id, "--origin", "all",
           "--format", "jsonl"]
    )
    return rows[0] if rows else {}


def live_sessions():
    """sessionId -> {pid, name, status, cwd} for Claude processes that are still alive."""
    live = {}
    base = os.path.expanduser("~/.claude/sessions")
    try:
        names = os.listdir(base)
    except OSError:
        return live
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(base, name)) as fh:
                d = json.load(fh)
            sid, pid = d.get("sessionId"), d.get("pid")
            if not sid or not pid:
                continue
            os.kill(pid, 0)
        except Exception:
            continue
        live[sid] = {k: d.get(k) for k in ("pid", "name", "status", "cwd")}
    return live


def main():
    if len(sys.argv) < 2:
        print("usage: host_scan.py <topic> [<identifier spelling>]", file=sys.stderr)
        return 2
    topic = sys.argv[1]
    alt = sys.argv[2] if len(sys.argv) > 2 else None
    hits = search(topic, "hybrid") + (search(alt, "lexical") if alt else [])

    # Roll subagent/workflow hits up to their main session; keep Claude sessions only.
    cands = {}
    for h in hits:
        sid = (h.get("rolled_up_to") or {}).get("session_id") or h.get("session_id")
        if not sid or sid.startswith("agent-") or h.get("source") not in (None, "claude"):
            continue
        c = cands.setdefault(sid, {"session_id": sid, "score": 0, "snippets": []})
        c["score"] = max(c["score"], h.get("score") or 0)
        if len(c["snippets"]) < 2:
            c["snippets"].append((h.get("snippet") or "")[:240].replace("\n", " "))

    live = live_sessions()
    out = []
    for c in sorted(cands.values(), key=lambda c: -c["score"])[:8]:
        info = session_info(c["session_id"])
        c.update(
            {
                "label": info.get("label"),
                "cwd": info.get("cwd"),
                "last_at": info.get("last_at"),
                "resume_cmd": info.get("resume_cmd"),
                "live": c["session_id"] in live,
                "live_info": live.get(c["session_id"]),
            }
        )
        out.append(c)

    print("FIND_BEGIN")
    print(json.dumps({"host": socket.gethostname(), "candidates": out}))
    print("FIND_END")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Read-only /find scan of THIS machine: memex search -> main sessions -> live check.

Runs on any host (macOS, Linux, WSL such as the OMEN). `scan_remote.py` ships it to another host
through a throwaway Paradev terminal, so it needs nothing deployed there but `memex` and python3:

    python3 -I host_scan.py "<topic>" ["<identifier spelling>"]

Prints the result as FIND:<nnn>:<chunk>| lines (a terminal screen wraps long lines, so the JSON is
cut into short numbered chunks that the reader sorts and joins), then FIND_EXIT=<code>. Never
writes, resumes, kills or messages anything.
"""
import glob
import json
import os
import shutil
import socket
import subprocess
import sys

MEMEX = ["memex", "--no-update-check"]
FIELDS = "score,session_id,project,ts,source,snippet,rolled_up_to"
CHUNK = 60


def is_wsl():
    try:
        with open("/proc/version") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


def os_name():
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return "wsl" if is_wsl() else "linux"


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


def pid_alive(pid, windows_side):
    """Windows PIDs (native Windows, or a WSL-visible C:\\Users profile) go through tasklist:
    os.kill(pid, 0) on Windows sends CTRL_C_EVENT instead of probing."""
    if windows_side or sys.platform == "win32":
        exe = "tasklist" if sys.platform == "win32" else "tasklist.exe"
        try:
            out = subprocess.run([exe, "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                                 text=True, timeout=20).stdout
        except Exception:
            return False
        return any(str(pid) == part for line in out.splitlines() for part in line.split())
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def session_dirs():
    """(dir, windows_side) for every Claude config home this host can see."""
    dirs = []
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    dirs.append((os.path.join(home, "sessions"), sys.platform == "win32"))
    if is_wsl():
        for win in glob.glob("/mnt/c/Users/*/.claude/sessions"):
            dirs.append((win, True))
    return dirs


def live_sessions():
    """sessionId -> {pid, name, status, cwd} for Claude processes that are still alive."""
    live = {}
    for base, windows_side in session_dirs():
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(base, name)) as fh:
                    d = json.load(fh)
                sid, pid = d.get("sessionId"), d.get("pid")
                if not sid or not pid or not pid_alive(pid, windows_side):
                    continue
            except Exception:
                continue
            live[sid] = {k: d.get(k) for k in ("pid", "name", "status", "cwd")}
    return live


def emit(payload):
    text = json.dumps(payload, separators=(",", ":"))
    for i in range(0, len(text), CHUNK):
        print(f"FIND:{i // CHUNK:03d}:{text[i:i + CHUNK]}|")


def main():
    if len(sys.argv) < 2:
        print("usage: host_scan.py <topic> [<identifier spelling>]", file=sys.stderr)
        return 2
    base = {"host": socket.gethostname(), "os": os_name()}
    if not shutil.which(MEMEX[0]):
        emit({**base, "error": "memex not found on PATH", "candidates": []})
        return 3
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
            c["snippets"].append((h.get("snippet") or "")[:140].replace("\n", " "))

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

    emit({**base, "candidates": out})
    return 0


if __name__ == "__main__":
    code = main()
    print(f"FIND_EXIT={code}")
    sys.exit(code)

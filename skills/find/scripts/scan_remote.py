#!/usr/bin/env python3
"""Run host_scan.py on other Paradev hosts through a throwaway terminal and return their candidates.

    python3 scan_remote.py <host[,host...]|all> "<topic>" ["<identifier spelling>"] [--include-local]

A host is a Paradev host name or id (jake2, JMIV, OMEN, ...), matched case-insensitively against
`superset hosts list`. `all` means every online host except this machine. The scan is read-only:
host_scan.py travels base64-encoded inside the terminal command, so the target needs only `memex`
and python3 (macOS, Linux or WSL), not a deployed ai-tools. The terminal is closed afterwards.

Prints one JSON object {"results": [...]}. Each result has a `host` and a `status`:
ok | not_registered | offline | no_workspace | no_output | error, plus `candidates` when ok.
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = "superset"


def cli(*args, timeout=240):
    r = subprocess.run([CLI, *args, "--json"], capture_output=True, text=True, timeout=timeout)
    text = r.stdout.strip()
    try:
        return r.returncode, json.loads(text)
    except ValueError:
        return r.returncode, text or r.stderr.strip()


def screen_text(data):
    """terminals read returns text, or JSON wrapping it; flatten either to one string."""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for key in ("text", "screen", "content", "output"):
            if isinstance(data.get(key), str):
                return data[key]
        if isinstance(data.get("lines"), list):
            return "\n".join(map(str, data["lines"]))
    return json.dumps(data)


def build_command(topic, alt):
    with open(os.path.join(HERE, "host_scan.py"), "rb") as fh:
        blob = base64.b64encode(fh.read()).decode()
    args = " ".join(shlex.quote(a) for a in (topic, alt) if a)
    boot = f"import base64;exec(base64.b64decode('{blob}'))"
    return f'PY=$(command -v python3 || command -v python); "$PY" -I -c "{boot}" {args}'


def parse(screen):
    chunks = {}
    for m in re.finditer(r"^FIND:(\d{3}):(.*)\|\s*$", screen, re.M):
        chunks.setdefault(int(m.group(1)), m.group(2))
    if not chunks:
        return None
    try:
        return json.loads("".join(chunks[i] for i in sorted(chunks)))
    except ValueError:
        return None


def scan(host, command):
    flag = ["--local"] if host.get("online") == "local" else ["--host", host["id"]]
    code, ws = cli("workspaces", "list", *flag)
    if code or not isinstance(ws, list) or not ws:
        return {"host": host["name"], "status": "no_workspace"}
    workspace = ws[0]["id"]
    code, made = cli("terminals", "create", *flag, "--workspace", workspace, "--command",
                     command + "; echo FIND_EXIT=$?")
    terminal = made.get("terminalId") if isinstance(made, dict) else None
    if code or not terminal:
        return {"host": host["name"], "status": "error", "detail": f"terminal create failed: {made}"}
    try:
        cli("terminals", "wait", *flag, "--workspace", workspace, "--terminal", terminal,
            "--match", r"FIND_EXIT=\d", "--timeout", "180", timeout=200)
        _, raw = cli("terminals", "read", *flag, "--workspace", workspace, "--terminal", terminal,
                     "--max-lines", "600")
        screen = screen_text(raw)
    finally:
        cli("terminals", "close", *flag, "--workspace", workspace, "--terminal", terminal)
    payload = parse(screen)
    if payload is None:
        tail = [ln for ln in screen.splitlines() if ln.strip()][-8:]
        return {"host": host["name"], "status": "no_output",
                "detail": "no scan output; memex or python3 missing, or the scan timed out",
                "tail": [ln[:160] for ln in tail]}
    status = "error" if payload.get("error") else "ok"
    return {"status": status, **payload}


def main():
    argv = [a for a in sys.argv[1:] if a != "--include-local"]
    include_local = "--include-local" in sys.argv[1:]
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    spec, topic, alt = argv[0], argv[1], (argv[2] if len(argv) > 2 else None)
    _, hosts = cli("hosts", "list")
    if not isinstance(hosts, list):
        print(json.dumps({"results": [{"host": spec, "status": "error", "detail": str(hosts)}]}))
        return 1

    if spec.lower() == "all":
        wanted = [h for h in hosts if h.get("online") == "yes"]
        results = [{"host": h["name"], "status": "offline"} for h in hosts
                   if h.get("online") not in ("yes", "local")]
    else:
        wanted, results = [], []
        for name in (s.strip() for s in spec.split(",") if s.strip()):
            h = next((h for h in hosts if name.lower() in (h["name"].lower(), h["id"])), None)
            if h is None:
                results.append({"host": name, "status": "not_registered"})
            elif h.get("online") == "local" and not include_local:
                results.append({"host": h["name"], "status": "this_machine"})
            elif h.get("online") not in ("yes", "local"):
                results.append({"host": h["name"], "status": "offline"})
            else:
                wanted.append(h)

    command = build_command(topic, alt)
    with ThreadPoolExecutor(max_workers=max(1, len(wanted))) as pool:
        results += list(pool.map(lambda h: scan(h, command), wanted))
    print(json.dumps({"results": results}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

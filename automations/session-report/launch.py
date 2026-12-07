#!/usr/bin/env python3
"""Start one scheduled session-report run as a full Claude session in a Paradev tab.

The report publishes a Claude Artifact, and headless `claude -p` has no Artifact
tool, so the run can't go through bin/skill-automation. Paradev's own
automations need the Pro plan. Instead launchd runs this script, which opens
`/session-report unattended` as an interactive Claude agent in the dedicated
project-less workspace whose id is in
~/.claude/automations/session-report/state/workspace-id.

That workspace holds nothing but report runs, so the previous runs' tabs are
closed first and only the latest one stays open to read.

Usage: launch.py [--dry-run]
"""

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "hooks"))
import agent_tree  # noqa: E402

STATE = os.path.expanduser("~/.claude/automations/session-report/state")
PROMPT = "/session-report unattended"


def paradev(*args):
    res = subprocess.run(["paradev", *args, "--json"], capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise SystemExit(f"paradev {' '.join(args)}: {(res.stderr or res.stdout).strip()[:300]}")
    return json.loads(res.stdout) if res.stdout.strip() else {}


def main():
    dry = "--dry-run" in sys.argv[1:]
    try:
        ws = open(os.path.join(STATE, "workspace-id")).read().strip()
    except OSError:
        raise SystemExit(f"launch: no workspace id in {STATE}/workspace-id")
    terms = paradev("terminals", "list", "--local", "--workspace", ws)
    terms = terms if isinstance(terms, list) else terms.get("sessions") or terms.get("terminals") or []
    for t in terms:
        tid = t.get("terminalId") or t.get("id")
        print(f"close previous run tab {tid} {t.get('title') or ''}".rstrip())
        if tid and not dry:
            paradev("terminals", "close", "--local", "--workspace", ws, "--terminal", tid)
    print(f"start {PROMPT!r} in workspace {ws}")
    if not dry:
        args = ["agents", "create", "--local", "--workspace", ws, "--agent", "claude", "--prompt", PROMPT]
        out = paradev(*args)
        agent_tree.record_spawn("automation:session-report", "paradev " + " ".join(args), json.dumps(out))
        print(json.dumps(out)[:500])


if __name__ == "__main__":
    main()

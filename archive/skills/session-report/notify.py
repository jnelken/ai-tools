#!/usr/bin/env python3
"""DM Jake on Slack that the session report was updated.

Posts with Jake's own user token (Keychain service `slack-pr-review-user-token`,
the one automations/pr-review-batch/flush.py uses; it has chat:write) to his
DM with himself. Exit 0 and print the message ts on success.

Also shows a Paradev desktop banner on this machine; clicking it opens the
terminal that ran the report (skip with --no-desktop).

Usage: notify.py --url ARTIFACT_URL --summary "33 sessions · 9 goals · 1 blocked" [--dry-run] [--no-desktop]
"""

import argparse
import getpass
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

TOKEN_SERVICE = "slack-pr-review-user-token"
JAKE = os.environ.get("SESSION_REPORT_SLACK_USER", "U09K1SJTVSM")
SLACK_API = os.environ.get("SESSION_REPORT_SLACK_API", "https://slack.com/api").rstrip("/")


def token():
    user = os.environ.get("USER") or getpass.getuser()
    res = subprocess.run(["security", "find-generic-password", "-s", TOKEN_SERVICE, "-a", user, "-w"],
                         capture_output=True, text=True)
    if res.returncode != 0 or not res.stdout.strip():
        sys.exit(f"notify: no Slack token in Keychain service {TOKEN_SERVICE}")
    return res.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--summary", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-desktop", action="store_true")
    a = ap.parse_args()
    text = f":clipboard: Open-sessions report updated: {a.summary}\n<{a.url}|Open the report>"
    if a.dry_run:
        print(text)
        return
    payload = json.dumps({"channel": JAKE, "text": text, "unfurl_links": False}).encode()
    req = urllib.request.Request(f"{SLACK_API}/chat.postMessage", data=payload, method="POST", headers={
        "Authorization": f"Bearer {token()}", "Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode())
    except (urllib.error.URLError, OSError, ValueError) as e:
        sys.exit(f"notify: http: {e}")
    if not body.get("ok"):
        sys.exit(f"notify: slack: {body.get('error', 'not ok')}")
    result = {"ok": True, "channel": body.get("channel"), "ts": body.get("ts")}
    if not a.no_desktop:
        res = subprocess.run(["paradev", "notifications", "show", "Session report updated", "--body", a.summary,
                              "--json"], capture_output=True, text=True)
        result["desktop"] = "shown" if res.returncode == 0 else (res.stderr or res.stdout).strip()[:200]
    print(json.dumps(result))


if __name__ == "__main__":
    main()

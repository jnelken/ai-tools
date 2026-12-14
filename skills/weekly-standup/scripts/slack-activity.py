#!/usr/bin/env python3
"""List Jake's own Slack messages in a date window, for spotting work GitHub never saw.

Read-only. Uses Jake's user token from Keychain service `slack-pr-review-user-token`
(the one bin/slack-post uses; it has search:read), so it works without the claude.ai
Slack connector. Searches `from:<@me>` across public channels, private channels and DMs.

Usage:
  slack-activity.py --since 2026-11-30 --until 2026-12-06 [--chars 220]

Dates are inclusive days in America/New_York. Output is TSV, oldest first:
  time_et  channel  text (newlines flattened, truncated to --chars)
followed by per-channel and per-day message counts.
"""

import argparse
import getpass
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
TOKEN_SERVICE = "slack-pr-review-user-token"


def token():
    user = os.environ.get("USER") or getpass.getuser()
    res = subprocess.run(["security", "find-generic-password", "-s", TOKEN_SERVICE, "-a", user, "-w"],
                         capture_output=True, text=True)
    if res.returncode != 0 or not res.stdout.strip():
        sys.exit(f"slack-activity: no Slack token in Keychain service {TOKEN_SERVICE}")
    return res.stdout.strip()


def call(tok, method, **params):
    url = f"https://slack.com/api/{method}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(int(e.headers.get("Retry-After", "5")))
                continue
            raise
        if not out.get("ok"):
            sys.exit(f"slack-activity: {method}: {out.get('error')}")
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--chars", type=int, default=220)
    a = ap.parse_args()

    since = datetime.strptime(a.since, "%Y-%m-%d").date()
    until = datetime.strptime(a.until, "%Y-%m-%d").date()
    # Slack's after:/before: are exclusive days in the workspace's zone (ET for Concentro).
    query = f"from:me after:{since - timedelta(days=1)} before:{until + timedelta(days=1)}"
    tok = token()
    rows, page = [], 1
    while True:
        out = call(tok, "search.messages", query=query, sort="timestamp", sort_dir="asc",
                   count=100, page=page)
        msgs = out["messages"]
        for m in msgs["matches"]:
            ts = datetime.fromtimestamp(float(m["ts"]), ET)
            if not (since <= ts.date() <= until):
                continue
            ch = m.get("channel") or {}
            name = ch.get("name") or ch.get("id") or "?"
            if ch.get("is_im"):
                name = f"DM:{name}"
            elif ch.get("is_mpim"):
                name = "group-DM"
            text = " ".join((m.get("text") or "").split())
            rows.append((ts, name, text[:a.chars]))
        pages = msgs.get("paging", {}).get("pages", 1)
        if page >= pages:
            break
        page += 1

    rows.sort()
    print(f"# query\t{query}\t{len(rows)} messages")
    print("time_et\tchannel\ttext")
    for ts, name, text in rows:
        print(f"{ts:%a %m-%d %H:%M}\t{name}\t{text}")
    print("# per_channel")
    for name, n in Counter(r[1] for r in rows).most_common():
        print(f"# {name}\t{n}")
    print("# per_day")
    for day, n in sorted(Counter(r[0].strftime("%a %Y-%m-%d") for r in rows).items(), key=lambda kv: kv[0][4:]):
        print(f"# {day}\t{n}")


if __name__ == "__main__":
    main()

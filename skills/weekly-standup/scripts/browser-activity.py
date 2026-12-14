#!/usr/bin/env python3
"""Estimate where Jake's browser time went in a date window, per site and page title.

Read-only. Two sources, picked automatically:

  aw      ActivityWatch at localhost:5600 (aw-watcher-web-chrome events, kept only while
          Jake was not AFK and Chrome was the frontmost app). Measured active time.
  chrome  Chrome history for the work profile only (default "Profile 1" =
          Jake@Concentro). Chrome's own visit_duration counts tabs left open for days, so
          it is ignored: each visit is credited the gap to the next visit, capped at
          --cap minutes, and a gap longer than --gap minutes ends the session.
          A heuristic, labeled as one in the output.

Usage:
  browser-activity.py --since 2026-11-30 --until 2026-12-06 [--source auto|aw|chrome]
                      [--profile "Profile 1"] [--top 40] [--titles 4]

Dates are inclusive days in America/New_York. Output is TSV, one row per domain sorted by
minutes, then a per-day total. Never reads any other Chrome profile.
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
AW = "http://localhost:5600/api/0"
CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")
WEBKIT_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)


def window(since, until):
    start = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=ET)
    end = datetime.strptime(until, "%Y-%m-%d").replace(tzinfo=ET) + timedelta(days=1)
    return start, end


def domain(url):
    host = urlsplit(url).hostname or url.split(":", 1)[0]
    return host[4:] if host.startswith("www.") else host


def aw_available():
    try:
        with urllib.request.urlopen(f"{AW}/info", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def aw_events(start, end):
    with urllib.request.urlopen(f"{AW}/buckets/", timeout=5) as r:
        buckets = json.load(r)
    with urllib.request.urlopen(f"{AW}/info", timeout=5) as r:
        host = json.load(r)["hostname"]
    # Only this machine's work-profile buckets. The personal Chrome profile reports a custom
    # hostname (jake1-personal) so its bucket can be synced to the personal Mac; skip it.
    web_ids = sorted(b for b, v in buckets.items()
                     if b.startswith("aw-watcher-web-chrome") and v.get("hostname") in (host, "unknown"))
    if not web_ids:
        sys.exit("browser-activity: ActivityWatch is running but has no aw-watcher-web-chrome bucket "
                 "(install the Web Watcher extension in the Jake@Concentro Chrome profile)")
    pick = lambda prefix: next(b for b in sorted(buckets) if b.startswith(prefix))
    # The extension can leave a stray "aw-watcher-web-chrome" bucket (hostname unknown) beside the
    # "_<host>" one, so read every web bucket instead of letting find_bucket pick one.
    web_union = ", ".join(f'query_bucket("{b}")' for b in web_ids)
    query = [
        f'afk = flood(query_bucket("{pick("aw-watcher-afk_")}"));',
        'not_afk = filter_keyvals(afk, "status", ["not-afk"]);',
        f'win = flood(query_bucket("{pick("aw-watcher-window_")}"));',
        'chrome = filter_keyvals(win, "app", ["Google Chrome"]);',
        f'web = flood(concat({web_union}));' if len(web_ids) > 1 else f'web = flood({web_union});',
        'web = filter_period_intersect(web, not_afk);',
        'web = filter_period_intersect(web, chrome);',
        'RETURN = web;',
    ]
    body = json.dumps({"timeperiods": [f"{start.isoformat()}/{end.isoformat()}"], "query": query}).encode()
    req = urllib.request.Request(f"{AW}/query/", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        events = json.load(r)[0]
    for e in events:
        ts = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).astimezone(ET)
        yield ts, e["data"].get("url", ""), e["data"].get("title", ""), e["duration"] / 60


def chrome_events(start, end, profile, gap, cap):
    src = os.path.join(CHROME_DIR, profile, "History")
    if not os.path.exists(src):
        sys.exit(f"browser-activity: no Chrome history at {src}")
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "History")
        shutil.copy2(src, db)  # the live file is locked while Chrome runs
        to_wk = lambda dt: int((dt - WEBKIT_EPOCH).total_seconds() * 1_000_000)
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT v.visit_time, u.url, u.title FROM visits v JOIN urls u ON u.id = v.url "
            "WHERE v.visit_time >= ? AND v.visit_time < ? ORDER BY v.visit_time",
            (to_wk(start), to_wk(end))).fetchall()
        con.close()
    times = [(WEBKIT_EPOCH + timedelta(microseconds=t)).astimezone(ET) for t, _, _ in rows]
    for i, (_, url, title) in enumerate(rows):
        nxt = times[i + 1] if i + 1 < len(times) else None
        mins = (nxt - times[i]).total_seconds() / 60 if nxt else cap
        credit = min(mins, cap) if mins <= gap else min(cap, 2)  # last visit of a session
        yield times[i], url, title or "", credit


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--source", choices=["auto", "aw", "chrome"], default="auto")
    ap.add_argument("--profile", default="Profile 1", help='Chrome profile dir (default "Profile 1")')
    ap.add_argument("--gap", type=float, default=15, help="minutes of silence that end a session")
    ap.add_argument("--cap", type=float, default=10, help="max minutes credited to one visit")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--titles", type=int, default=4)
    a = ap.parse_args()

    start, end = window(a.since, a.until)
    source = a.source
    if source == "auto":
        source = "aw" if aw_available() else "chrome"
    if source == "aw":
        events = list(aw_events(start, end))
        note = "ActivityWatch: measured active Chrome time (not AFK, Chrome frontmost)"
    else:
        events = list(chrome_events(start, end, a.profile, a.gap, a.cap))
        note = (f"Chrome history, {a.profile}: heuristic (visit credited the gap to the next visit, "
                f"capped at {a.cap:g} min; gaps over {a.gap:g} min end a session)")

    by_domain = defaultdict(float)
    by_title = defaultdict(lambda: defaultdict(float))
    by_day = defaultdict(float)
    span = {}
    for ts, url, title, mins in events:
        d = domain(url)
        by_domain[d] += mins
        by_title[d][title.strip()[:90] or "(untitled)"] += mins
        by_day[ts.strftime("%a %Y-%m-%d")] += mins
        first, last = span.get(d, (ts, ts))
        span[d] = (min(first, ts), max(last, ts))

    total = sum(by_domain.values())
    print(f"# source\t{source}\t{note}")
    print(f"# window\t{start:%Y-%m-%d %H:%M} -> {end - timedelta(minutes=1):%Y-%m-%d %H:%M} America/New_York")
    print(f"# total_hours\t{total / 60:.1f}")
    print("minutes\tdomain\tfirst_seen\tlast_seen\ttop_titles")
    for d, mins in sorted(by_domain.items(), key=lambda kv: -kv[1])[:a.top]:
        titles = sorted(by_title[d].items(), key=lambda kv: -kv[1])[:a.titles]
        first, last = span[d]
        print(f"{mins:.0f}\t{d}\t{first:%a %H:%M}\t{last:%a %H:%M}\t"
              + " | ".join(f"{t} ({m:.0f}m)" for t, m in titles))
    print("# per_day_hours")
    for day in sorted(by_day, key=lambda s: s[4:]):
        print(f"# {day}\t{by_day[day] / 60:.1f}")


if __name__ == "__main__":
    main()

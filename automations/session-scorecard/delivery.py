"""Aggregate GitHub throughput and non-idle ActivityWatch time on the coordinator."""
from datetime import timedelta, timezone
import json
import subprocess
from urllib.parse import urlencode
from urllib.request import urlopen

from collect import parse_timestamp

AFK = 'http://127.0.0.1:5600/api/0/buckets/aw-watcher-afk_jake1'


def utc(stamp):
    return stamp.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def merges(start, end):
    query = f'is:pr author:@me merged:{utc(start)}..{utc(end - timedelta(seconds=1))}'
    raw = subprocess.check_output(['/opt/homebrew/bin/gh', 'api', '-X', 'GET', 'search/issues',
                                   '-f', 'q=' + query, '-f', 'per_page=1'],
                                  stderr=subprocess.DEVNULL, timeout=30)
    result = json.loads(raw)
    if result['incomplete_results']:
        raise ValueError('partial GitHub search')
    return int(result['total_count'])


def active_minutes(events, start, end):
    # Clip to the period, taking the union so watcher restarts cannot double-count.
    cursor = start.timestamp()
    total = 0
    for row in sorted(events, key=lambda r: parse_timestamp(r['timestamp'])):
        if row['data']['status'] != 'not-afk':
            continue
        left = parse_timestamp(row['timestamp']).timestamp()
        right = min(left + row['duration'], end.timestamp())
        total += max(0, right - max(cursor, left))
        cursor = max(cursor, right)
    return total / 60


def activity(start, end):
    with urlopen(AFK, timeout=5) as response:
        created = parse_timestamp(json.load(response)['created']).astimezone(start.tzinfo)
    if created > start:
        start = (created + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    if start >= end:
        return start, None
    params = urlencode(dict(start=utc(start - timedelta(days=1)), end=utc(end), limit=-1))
    with urlopen(AFK + '/events?' + params, timeout=10) as response:
        events = json.load(response)
    return start, active_minutes(events, start, end) or None


def delivery(start, end):
    unavailable = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)
    try:
        count = merges(start, end)
    except unavailable:
        count = None
    try:
        since, minutes = activity(start, end)
        matched = (merges(since, end) if since != start else count) if minutes else None
    except unavailable:
        minutes = matched = None
    return [count, since.date().isoformat() if minutes else None, minutes, matched]


def table(rows):
    body = ['## Delivery and attention', '', 'Measure | Prior | Recent', '---|---:|---:']
    def cells(count, since, minutes, matched):
        return [count if count is not None else '—', since or '—',
                f'{minutes:,.0f}' if minutes else '—', matched if matched is not None else '—',
                f'{matched * 60 / minutes:.2f}' if minutes and matched is not None else '—']
    labels = ['Authored PRs merged all week', 'ActivityWatch sample starts',
              'Active Mac minutes', 'Merges during sample dates', 'Merges per active Mac hour']
    for label, a, b in zip(labels, *(cells(*r) for r in rows)):
        body.append(f'{label} | {a} | {b}')
    return body + ['', 'Proxy only. GitHub includes all authored merges, even unattended ones. '
                   'ActivityWatch counts recorded non-idle time across all apps on jake1. '
                   'Offline gaps can undercount time. The first partial installation day is excluded.', '']


def daily_activity(start, end):
    """Exclude the installation day. Include unattended merges in the same date range."""
    with urlopen(AFK, timeout=5) as response:
        created = parse_timestamp(json.load(response)['created']).astimezone(start.tzinfo)
    start = max(start, (created + timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0))
    params = urlencode(dict(start=utc(start-timedelta(days=1)), end=utc(end), limit=-1))
    with urlopen(AFK + '/events?' + params, timeout=15) as response:
        events = json.load(response)
    days = {}
    while start < end:
        following = start + timedelta(days=1)
        minutes = active_minutes(events, start, following)
        days[start.date().isoformat()] = minutes
        start = following
    return days

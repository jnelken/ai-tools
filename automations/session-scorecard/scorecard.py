"""Weekly session signals and independently audited outcomes. Never export transcript text."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/session-audit/scripts"))
import collect
sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery import delivery, table

ROOT = Path.home() / ".claude/automations/session-scorecard"
SIGNALS = ("Sessions", "Candidate turns", "Decision prompts followed by a reply",
           "Median minutes to next reply", "Standalone status checks", "Standalone link requests")
OUTCOMES = {
    "corrected": "Tasks requiring correction",
    "recurrence": "Deployed fixes with recurrence",
    "nudged": "Tasks needing a completion reminder",
    "jake_first": "Defects Jake found first",
    "verified_fix": "Shipped fixes with verified outcomes",
    "unassisted": "Verified completions without intervention",
}


def signals(turns):
    waits = [(t.timestamp - t.replied_at).total_seconds() for t in turns
             if "❖ Decisions" in t.preceding and t.replied_at and t.timestamp >= t.replied_at]
    def matches(pattern):
        return sum(bool(re.fullmatch(pattern, t.message.strip(), re.I)) for t in turns)
    return [len({t.session for t in turns}), len(turns), len(waits),
            round(statistics.median(waits) / 60, 1) if waits else None,
            matches(r"(done|status|merged|deployed|shipped)\?+"),
            matches(r"(link|url)s?\?*")]


def scan(end):
    start, split, until = collect.bounds(end)
    turns, counts = collect.collect(Path.home(), start, until)
    errors = sum(n for k, n in counts.items() if k.endswith('errors') or k == 'unreadable_records')
    return [end, errors, *[signals([t for t in turns if t.source == source and a <= t.timestamp < b])
                           for source in ('claude', 'codex')
                           for a, b in ((start, split), (split, until))]]


def remote(host, workspace, end):
    base = ['--host', host, '--workspace', workspace]
    def cli(action, *args):
        return subprocess.check_output([str(Path.home() / 'superset/bin/superset'), 'terminals',
                                        action, *base, *args, '--json'], text=True,
                                       timeout=20, stderr=subprocess.DEVNULL)
    command = ('python3 ~/.ai-tools/automations/session-scorecard/scorecard.py --export --until '
               + shlex.quote(end))
    tid = json.loads(cli('create', '--command', command))['terminalId']
    try:
        for _ in range(40):
            time.sleep(2)
            screen = json.loads(cli('read', '--terminal', tid))['text']
            match = re.search(r'SCORE1=(.*?)=END', screen, re.S)
            if match:
                data = json.loads(''.join(match[1].split()))
                if (isinstance(data, list) and len(data) == 6 and data[0] == end
                        and type(data[1]) is int and all(isinstance(row, list)
                        and len(row) == len(SIGNALS) and all(x is None or type(x) in (int, float)
                        for x in row) for row in data[2:])):
                    return data
                raise ValueError("unexpected aggregate format")
        raise TimeoutError()
    finally:
        cli('close', '--terminal', tid)


def outcomes(path):
    if not path.exists():
        return ['—'] * (len(OUTCOMES) + 1)
    records = json.loads(path.read_text())
    if not isinstance(records, dict):
        raise ValueError("Expected one entry per reviewed task, defect or fix")
    fields = set(OUTCOMES) | {'verified', 'minutes'}
    for row in records.values():
        if not isinstance(row, dict) or not row or row.keys() - fields:
            raise ValueError("Unknown review field")
        for key, value in row.items():
            if key == 'minutes':
                if type(value) not in (int, float) or not 0 < value < float('inf'):
                    raise ValueError("Expected positive measured minutes")
            elif type(value) is not bool:
                raise ValueError("Expected boolean")
        if ('minutes' in row and 'verified' not in row) or (row.get('unassisted') and
                (not row.get('verified') or row.get('corrected') or row.get('nudged'))):
            raise ValueError("Inconsistent reviewed task")
    result = []
    for key in OUTCOMES:
        values = [r[key] for r in records.values() if key in r]
        result.append(f"{sum(values)}/{len(values)} ({sum(values)/len(values):.0%})" if values else '—')
    tasks = [r for r in records.values() if 'verified' in r]
    minutes = sum(r.get('minutes', 0) for r in tasks)
    timed = sum('minutes' in r for r in tasks)
    rate = f"{sum(r['verified'] for r in tasks)/minutes:.3f}" if tasks and timed == len(tasks) else '—'
    return result + [f"{rate} ({timed}/{len(tasks)} timed)"]


def render(local, other, root, rows):
    start, split, until = collect.bounds(local[0])
    lines = ['# Weekly agent effectiveness', '',
             f'New York · {start:%F %R} → {split:%F %R} → {until:%F %R} · ends exclusive', '',
             *table(rows), '## Reviewed outcomes', '', 'Measure | Prior | Recent', '---|---:|---:']
    reviews = [outcomes(root / 'reviews' / (d.isoformat()[:10] + '.json')) for d in (split, until)]
    for label, a, b in zip([*OUTCOMES.values(), 'Verified tasks per active minute'], *reviews):
        lines.append(f'{label} | {a} | {b}')
    lines += ['', 'Each fraction uses only reviewed opportunities. — means insufficient evidence.',
              '', '## Transcript signals', '', 'Each cell shows prior → recent. Delegated prompts can count as turns.',
              'Reply delay includes idle time and excludes unanswered prompts. It measures no active minutes.', '']
    for host, data in [('jake1', local), ('jake2', other)]:
        lines += [f'### {host}', '']
        if data is None:
            lines += ['Unavailable. Coverage is partial.', '']
            continue
        if data[1]:
            lines += [f'Partial scan · {data[1]} read or parse errors across both weeks.', '']
        lines += ['Signal | Claude | Codex', '---|---:|---:']
        for label, *values in zip(SIGNALS, *data[2:]):
            a,b,c,d = ['—' if v is None else v for v in values]
            lines.append(f'{label} | {a} → {b} | {c} → {d}')
        lines += ['']
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--until', type=collect.datetime.fromisoformat)
    p.add_argument('--export', action='store_true')
    p.add_argument('--peer', nargs=2, metavar=('HOST', 'WORKSPACE'))
    p.add_argument('--refresh', action='store_true')
    args = p.parse_args()
    now = collect.datetime.now(collect.NY)
    end = (args.until or (now - collect.timedelta(days=now.weekday()))).date().isoformat()
    if args.export:
        print('SCORE1=' + json.dumps(scan(end), separators=(',', ':')) + '=END')
        return
    if os.uname().nodename.split('.')[0] != 'jake1':
        p.error('Run the weekly report on jake1')
    ROOT.mkdir(parents=True, exist_ok=True)
    target = ROOT / (end + '.md')
    snapshot = ROOT / (end + '.json')
    if snapshot.exists() and not args.refresh:
        local, other, rows = json.loads(snapshot.read_text())
    else:
        start, split, until = collect.bounds(end)
        local, other = scan(end), None
        rows = [delivery(start, split), delivery(split, until)]
    if other is None and args.peer:
        try:
            other = remote(*args.peer, end)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            print('jake2 unavailable', type(exc).__name__, flush=True)
    report = render(local, other, ROOT, rows)
    for path, body in [(snapshot, json.dumps([local, other, rows])), (target, report)]:
        tmp = path.with_suffix(path.suffix + f'.{os.getpid()}.tmp')
        tmp.write_text(body)
        tmp.replace(path)
    latest = ROOT / 'latest.md'
    if not args.until:
        tmp = ROOT / f'.latest-{os.getpid()}'
        tmp.symlink_to(target.name)
        tmp.replace(latest)
    print(target)
    if not args.until:
        from history import build
        if not build(now.replace(hour=0, minute=0, second=0, microsecond=0), args.peer):
            sys.exit(1)
    if other is None or local[1] or other[1] or None in rows[1]:
        sys.exit(1)


if __name__ == '__main__':
    main()

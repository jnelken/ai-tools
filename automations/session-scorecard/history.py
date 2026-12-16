"""Build bounded, aggregate-only board history. All dates are New York, end exclusive."""
import argparse
import base64
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import time
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'skills/session-audit/scripts'))
sys.path.insert(0, str(HERE))
import collect
import delivery

ROOT = Path.home() / '.claude/automations/session-scorecard'
DAY = timedelta(days=1)
QUERY = """query($q:String!, $after:String) {
 search(query:$q, type:ISSUE, first:100, after:$after) {
 issueCount pageInfo {hasNextPage endCursor}
 nodes {... on PullRequest {id createdAt mergedAt}}
 }}"""
STEER = re.compile(r"^(?:no[,.! ]|actually\b|instead\b|don['’]t\b|stop\b|wait\b|wrong\b|not that\b)", re.I)


def date(d):
    return d.date().isoformat()


def periods(end):
    monday = end - DAY * end.weekday()
    start = monday - DAY * 84
    result = []
    for kind in ('day', 'week', 'month'):
        left = start
        while left < end:
            if kind == 'month':
                right = (left.replace(day=1) + DAY * 32).replace(day=1)
            else:
                right = left + DAY * (7 if kind == 'week' else 1)
            result.append((kind, left, min(right, end), right > end or
                           (kind == 'month' and left.day != 1)))
            left = right
    return result


def github(start, end):
    query = f'is:pr author:@me merged:{delivery.utc(start)}..{delivery.utc(end-timedelta(seconds=1))}'
    args = ['/opt/homebrew/bin/gh', 'api', 'graphql', '-f', 'query='+QUERY, '-f', 'q='+query]
    seen = {}
    cursor = []
    while True:
        raw = subprocess.check_output(args + cursor, timeout=45, stderr=subprocess.DEVNULL)
        result = json.loads(raw)['data']['search']
        if result['issueCount'] > 1000:
            mid = start + DAY * ((end-start).days // 2)
            if mid == start:
                raise ValueError('GitHub query limit')
            return github(start, mid) + github(mid, end)
        for pr in result['nodes']:
            stamp = collect.parse_timestamp(pr['mergedAt'])
            seen[pr['id']] = (stamp.astimezone(collect.NY), (stamp-collect.parse_timestamp(pr['createdAt'])).total_seconds()/3600)
        if not result['pageInfo']['hasNextPage']:
            break
        cursor = ['-f', 'after='+result['pageInfo']['endCursor']]
    if len(seen) != result['issueCount']:
        raise ValueError('incomplete GitHub result')
    return list(seen.values())


def host_rows(end):
    windows = periods(end)
    turns, counts = collect.collect(Path.home(), windows[0][1]-28*DAY, end)
    errors = sum(n for k,n in counts.items() if k.endswith('errors') or k == 'unreadable_records')
    def group(a, b):
        selected = [t for t in turns if a <= t.timestamp < b]
        if not selected:
            return None
        waits = [(t.timestamp-t.replied_at).total_seconds()/60 for t in selected
                 if t.replied_at and t.timestamp >= t.replied_at and '❖ Decisions' in t.preceding]
        return [len(selected), len({(t.source,t.session) for t in selected}),
                sum(bool(t.preceding and STEER.match(t.message)) for t in selected),
                sum(bool(re.fullmatch(r'(done|status|merged|deployed|shipped)\?+', t.message, re.I))
                    for t in selected), round(median(waits), 1) if waits else None]
    return [date(end), errors, [[group(a,b), group(b-28*DAY,b)] for _,a,b,_ in windows]]


def peer_rows(peer, end):
    host, workspace = peer
    def cli(action, *args):
        return subprocess.check_output([str(Path.home()/'superset/bin/superset'), 'terminals', action,
            '--workspace', workspace, '--host', host, *args, '--json'], timeout=30, text=True,
            stderr=subprocess.DEVNULL)
    cmd = 'python3 ~/.ai-tools/automations/session-scorecard/history.py --export --until '+date(end)
    tid = json.loads(cli('create', '--command', cmd))['terminalId']
    try:
        for _ in range(60):
            time.sleep(3)
            screen = json.loads(cli('read','--terminal',tid,'--max-lines','500'))['text']
            match = re.search(r'TREND1:([A-Za-z0-9+/=\s]+):END',screen)
            if match:
                data = json.loads(zlib.decompress(base64.b64decode(match[1])))
                if (data[0] != date(end) or type(data[1]) != int or len(data[2]) != len(periods(end))
                    or any(len(pair)!=2 or any(row is not None and (len(row)!=5 or
                        any(v is not None and type(v) not in (int,float) for v in row))
                        for row in pair) for pair in data[2])):
                    raise ValueError('invalid peer response')
                return data
        raise TimeoutError('peer timeout')
    finally:
        cli('close','--terminal',tid)


def reviews(end):
    path = ROOT/'reviews'/(date(end)+'.json')
    if not path.exists():
        return {}
    records = json.loads(path.read_text()).values()
    return {key: [sum(values), len(values)] for key in ('corrected','unassisted','recurrence','nudged','jake_first','verified_fix')
            if (values := [r[key] for r in records if type(r.get(key)) == bool])}


def audit_counts(start, end):
    path = ROOT/'audits.json'
    if not path.exists():
        return {}
    return {day: [counts.get(k) if type(counts.get(k)) is int else None
                  for k in ('misread','post_pr','links')]
            for day,counts in json.loads(path.read_text()).items()
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) and date(start)<=day<=date(end)
            and isinstance(counts, dict)}


def build(end, peer):
    windows = periods(end)
    start = windows[0][1]-28*DAY
    ROOT.mkdir(parents=True, exist_ok=True)
    cache = ROOT/'merge-times.json'
    cached = json.loads(cache.read_text()) if cache.exists() else {}
    prs = []
    gaps = []
    left = start
    while left < end:
        right = min(left + DAY*7, end)
        key = date(left)+'/'+date(right)
        if key not in cached:
            try:
                cached[key] = [[date(t), round(hours,4)] for t,hours in github(left,right)]
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
                gaps.append((left,right))
        prs.extend(cached.get(key, []))
        left = right
    cache.write_text(json.dumps({k:v for k,v in cached.items() if k[:10]>=date(start)}))
    local = host_rows(end)
    other = None
    if peer:
        try:
            other = peer_rows(peer, end)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError, zlib.error) as exc:
            print('Peer history unavailable',type(exc).__name__,flush=True)
    try:
        days = delivery.daily_activity(start,end)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        days = {}
    def summary(a,b):
        valid = not any(lo < b and hi > a for lo,hi in gaps)
        times = [hours for d,hours in prs if date(a)<=d<date(b)] if valid else []
        sample = {k:v for k,v in days.items() if date(a)<=k<date(b)}
        hours = sum(sample.values())/60
        matched = sum(d in sample for d,_ in prs)
        return [len(times) if valid else None, round(median(times),2) if times else None,
                round(hours,2) if hours else None, round(matched/hours,2) if valid and hours else None,
                sum(v > 0 for v in sample.values())]
    rows = []
    for i,(kind,a,b,partial) in enumerate(windows):
        rows.append(dict(kind=kind,start=date(a),end=date(b),partial=partial,
            delivery=[summary(a,b),summary(b-28*DAY,b)],jake1=local[2][i],
            jake2=other[2][i] if other else [None,None],
            review=reviews(b) if kind=='week' and not partial else {}))
    result = dict(until=date(end),audits=audit_counts(windows[0][1],end),rows=rows,errors=[local[1],other[1] if other else None],
                  gaps=len(gaps),activity=bool(days))
    tmp = ROOT/'history.tmp'
    tmp.write_text(json.dumps(result,allow_nan=False))
    tmp.replace(ROOT/'history.json')
    print('History', date(end),len(prs),'merges including rolling baseline',result['errors'],len(gaps),'gaps')
    return not gaps and result['errors']==[0,0] and bool(days)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--until',type=datetime.fromisoformat)
    parser.add_argument('--export',action='store_true')
    parser.add_argument('--peer',nargs=2)
    args = parser.parse_args()
    end = (args.until or datetime.now(collect.NY)).replace(tzinfo=collect.NY,hour=0,minute=0,second=0,microsecond=0)
    if args.export:
        print('TREND1:'+base64.b64encode(zlib.compress(json.dumps(host_rows(end)).encode())).decode()+':END')
    else:
        sys.exit(0 if build(end,args.peer) else 1)

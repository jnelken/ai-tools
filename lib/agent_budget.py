"""Account-wide admission control. Stdlib only; importing never reads account state.

Reservations estimate percentage points independently for each quota window. They
are not hard provider limits: other machines and estimation error are visible only
in subsequent readings. All admissions are serialized under flock.
"""
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime
import fcntl
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

import claude_quota

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('agent_budget_usage', ROOT / 'automations/advance-roadmap/lib/usage.py')
usage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(usage)
PROVIDERS = ('claude', 'codex', 'cursor')
ROLES = ('planner', 'worker', 'reviewer', 'subagent', 'interactive')
SEED_TOKENS = {
    'claude': dict(zip(ROLES, (251000, 264000, 100000, 70000, 251000))),
    'codex': dict(zip(ROLES, (70000, 100000, 29000, 70000, 140000))),
    'cursor': dict(zip(ROLES, (70000, 59000, 59000, 59000, 118000))),
}
# F9: ~2 points/min for three sessions; reserve 15 minutes/session = 10 points.
# Cursor has no measured conversion yet: explicitly conservative provisional 5/job.
SEED_FACTORS = {'claude': 10 / 251000, 'codex': 3 / 70000, 'cursor': 5 / 59000}
# On 10-28, Codex rose about 72 points in five hours and 15 weekly (0.21);
# round its sparse-data ratio up to 0.25 to keep weekly reservations conservative.
# Claude remains at 0.1, above the nominal ~0.03 five-hour/7-day capacity ratio.
LONG_WINDOW_SEED_RATIOS = {'claude': .1, 'codex': .25}
PROVIDER_WINDOWS = {'claude': ('five_hour', 'seven_day'), 'codex': ('five_hour', 'weekly')}
MAX_AGE = 15 * 60
ESTIMATE_MAX_AGE = 10 * 60
ESTIMATE_VERSION = 8
HISTORY_VERSION = 7
ROLE_MIN_OBSERVATIONS = 5
USAGE_FIELDS = ('input', 'cache_write', 'cache_read', 'output')
OUTCOMES = ('ok', 'error', 'limit', 'timeout', 'cancelled')
LEDGER_MIN_ROWS = 5        # settled rows a (agent, role) or kind bucket needs before they influence its estimate
LEDGER_FULL_ROWS = 20      # from here the ledger alone sets it; in between it blends with the older sources
IDLE_HOLD_FRACTION = .1    # an idle job still holds this share of its initial reservation
SWEEP_GRACE = 3600         # a ttl-expired lease waits this long for its owner before being settled as a timeout
MAX_BYPASS = 3             # times smaller waiters may overtake a head that draining leases could admit
WATCH_FRACTION = .8        # extend a reservation once actual tokens pass this share of it
WATCH_INTERVAL = 60        # seconds between transcript polls (AGENT_BUDGET_WATCH_INTERVAL overrides)
REAPED_GRACE = 24 * 3600   # a reaped lease stays settle-able this long
EXIT_NO_HEADROOM, EXIT_WOULD_EXCEED, EXIT_NO_LEASE, EXIT_NOT_OWNER = 3, 4, 5, 6
WINDOWS = {'claude': ('five_hour', 'seven_day'), 'codex': ('five_hour', 'weekly'), 'cursor': ('auto', 'api')}


def claude_home():
    return Path(os.environ.get('AGENT_BUDGET_CLAUDE_HOME', Path.home() / '.claude'))


def budget_dir():
    return claude_home() / 'state/agent-budget'


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {} if default is None else default


def rows(path):
    try:
        with path.open(encoding='utf-8', errors='replace') as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
                except ValueError:
                    continue
    except OSError:
        return


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as handle:
        json.dump(value, handle)
    os.replace(tmp, path)


@contextmanager
def lock(name='leases'):
    path = budget_dir() / (name + '.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def epoch(value):
    if isinstance(value, (int, float)):
        return value
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return None


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def pctl(values, quantile=.8):
    values = sorted(v for v in values if number(v) and v > 0)
    return values[max(0, math.ceil(len(values) * quantile) - 1)] if values else None


def token_total(row):
    if number(row.get('total')):
        return max(0, row['total'])
    u = row.get('usage') or row.get('tokens') or row
    if number(u.get('total')):
        return max(0, u['total'])
    if any(number(u.get(k)) for k in ('input_tokens', 'output_tokens', 'cache_write_input_tokens')):
        return (max(0, (u.get('input_tokens', 0) or 0) - (u.get('cached_input_tokens', 0) or 0))
                + sum(u.get(k, 0) or 0 for k in ('cache_creation_input_tokens', 'cache_write_input_tokens', 'output_tokens')))
    if number(u.get('total_tokens')):
        return max(0, u['total_tokens'] - u.get('cached_input_tokens', 0))
    if any(k in u for k in ('input', 'cache_write', 'output')):
        return sum(u.get(k, 0) or 0 for k in ('input', 'cache_write', 'output'))
    return 0


def role_name(role):
    return {'orchestrator': 'planner', 'approver': 'reviewer', 'review': 'reviewer'}.get(role, role)


def transcript_usage(path, since=None, until=None):
    """Per-field token sums for one Claude transcript, plus message timestamps.

    Streaming rows can repeat a message id: count the maximum usage per field,
    once per API message, rather than summing successive output snapshots.
    """
    messages, stamps = {}, []
    for row in rows(path):
        stamp = epoch(row.get('timestamp'))
        if (since is not None or until is not None) and (stamp is None or
                (since is not None and stamp < since) or (until is not None and stamp > until)):
            continue
        message = row.get('message') or {}
        if row.get('type') != 'assistant' or not isinstance(message.get('usage'), dict):
            continue
        key = message.get('id') or row.get('uuid')
        if not key:
            continue
        old = messages.setdefault(key, {})
        for field in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens'):
            old[field] = max(old.get(field, 0), message['usage'].get(field, 0) or 0)
        if epoch(row.get('timestamp')):
            stamps.append(epoch(row['timestamp']))
    return messages, stamps


def transcript_record(path, role='subagent', since=None, until=None):
    messages, stamps = transcript_usage(path, since, until)
    return {'provider': 'claude', 'role': role, 'agent_type': read_json(path.with_suffix('.meta.json')).get('agentType'), 'total': sum(token_total(m) for m in messages.values()),
            'duration': max(stamps) - min(stamps) if len(stamps) > 1 else None}


def codex_observations(path):
    """Cumulative *new* tokens and account-wide, integer quota observations.

    Parallel rollouts can carry older quota readings. Keep the raw observation
    here; only the account merge below may take a percentage delta.
    """
    previous, result = 0, []
    for i, row in enumerate(rows(path)):
        payload = row.get('payload') or {}
        total = (payload.get('info') or {}).get('total_token_usage') or {}
        parsed = usage.parse_codex_rate_limits(payload.get('rate_limits')) or {}
        windows = {name: window for name in ('five_hour', 'weekly')
                   if isinstance((window := parsed.get(name)), dict)
                   and number(window.get('used_pct')) and window.get('reset_epoch')}
        if not total or not windows:
            continue
        tokens = token_total(total)
        result.append(dict(id=f'codex:{path}:{i}', at=epoch(row.get('timestamp')),
                           tokens=max(0, tokens - previous),
                           pcts={name: window['used_pct'] for name, window in windows.items()},
                           resets={name: window['reset_epoch'] for name, window in windows.items()}, sequence=i))
        previous = tokens
    return result


def codex_calibration(observations, window='five_hour'):
    """Pair one account delta with all local tokens in the same active interval.

    Do not drop flat quota intervals: a rounded point belongs to many turns.
    Do not count the same account increase once per concurrent rollout. Stale
    parallel readings may go backwards; take a high-water mark within a reset.
    A 15-minute gap ends an interval so idle/unobserved work is never charged to
    the next tiny turn. The first observation is a baseline, not fresh usage.
    """
    normalized = [dict(row,
                       pcts=row.get('pcts', {window: row['pct']} if number(row.get('pct')) else {}),
                       resets=row.get('resets', {window: row['reset']} if row.get('reset') else {}))
                  for row in observations]
    ordered = sorted(normalized, key=lambda r: (r['at'] or 0, r['id'].rsplit(':', 1)[0], r['sequence']))
    if window == 'weekly':
        return codex_long_calibration(ordered, window)

    result, first, last, tokens, high = [], None, None, 0, 0

    def finish():
        if first and tokens > 0 and high > first['pct']:
            result.append(dict(id=first['id'], provider='codex', tokens=tokens,
                               pct=high - first['pct'], window=window, source='rate_limits'))

    for current in ordered:
        if window not in current['pcts']:
            if last:
                finish()
                first = None
            last = current
            continue
        if last and (current['resets'].get(window) != last['resets'].get(window) or
                     (current['at'] is not None and last['at'] is not None and
                      current['at'] - last['at'] > MAX_AGE)):
            finish()
            first = None
        if first is None:
            first, tokens, high = dict(current, pct=current['pcts'][window]), 0, current['pcts'][window]
        else:
            tokens += current['tokens']
            high = max(high, current['pcts'][window])
        last = current
    finish()
    return result


def codex_long_calibration(observations, window):
    """Aggregate weekly rollout deltas until whole-point rounding reaches 2%."""
    result, first, reset, tokens, high = [], None, None, 0, 0

    def finish():
        if first and tokens > 0 and high - first['pct'] >= 2:
            result.append(dict(id=first['id'], provider='codex', tokens=tokens,
                               pct=high - first['pct'], window=window, source='rate_limits'))

    for current in observations:
        if window not in current['pcts']:
            continue
        current_reset = current['resets'].get(window)
        if first and current_reset != reset:
            finish()
            first, tokens, high = None, 0, 0
        if first is None:
            first, reset, tokens, high = dict(current, pct=current['pcts'][window]), current_reset, 0, current['pcts'][window]
            continue
        tokens += current['tokens']
        high = max(high, current['pcts'][window])
        if high - first['pct'] >= 2:
            finish()
            first, reset, tokens, high = dict(current, pct=high), current_reset, 0, high
    finish()
    return result


def codex_samples(path):
    return codex_calibrated_samples(codex_observations(path))


def codex_calibrated_samples(observations):
    merged = {}
    for window in ('five_hour', 'weekly'):
        for sample in codex_calibration(observations, window):
            # Pair deltas only when both windows cover the same token interval.
            key = (sample['id'], sample['tokens'])
            row = merged.setdefault(key, dict(id=sample['id'], provider='codex',
                                                tokens=sample['tokens'], pct=None,
                                                windows_pct={}, source='rate_limits'))
            row['windows_pct'][window] = sample['pct']
            if window == 'five_hour':
                row['pct'] = sample['pct']
    result = list(merged.values())
    ids = {}
    for row in result:
        ids.setdefault(row['id'], []).append(row)
    for original_id, rows_for_id in ids.items():
        if len(rows_for_id) > 1:
            for row in rows_for_id:
                window = next(iter(row['windows_pct']))
                row['id'] = f'{original_id}:{window}'
    return result


def history(persist=True):
    """Keep job-cost totals separate from interval/session calibration usage."""
    home = claude_home()
    records, calibration_records = [], []
    for row in rows(home / 'automations/advance-roadmap/runs.jsonl'):
        grouped = {}
        incremental = row.get('incremental') or {}
        admission = incremental.get('admission') or {}
        continuation = incremental.get('continuation') or {}
        for call in (row.get('tokens') or {}).get('calls') or []:
            # Preserve each round's session/token association for calibration.
            calibration_records.append(call)
            role = role_name(call.get('role'))
            # Each roadmap review round is one reviewer observation, matching the
            # reservation ledger's one-row-per-review granularity.
            key = (call.get('provider'), role, call.get('round') if role == 'reviewer' else None)
            record = grouped.setdefault(key, dict(provider=key[0], role=key[1], total=0,
                duration=row.get('duration_s'), round=key[2], model=call.get('model'),
                effort=admission.get('effort'), phase=incremental.get('phase'),
                continuation_mode=continuation.get('mode'), at=row.get('finished_at')))
            if record['model'] != call.get('model'):
                record['model'] = None  # a mixed-model total cannot identify one model's cost
            record['total'] += token_total(call)
        records.extend(grouped.values())
    for path in (home / 'state/agent-usage.jsonl', budget_dir() / 'completions.jsonl'):
        source = list(rows(path))
        records.extend(source)
        calibration_records.extend(source)
    # G1 reservation ledger: one source='ledger' set (supports actual{} and actual_total).
    ledger = list(rows(ledger_path()))
    records.extend(ledger_records(ledger))
    samples, codex_rows = [], []
    with lock('samples') if persist else nullcontext():
        cache = read_json(budget_dir() / 'history-cache.json')

        def cached_transcript(path, role, since=None, until=None):
            try:
                stat = path.stat()
            except FileNotFoundError:
                return None
            key = str(path) + (f':interval:{since}:{until}' if since is not None else '')
            stamp = [HISTORY_VERSION, stat.st_mtime_ns, stat.st_size]
            if cache.get(key, {}).get('stamp') != stamp:
                cache[key] = {'stamp': stamp, 'records': [transcript_record(path, role, since, until)]}
            return cache[key]['records'][0]

        for path in (home / 'projects').glob('*/**/subagents/agent-*.jsonl'):
            record = cached_transcript(path, 'subagent')
            if record:
                records.append(record)
        for path in Path(os.environ.get('ADVANCE_ROADMAP_CODEX_SESSIONS', Path.home() / '.codex/sessions')).glob('*/*/*/rollout-*.jsonl'):
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            stamp = [HISTORY_VERSION, stat.st_mtime_ns, stat.st_size]
            if cache.get(str(path), {}).get('stamp') != stamp:
                cache[str(path)] = {'stamp': stamp, 'observations': codex_observations(path)}
            codex_rows.extend(cache[str(path)]['observations'])
        samples.extend(codex_calibrated_samples(codex_rows))

        indexed = {}
        for record in calibration_records:
            sessions = set([record.get('session_id'), *(record.get('sessions') or [])]) - {None}
            # A summarized row with several sessions cannot supply individual
            # session usage. Prefer a bounded transcript; never guess a split.
            keys = sessions if len(sessions) == 1 else set()
            if record.get('launch_id'):
                keys = keys | {record['launch_id']}
            for key in keys:
                indexed.setdefault(key, []).append(record)
        starts, pairs, counts = {}, [], {}
        for row in rows(home / 'state/quota-snapshots.jsonl'):
            key = row.get('launch_id') or row.get('session_id')
            if not key:
                continue
            if row.get('event') == 'start':
                starts[key] = row
            elif row.get('event') == 'finish' and key in starts:
                pairs.append((key, starts.pop(key), row))
                counts[key] = counts.get(key, 0) + 1
        # Account-level deltas can include other sessions. This only detects
        # sessions observed by the snapshot collector, not work on other hosts.
        intervals = [(key, epoch(start.get('timestamp')), epoch(finish.get('timestamp')))
                     for key, start, finish in pairs]
        intervals += [(key, epoch(start.get('timestamp')), None) for key, start in starts.items()]
        long_intervals = []
        for key, start, finish in pairs:
            since, until = epoch(start.get('timestamp')), epoch(finish.get('timestamp'))
            bounded = since is not None and until is not None and since <= until
            overlap = bounded and any(other != key and other_start is not None and other_end is not None
                                      and other_start < until and other_end > since
                                      for other, other_start, other_end in intervals)
            open_overlap = bounded and any(other != key and other_start is not None
                                           and other_start < until and other_end is None
                                           for other, other_start, other_end in intervals)
            quality = ('concurrent_sessions' if overlap else 'possible_open_session' if open_overlap
                       else 'unverified_isolation' if bounded else 'unknown_interval')
            matched = [r for r in indexed.get(key, []) if r.get('provider') == 'claude']
            # Resumed sessions can have multiple snapshot intervals. Untimed
            # aggregate ledger totals cannot be reused for each interval.
            if counts[key] > 1:
                matched = [r for r in matched if bounded and since <= (epoch(r.get('at') or r.get('timestamp')) or -1) <= until]
            tokens = sum(token_total(r) for r in matched)
            path = finish.get('transcript_path') or start.get('transcript_path')
            if path and bounded:
                record = cached_transcript(Path(path), 'interactive', since, until)
                if record is not None:
                    tokens = record['total']
            fresh = all(number((r.get('quota') or {}).get('age_seconds')) and
                        r['quota']['age_seconds'] <= MAX_AGE for r in (start, finish))
            before5 = (start.get('quota') or {}).get('windows', {}).get('five_hour', {})
            after5 = (finish.get('quota') or {}).get('windows', {}).get('five_hour', {})
            a5, b5 = before5.get('used_percentage'), after5.get('used_percentage')
            reset5a, reset5b = epoch(before5.get('resets_at')), epoch(after5.get('resets_at'))
            if (tokens > 0 and fresh and number(a5) and number(b5) and b5 > a5
                    and reset5a and reset5b and abs(reset5a - reset5b) < 60):
                samples.append({'id': f'quota:{key}:{start.get("timestamp")}', 'provider': 'claude',
                                'tokens': tokens, 'pct': b5 - a5,
                                'windows_pct': {'five_hour': b5 - a5}, 'source': 'quota_snapshots',
                                'quality': quality})
            before7 = (start.get('quota') or {}).get('windows', {}).get('seven_day', {})
            after7 = (finish.get('quota') or {}).get('windows', {}).get('seven_day', {})
            a7, b7 = before7.get('used_percentage'), after7.get('used_percentage')
            reset7a, reset7b = epoch(before7.get('resets_at')), epoch(after7.get('resets_at'))
            if (tokens > 0 and fresh and number(a7) and number(b7) and b7 >= a7
                    and reset7a and reset7b and abs(reset7a - reset7b) < 60):
                long_intervals.append(dict(id=key, at=since, tokens=tokens, delta=b7 - a7, quality=quality,
                                           reset=reset7a,
                                           five_reset=(reset5a if reset5a and reset5b and abs(reset5a - reset5b) < 60 else None),
                                           five_delta=(b5 - a5 if number(a5) and number(b5) and b5 >= a5
                                                       and reset5a and reset5b and abs(reset5a - reset5b) < 60 else 0)))
        # The weekly gauge is rounded to whole points. Keep same-reset intervals
        # together until their accumulated increase is large enough to measure.
        accumulated, accumulated_tokens, accumulated_five = 0, 0, 0
        group_reset, group_id, group_five_reset, pairable_five, group_quality = None, None, None, True, set()
        for interval in sorted(long_intervals, key=lambda row: row['at'] or 0):
            if group_reset is not None and interval['reset'] != group_reset:
                accumulated, accumulated_tokens, accumulated_five = 0, 0, 0
                group_id, group_five_reset, pairable_five, group_quality = None, None, True, set()
            if group_reset != interval['reset']:
                group_reset = interval['reset']
            if group_id is None:
                group_id = interval['id']
                group_five_reset = interval['five_reset']
            elif interval['five_reset'] != group_five_reset:
                pairable_five = False
            accumulated += interval['delta']
            group_quality.add(interval['quality'])
            accumulated_tokens += interval['tokens']
            accumulated_five += interval['five_delta']
            if accumulated >= 2:
                samples.append({'id': f'quota:weekly:{group_id}:{interval["at"]}', 'provider': 'claude',
                                'tokens': accumulated_tokens, 'pct': None,
                                'windows_pct': {'seven_day': accumulated,
                                                **({'five_hour': accumulated_five}
                                                   if pairable_five and accumulated_five > 0 else {})},
                                'source': 'quota_snapshots',
                                'quality': ('concurrent_sessions' if 'concurrent_sessions' in group_quality
                                            else 'unknown_interval' if 'unknown_interval' in group_quality
                                            else 'possible_open_session' if 'possible_open_session' in group_quality
                                            else 'unverified_isolation')})
                accumulated, accumulated_tokens, accumulated_five = 0, 0, 0
                group_id, group_five_reset, pairable_five, group_quality = None, None, True, set()
        samples.extend(ledger_samples(ledger))
        # Rebuild generated samples so upgrades also repair previously persisted
        # bad denominators. Preserve manually supplied/provider-specific samples.
        existing = {r.get('id'): r for r in rows(budget_dir() / 'samples.jsonl')
                    if r.get('source') not in ('quota_snapshots', 'rate_limits', 'ledger')}
        existing.update({r['id']: r for r in samples})
        combined = list(existing.values())
        if persist:
            path = budget_dir() / 'samples.jsonl'
            temporary = path.with_suffix('.tmp')
            fd = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as handle:
                for sample in combined:
                    handle.write(json.dumps(sample) + '\n')
            os.replace(temporary, path)
            write_json(budget_dir() / 'history-cache.json', cache)
    return records, combined


def ledger_path():
    return budget_dir() / 'ledger.jsonl'


def actual_total(actual):
    """New tokens: what the model processed, with cache reads tracked apart."""
    return sum(max(0, (actual or {}).get(k, 0) or 0) for k in ('input', 'cache_write', 'output'))


def ledger_records(ledger):
    """Completed, measured rows as cost records. Failed or cut-short runs say nothing about a full job."""
    result = []
    for row in ledger:
        provider = row.get('agent') or row.get('provider')
        total = actual_total(row.get('actual')) if isinstance(row.get('actual'), dict) else 0
        if not total and number(row.get('actual_total')):
            total = row['actual_total']
        if row.get('outcome') == 'ok' and total > 0 and provider in PROVIDERS:
            result.append(dict(provider=provider, role=role_name(row.get('role')),
                               kind=row.get('kind') or row.get('role'),
                               total=total, duration=row.get('duration_s'), source='ledger',
                               session_id=row.get('session_id'),
                               sessions=row.get('session_ids') or []))
    return result


def ledger_samples(ledger):
    """Pair a settled row's tokens with the window % before and after, when both are fresh readings.

    Emit a sample when any window rose (same rise rule quota_snapshots uses for calibration).
    pct is the five_hour/auto delta when that short window rose; otherwise None so a weekly-
    or api-only rise still calibrates its long window.
    """
    result = []
    for row in ledger:
        provider = row.get('agent') or row.get('provider')
        before, after = row.get('window_before') or {}, row.get('window_after') or {}
        # A reset drops a reading, so a strict rise is the ledger's same-reset proxy.
        windows_pct = {w: after[w] - before[w]
                       for w in set(before) | set(after)
                       if number(before.get(w)) and number(after.get(w)) and after[w] > before[w]}
        total = actual_total(row.get('actual')) if isinstance(row.get('actual'), dict) else 0
        if not total and number(row.get('actual_total')):
            total = row['actual_total']
        fresh = all(number(row.get(seen)) and number(row.get(edge)) and abs(row[seen] - row[edge]) <= MAX_AGE
                    for seen, edge in (('observed_before', 'started_at'), ('observed_after', 'at')))
        if (windows_pct and fresh and total > 0 and provider in PROVIDERS and row.get('lease_id')):
            short = next((w for w in ('five_hour', 'auto') if w in windows_pct), None)
            result.append(dict(id='ledger:' + row['lease_id'], provider=provider, tokens=total,
                               pct=windows_pct[short] if short else None,
                               windows_pct=windows_pct, source='ledger'))
    return result


def estimates(records, samples):
    result = {}
    for provider in PROVIDERS:
        windows = PROVIDER_WINDOWS.get(provider, ('auto', 'api'))
        window_factors, window_sources, window_counts = {}, {}, {}
        provider_samples = [s for s in samples if s.get('provider') == provider]
        for window in windows:
            ratios = [pct / s['tokens'] for s in provider_samples
                      if (pct := sample_pct(s, window)) is not None and pct > 0
                      and number(s.get('tokens')) and s['tokens'] > 0]
            window_counts[window] = len(ratios)
            calibrated = len(ratios) >= 5
            factor = pctl(ratios) if calibrated else None
            if calibrated and provider == 'codex' and window in ('five_hour', 'weekly'):
                # Weight account intervals by exposure, not tiny rounded intervals.
                weighted = sorted((sample_pct(s, window) / s['tokens'], s['tokens'])
                                  for s in provider_samples if number(s.get('tokens'))
                                  and s['tokens'] > 0 and number(sample_pct(s, window))
                                  and sample_pct(s, window) > 0)
                threshold, cumulative = .8 * sum(t for _, t in weighted), 0
                for ratio, tokens in weighted:
                    cumulative += tokens
                    if cumulative >= threshold:
                        factor = ratio
                        break
            if factor is None:
                if window == 'five_hour' or provider == 'cursor':
                    factor = SEED_FACTORS[provider]
                else:
                    paired = [(sample_pct(s, window) / sample_pct(s, 'five_hour'))
                              for s in provider_samples
                              if number(sample_pct(s, window)) and sample_pct(s, window) > 0
                              and number(sample_pct(s, 'five_hour')) and sample_pct(s, 'five_hour') > 0]
                    ratio = pctl(paired) if len(paired) >= 5 else LONG_WINDOW_SEED_RATIOS[provider]
                    factor = window_factors.get('five_hour', SEED_FACTORS[provider]) * ratio
            window_factors[window] = factor
            window_sources[window] = 'calibrated' if window_counts[window] >= 5 else 'seed'
        role_records = {p: {r: [row for row in records
                                if row.get('provider') == p and role_name(row.get('role')) == r]
                             for r in ROLES} for p in PROVIDERS}
        roles = {}
        comparable = {'reviewer': 'subagent', 'planner': 'subagent'}
        for role in ROLES:
            mine = role_records[provider][role]
            settled = [r for r in mine if r.get('source') == 'ledger']
            others = [r for r in mine if r.get('source') != 'ledger']
            # #19 thin-sample blend from non-ledger records first.
            matched = others
            observed = pctl([token_total(r) for r in matched])
            source = 'observed'
            tokens = observed
            if len(matched) < ROLE_MIN_OBSERVATIONS:
                other_provider_rows = [row for other in PROVIDERS if other != provider
                                       for row in role_records[other][role]
                                       if row.get('source') != 'ledger']
                proxy = pctl([token_total(r) for r in other_provider_rows])
                if proxy is None and role in comparable:
                    proxy_rows = [row for row in role_records[provider][comparable[role]]
                                  if row.get('source') != 'ledger']
                    proxy = pctl([token_total(r) for r in proxy_rows])
                if proxy is None:
                    proxy = SEED_TOKENS[provider][role]
                if observed is None:
                    tokens, source = proxy, 'proxy'
                else:
                    weight = len(matched) / ROLE_MIN_OBSERVATIONS
                    tokens = observed * weight + proxy * (1 - weight)
                    source = 'blended'
            # Then apply the reservation-ledger blend on top.
            seed = SEED_TOKENS[provider][role]
            other_p80 = tokens
            ledger_p80 = pctl([token_total(r) for r in settled])
            if len(settled) >= LEDGER_FULL_ROWS or (settled and not others):
                matched, source, tokens = settled, 'ledger', ledger_p80
            elif len(settled) >= LEDGER_MIN_ROWS and other_p80:
                weight = len(settled) / LEDGER_FULL_ROWS
                matched, source, tokens = settled + others, 'blend', weight * ledger_p80 + (1 - weight) * other_p80
            tokens = tokens or seed
            sizes = [token_total(r) for r in matched]
            duration = pctl([r.get('duration', (r.get('duration_ms') or 0) / 1000) for r in matched], .9)
            kinds = {}
            for kind in {r.get('kind') for r in settled} - {None}:
                of_kind = [r for r in settled if r.get('kind') == kind]
                if len(of_kind) >= LEDGER_MIN_ROWS:
                    kinds[kind] = {'tokens_p80': pctl([token_total(r) for r in of_kind]), 'observations': len(of_kind)}
            roles[role] = {'tokens_p80': tokens,
                           'pct': {window: max(.1, tokens * factor) for window, factor in window_factors.items()},
                           'tokens_p95': max(tokens, pctl(sizes, .95) or 0, seed),
                           # Three heartbeats must fit inside a ttl or a running job's lease can lapse.
                           'ttl': max(3 * WATCH_INTERVAL, duration * 1.5) if duration else 1800,
                           'observations': len(matched), 'sample_count': len(matched),
                           'source': source, 'kinds': kinds}
        quality_counts = {}
        for sample in provider_samples:
            quality = sample.get('quality', 'unclassified')
            quality_counts[quality] = quality_counts.get(quality, 0) + 1
        cohort_rows = {}
        for row in role_records[provider]['worker']:
            key = tuple(row.get(k) for k in ('model', 'effort', 'phase', 'continuation_mode'))
            if not all(key):
                continue
            cohort_rows.setdefault(key, []).append(row)
        cohorts = []
        for key, matched in cohort_rows.items():
            timestamps = [epoch(row.get('at')) for row in matched]
            timestamps = [value for value in timestamps if value is not None]
            cohorts.append(dict(zip(('model', 'effort', 'phase', 'continuation_mode'), key),
                sample_count=len(matched), tokens_p80=pctl([token_total(row) for row in matched]),
                newest_at=max(timestamps) if timestamps else None,
                quality='sparse' if len(matched) < ROLE_MIN_OBSERVATIONS else 'observed'))
        result[provider] = {'factor': window_factors, 'factor_source': window_sources,
                            'factor_samples': window_counts, 'sample_quality': quality_counts,
                            'worker_cohorts': cohorts, 'roles': roles}
    return result


def sample_pct(sample, window):
    values = sample.get('windows_pct')
    if isinstance(values, dict) and number(values.get(window)):
        return values[window]
    # Pre-F11 samples and manually added scalar samples mean five-hour only.
    return sample.get('pct') if window == 'five_hour' and number(sample.get('pct')) else None


def cached_estimates(read_only=False):
    """Share models across short-lived hooks; scan history at most every 10m."""
    with lock('estimates') if not read_only else nullcontext():
        path = budget_dir() / 'estimates.json'
        cached = read_json(path)
        if (isinstance(cached, dict) and cached.get('version') == ESTIMATE_VERSION
                and number(cached.get('generated_at'))
                and 0 <= time.time() - cached['generated_at'] < ESTIMATE_MAX_AGE
                and isinstance(cached.get('models'), dict)):
            return cached['models']
        models = estimates(*history(persist=not read_only))
        if not read_only:
            write_json(path, dict(version=ESTIMATE_VERSION, generated_at=time.time(), models=models))
        return models


def window_live(window, fresh, now):
    if not fresh or not number(window.get('used_pct')):
        return None
    normalized = dict(window, reset_epoch=epoch(window.get('reset_epoch')))
    return usage._zero_if_reset(normalized, now)['used_pct']


def readings(provider, root=None, probe=True):
    now = time.time()
    if provider == 'claude':
        if probe:
            q = claude_quota.quota()
        else:
            q = read_json(Path.home() / '.claude/state/quota-snapshot-cache.json')
            q['age_seconds'] = now - q.get('observed_at', 0)
            if q.get('source') != 'oauth_usage':
                q['windows'] = {}
        fresh = number(q.get('age_seconds')) and q['age_seconds'] <= MAX_AGE
        windows = {
            name: {'live': value.get('used_percentage') if fresh else None, 'cap': cap}
            for name, cap in [('five_hour', usage.MAX_FIVE_HOUR_PCT), ('seven_day', usage.MAX_SEVEN_DAY_PCT)]
            for value in [q.get('windows', {}).get(name, {})]
        }
        guard = claude_quota.weekly_guard()
        if guard['state'] == 'over':
            windows['seven_day'] = {'live': guard['used_percentage'],
                                    'cap': min(claude_quota.WEEKLY_GUARD_PCT, usage.MAX_SEVEN_DAY_PCT)}
        return {'source': q.get('source'), 'observed_at': q.get('observed_at'),
                'error': q.get('error'), 'windows': windows}
    state = usage.load(Path(root) if root else claude_home() / 'automations/advance-roadmap')
    prov = state['providers'][provider]
    observed = (prov.get('observed_epoch') or epoch(prov.get('observed_at'))) if provider == 'codex' else epoch(prov.get('included', {}).get('observed_at'))
    if probe and (not observed or now - observed > MAX_AGE):
        if provider == 'codex':
            usage.probe_codex(state)
        else:
            usage.probe_cursor_into(state)
        prov = state['providers'][provider]
        observed = (prov.get('observed_epoch') or epoch(prov.get('observed_at'))) if provider == 'codex' else epoch(prov.get('included', {}).get('observed_at'))
    fresh = observed is not None and now - observed <= MAX_AGE
    if provider == 'cursor':
        inc = prov.get('included') or {}
        windows = {pool: {'live': window_live({'used_pct': inc.get(pool + '_pct'), 'reset_epoch': inc.get('reset_epoch')}, fresh, now), 'cap': usage.MAX_CURSOR_PCT}
                   for pool in ('auto', 'api')}
    else:
        windows = {key: {'live': window_live(prov.get(key) or {}, fresh, now), 'cap': cap}
                   for key, cap in [('five_hour', usage.MAX_FIVE_HOUR_PCT), ('weekly', usage.MAX_SEVEN_DAY_PCT)]}
    return {'source': prov.get('source'), 'observed_at': observed, 'windows': windows}


def alive(pid):
    try:
        if int(pid) <= 0:
            return False
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, ValueError, TypeError):
        return False


def process_start(pid):
    """Identify this process incarnation, without a psutil dependency."""
    if sys.platform.startswith('linux'):
        try:
            # comm can contain spaces/parentheses; field 22 is starttime ticks.
            fields = Path(f'/proc/{int(pid)}/stat').read_text().rsplit(')', 1)[1].split()
            return 'linux:' + fields[19]
        except FileNotFoundError:
            return None
    result = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)],
                            capture_output=True, text=True, timeout=1)
    value = result.stdout.strip()
    return 'ps:' + value if result.returncode == 0 and value else None


def owner_running(lease, identities):
    """The wrapper or, for a `run` lease, its child is still the process that was recorded."""
    for pid_key, start_key in (('pid', 'pid_started_at'), ('child_pid', 'child_started_at')):
        pid = lease.get(pid_key)
        if pid and lease.get(start_key) and alive(pid):
            if pid not in identities:
                identities[pid] = process_start(pid)
            if identities[pid] == lease[start_key]:
                return True
    return False


def reap(persist=True):
    """Caller holds leases.lock, including reads (which persist the reaping).

    A lease lives while its owner OR, for `run`, the child it started is alive: a wrapper
    that dies must not release the reservation of a child that keeps spending. A reaped
    reservation that carries ledger metadata is archived for REAPED_GRACE, so a late
    `settle` (or `sweep`) still writes its one row instead of losing it.
    """
    leases = read_json(budget_dir() / 'leases.json', [])
    now = time.time()
    identities = {}
    active, dropped = [], []
    for lease in leases:
        if lease.get('label') == 'session' or not lease.get('pid_started_at'):
            continue
        if not owner_running(lease, identities):
            dropped.append((lease, 'owner pid reused' if alive(lease.get('pid')) else 'owner exited'))
        elif max(lease.get('created', 0), lease.get('updated', 0)) + lease.get('ttl', 0) <= now:
            dropped.append((lease, 'ttl expired'))
        else:
            active.append(lease)
    leases = active
    if persist:
        write_json(budget_dir() / 'leases.json', leases)
        saved = read_json(budget_dir() / 'reaped.json', [])
        archive = [e for e in saved if e.get('reaped_at', 0) + REAPED_GRACE > now]
        archive += [dict(lease=l, reaped_at=now, reason=why) for l, why in dropped if 'reserved_tokens' in l]
        if archive != saved:
            write_json(budget_dir() / 'reaped.json', archive)
    return leases


def lease_pct(lease, window, model=None):
    factors = (model or {}).get('factor', {})
    # Capacity holds remaining need (`held_tokens`); `reserved_tokens` is the whole-job
    # estimate used at settle. Prefer the hold, then the reservation, then stored pct.
    # Match tokens_to_pct's 0.1-point floor so admission and accounting agree on tiny jobs.
    tokens = lease.get('held_tokens') if number(lease.get('held_tokens')) else lease.get('reserved_tokens')
    if number(tokens):
        if isinstance(factors, dict) and number(factors.get(window)):
            return max(.1, tokens * factors[window])
        # Fall through to stored pct when the model has no factor for this window.
    pct = lease.get('pct', 0)
    if isinstance(pct, dict):
        return pct.get(window, 0) if number(pct.get(window)) else 0
    if not number(pct):
        return 0
    if window in ('five_hour', 'auto', 'api'):
        return pct
    five = factors.get('five_hour') if isinstance(factors, dict) else None
    long = factors.get(window) if isinstance(factors, dict) else None
    # Old scalar leases were five-hour costs; scale them by the current model's
    # window ratio so an old process cannot reserve a full five-hour charge weekly.
    provider = lease.get('agent') or lease.get('provider')
    fallback = LONG_WINDOW_SEED_RATIOS.get(provider, .1)
    return pct * (long / five) if number(five) and number(long) and five > 0 else pct * fallback


def cost_pct(cost, window, model=None):
    if isinstance(cost, dict):
        return cost.get(window, 0) if number(cost.get(window)) else 0
    if not number(cost):
        return 0
    if window == 'five_hour' or window in ('auto', 'api'):
        return cost
    factors = (model or {}).get('factor', {})
    five = factors.get('five_hour') if isinstance(factors, dict) else None
    long = factors.get(window) if isinstance(factors, dict) else None
    # Main used an undefined LONG_WINDOW_SEED_RATIO here; fall back to Claude's seed ratio.
    return cost * (long / five) if number(five) and number(long) and five > 0 else cost * .1


def capacity(reading, leases, provider, role, cost, want, unknown_limit=True, model=None):
    active = [l for l in leases if l['provider'] == provider]
    windows = reading['windows']
    if provider == 'cursor':
        cursor_model = os.environ.get(usage.CURSOR_MODEL_ENV.get(role, usage.CURSOR_MODEL_ENV['worker']), 'auto')
        windows = {k: v for k, v in windows.items() if k == ('auto' if cursor_model == 'auto' else 'api')}
    known = [(name, w['cap'] - w['live'] - sum(lease_pct(lease, name, model) for lease in active))
             for name, w in windows.items() if number(w.get('live'))]
    unknown = not windows or any(not number(w.get('live')) for w in windows.values())
    fit_by_window = [math.floor((headroom + 1e-9) / window_cost)
                     for name, headroom in known
                     if (window_cost := cost_pct(cost, name, model)) > 0]
    fit = min(want, max(0, min(fit_by_window))) if fit_by_window else want
    if unknown and unknown_limit:
        # An open interactive session must not block every headless job for its whole life.
        fit = min(fit, 0 if [l for l in active if not l.get('interactive')] else 1)
    return max(0, fit)


def allow(provider, role, want=1):
    model = cached_estimates()[provider]
    reading = readings(provider)
    with lock():
        leases = reap()
        count = capacity(reading, leases, provider, role, model['roles'][role]['pct'], want, model=model)
    return count


def resolve_cost(provider, role, tokens=None, kind=None, models=None):
    """(reserved new tokens, derived % per window, ttl) for one reservation."""
    models = cached_estimates() if models is None else models
    cost = models[provider]['roles'][role]
    if tokens is None:
        tokens = (cost.get('kinds', {}).get(kind) or {}).get('tokens_p80') or cost['tokens_p80']
    return tokens, tokens_to_pct(provider, tokens, models), cost['ttl']


def tokens_to_pct(provider, tokens, models=None):
    """Map tokens to a per-window pct dict using that provider's window factors."""
    models = cached_estimates() if models is None else models
    factors = models[provider]['factor']
    if isinstance(factors, dict):
        return {window: max(.1, tokens * factor) for window, factor in factors.items()}
    return max(.1, tokens * factors)


def primary_window(provider, factors=None):
    windows = WINDOWS.get(provider) or PROVIDER_WINDOWS.get(provider) or ('five_hour',)
    if isinstance(factors, dict):
        for window in windows:
            if window in factors:
                return window
        return next(iter(factors), windows[0])
    return 'five_hour' if 'five_hour' in windows else windows[0]


def primary_pct(pct, provider='claude', factors=None):
    if isinstance(pct, dict):
        window = primary_window(provider, factors if factors is not None else pct)
        value = pct.get(window)
        return value if number(value) else next((v for v in pct.values() if number(v)), 0)
    return pct if number(pct) else 0


def pct_rises(new_pct, old_pct, provider='claude'):
    """True when new_pct is higher than old_pct on any comparable window."""
    if isinstance(new_pct, dict):
        if isinstance(old_pct, dict):
            return any(number(v) and v > (old_pct.get(k) or 0) + 1e-9 for k, v in new_pct.items())
        old = old_pct if number(old_pct) else 0
        return primary_pct(new_pct, provider) > old + 1e-9
    old = primary_pct(old_pct, provider) if isinstance(old_pct, dict) else (old_pct if number(old_pct) else 0)
    return number(new_pct) and new_pct > old + 1e-9


def lease_tokens(lease, models=None):
    """Reserved tokens; a pct-only lease from before the ledger converts at the provider's primary factor."""
    if number(lease.get('reserved_tokens')):
        return lease['reserved_tokens']
    provider = lease.get('agent') or lease['provider']
    models = cached_estimates() if models is None else models
    factors = models[provider]['factor']
    window = primary_window(provider, factors if isinstance(factors, dict) else None)
    pct = lease.get('pct', 0)
    if isinstance(pct, dict):
        pct = pct.get(window, 0)
    factor = factors[window] if isinstance(factors, dict) else factors
    return (pct / factor) if number(pct) and number(factor) and factor else 0


def window_snapshot(reading):
    windows = {k: v.get('live') for k, v in (reading or {}).get('windows', {}).items()}
    return windows, (reading or {}).get('observed_at')


def waiters_path():
    return budget_dir() / 'waiters.json'


def reap_waiters():
    """Waiting entries whose process is still the one that queued. Caller holds leases.lock."""
    kept = []
    for waiter in read_json(waiters_path(), []):
        # Liveness alone decides: a job may legitimately wait days for a window to reset.
        if alive(waiter.get('pid')) and process_start(waiter['pid']) == waiter.get('pid_started_at'):
            kept.append(waiter)
    return kept


def new_waiter(provider, role, tokens, pct, task=None, request_tokens=None, kind=None):
    pid = os.getpid()
    return dict(id=uuid.uuid4().hex, provider=provider, role=role, tokens=tokens, pct=pct, task=task,
                request_tokens=request_tokens, kind=kind,
                pid=pid, pid_started_at=process_start(pid), arrived=time.time(), bypassed=0)


def dequeue(waiter_id):
    with lock():
        queue = reap_waiters()
        write_json(waiters_path(), [w for w in queue if w['id'] != waiter_id])


def queue_may_admit(queue, me, leases, reading, provider, model=None):
    """FIFO with bounded bypass. Caller holds leases.lock and checks its own fit afterwards.

    An earlier waiter that fits goes first. A later one may overtake a head that does
    not fit, up to MAX_BYPASS times; after that the head is protected, but only while
    releases could actually admit it. A head blocked by live usage, not by other
    reservations, protects nothing, so it never starves jobs that fit around it.
    """
    mine = [w for w in queue if w['provider'] == provider]
    ahead = mine[:[w['id'] for w in mine].index(me['id'])]
    for w in ahead:
        if capacity(reading, leases, provider, w['role'], w['pct'], 1, model=model):
            return False
    if ahead:
        head = ahead[0]
        if (head.get('bypassed', 0) >= MAX_BYPASS
                and capacity(reading, [], provider, head['role'], head['pct'], 1, model=model)):
            return False
    return True


def acquire(provider, role, pid=None, ttl=None, label=None, reading=None, unknown_limit=True,
            tokens=None, kind=None, waiter=None, force=False, models=None, **extra):
    """Reserve `tokens` (default: the role's p80) or return None when they do not fit.

    `waiter` makes admission queue-aware (FIFO, bounded bypass). Without it the call
    ignores the queue: batch bundles and the subagent hook do, until G2 routes them.
    `force` records the reservation even when short (interactive sessions never block)
    and marks it `over_capacity`.
    """
    models = cached_estimates() if models is None else models
    provider_model = models[provider]
    tokens, pct, default_ttl = resolve_cost(provider, role, tokens, kind, models)
    reading = readings(provider) if reading is None else reading
    with lock():
        leases = reap()
        fits = capacity(reading, leases, provider, role, pct, 1,
                        unknown_limit=unknown_limit, model=provider_model)
        if waiter:
            queue = reap_waiters()
            if waiter['id'] not in [w['id'] for w in queue]:
                queue.append(waiter)
            for queued in queue:    # estimates move while jobs wait; never judge a waiter by a stale cost
                queued['tokens'], queued['pct'], _ = resolve_cost(queued['provider'], queued['role'],
                                                                  queued.get('request_tokens'), queued.get('kind'), models)
            fits = fits and queue_may_admit(queue, waiter, leases, reading, provider, model=provider_model)
        if not fits and not force:
            if waiter:
                write_json(waiters_path(), queue)
            return None
        owner = pid or os.getpid()
        started = process_start(owner)
        if started is None:
            raise ProcessLookupError('lease owner exited')
        before, observed = window_snapshot(reading)
        now = time.time()
        lease = dict(id=uuid.uuid4().hex, provider=provider, agent=provider, role=role, kind=kind or role,
                     pct=pct, reserved_tokens=tokens, held_tokens=tokens, initial_tokens=tokens,
                     window_pct=dict(pct) if isinstance(pct, dict) else {w: pct for w in WINDOWS[provider]},
                     pid=owner, pid_started_at=started, created=now, updated=now, ttl=ttl or default_ttl,
                     label=label, session_ids=[], window_before=before, observed_before=observed,
                     over_capacity=not fits)
        lease.update(extra)
        lease.setdefault('interactive', False)
        leases.append(lease)
        write_json(budget_dir() / 'leases.json', leases)
        if waiter:
            head = next((w for w in queue if w['provider'] == provider), None)
            if head and head['id'] != waiter['id']:
                head['bypassed'] = head.get('bypassed', 0) + 1
            write_json(waiters_path(), [w for w in queue if w['id'] != waiter['id']])
        return lease


def find_lease(leases, lease_id):
    return next((l for l in leases if l['id'] == lease_id), None)


def get_lease(lease_id):
    with lock():
        return find_lease(reap(), lease_id)


def lease_held(lease, models=None):
    """Tokens still held against capacity. Equals the reservation until the watch lowers it."""
    return lease['held_tokens'] if number(lease.get('held_tokens')) else lease_tokens(lease, models)


def update_lease(lease_id, tokens=None, add_tokens=None, session_ids=(), force=False, models=None, meta=None,
                 hold=None, fields=None, watch=None, reading=None):
    """Revise a reservation. Returns (status, lease): ok | would_exceed | over_run | missing.

    `tokens`/`add_tokens` change the estimate for the whole job (and, unless `hold` says
    otherwise, what is held against capacity). `hold` sets only the held part: the watch
    holds the REMAINING expected need, since what a job has already spent shows in the live
    reading. A rise in the held part that does not fit is refused unless `force`, which applies
    it anyway and marks `over_run`: the tokens are being spent regardless, and other admitters
    must see them. Nothing here ever signals the job. Session ids, metadata, `fields` and the
    heartbeat that keeps the lease from expiring are applied either way.
    """
    peek = get_lease(lease_id)
    if not peek:
        return 'missing', None
    provider = peek.get('agent') or peek['provider']
    wants_tokens = tokens is not None or add_tokens is not None or hold is not None
    if wants_tokens and models is None:
        models = cached_estimates()
    if wants_tokens and reading is None:
        reading = readings(provider)
    with lock():
        leases = reap()
        lease = find_lease(leases, lease_id)
        if not lease:
            return 'missing', None
        status = 'ok'
        if wants_tokens:
            current = lease_tokens(lease, models)
            new = tokens if tokens is not None else current + (add_tokens or 0)
            if new < 0 or (hold is not None and hold < 0):
                raise ValueError('reservation cannot be negative')
            new_hold = hold if hold is not None else lease_held(lease, models) + (new - current)
            pct = tokens_to_pct(provider, max(new_hold, 0), models)
            if pct_rises(pct, lease.get('pct', 0), provider):
                others = [l for l in leases if l['id'] != lease_id]
                if not capacity(reading, others, provider, lease['role'], pct, 1,
                                unknown_limit=False, model=models[provider]):
                    status = 'over_run' if force else 'would_exceed'
            if status != 'would_exceed':
                lease.update(reserved_tokens=new, held_tokens=max(new_hold, 0), pct=pct,
                             window_pct=dict(pct) if isinstance(pct, dict) else {w: pct for w in WINDOWS[provider]})
                if status == 'over_run':
                    lease['over_run'] = True
        for sid in session_ids:
            if sid and sid not in lease.setdefault('session_ids', []):
                lease['session_ids'].append(sid)
        for key, value in (meta or {}).items():
            if value is not None and not lease.get(key):
                lease[key] = value
        lease.update(fields or {})
        if watch:
            lease['watch'] = dict(lease.get('watch') or {}, **watch)
        lease['updated'] = time.time()
        write_json(budget_dir() / 'leases.json', leases)
        return status, dict(lease)


def parent_lease(agent, environ=None):
    """The live lease a nested run is under, or None. Only a lease for the same agent counts:
    a Cursor job's Codex review spends Codex's windows, so it is no child of it."""
    ids = inherited_ids(environ)
    with lock():
        leases = reap()
    return next((l for i in ids for l in [find_lease(leases, i)] if l and (l.get('agent') or l['provider']) == agent), None)


def inherited_ids(environ=None):
    environ = os.environ if environ is None else environ
    ids = [pair.partition('=')[2] or pair for pair in environ.get('AGENT_BUDGET_LEASES', '').split(',') if pair]
    return ([environ['AGENT_BUDGET_LEASE_ID']] if environ.get('AGENT_BUDGET_LEASE_ID') else []) + ids


def adopt(parent, tokens=None, session_ids=(), meta=None, wait=False, received=None, models=None):
    """Attach to the parent lease itself (an explicit `--adopt`): raise its estimate to
    `tokens` if larger, through capacity (waiting if asked), add session ids, and fill
    metadata the parent left empty. Returns the parent lease, or None when the raise does
    not fit and the caller is not waiting. The owner alone settles it."""
    received = [] if received is None else received
    while not received:
        grow = tokens is not None and tokens > lease_tokens(parent, models)
        status, lease = update_lease(parent['id'], tokens=tokens if grow else None, session_ids=session_ids,
                                     meta=meta, models=models)
        if status == 'missing':
            return None
        if status != 'would_exceed':
            return lease
        if not wait:
            return None
        print(f'agent-budget: raising {parent["id"][:8]} to {tokens} tokens does not fit; waiting', file=sys.stderr)
        pause(5, received)
    return None


def child_lease_env(lease, environ=None):
    environ = os.environ if environ is None else environ
    pairs = [p for p in environ.get('AGENT_BUDGET_LEASES', '').split(',') if p]
    agent = lease.get('agent') or lease['provider']
    pairs = [p for p in pairs if not p.startswith(agent + '=')] + [f'{agent}={lease["id"]}']
    return {'AGENT_BUDGET_LEASE_ID': lease['id'], 'AGENT_BUDGET_LEASES': ','.join(pairs),
            'AGENT_BUDGET_SESSION_FILE': str(session_file(lease['id']))}


def session_file(lease_id):
    return budget_dir() / 'sessions' / lease_id


def read_session_file(path):
    try:
        return [l.strip() for l in Path(path).read_text().split() if l.strip()]
    except OSError:
        return []


def reserve_bundle(requests, *, replace_ids=(), reading_by_provider=None, models=None,
                   label=None, pid=None, ttl=None, commit=True, extra_leases=(), reduce_only=False,
                   diagnostics=None):
    """Atomically admit/replace a whole job, or leave its existing leases intact.

    One lease per provider includes all roles of this job. Unknown quota still
    allows only one job/provider, including a job with worker+review on Cursor.
    `commit=False` is a read-only forecast; callers may include previous forecast
    leases to simulate a wave. It never creates budget files or takes a lock.
    """
    models = cached_estimates(read_only=not commit) if models is None else models
    providers = {r['provider'] for r in requests}
    reading_by_provider = ({p: readings(p) for p in providers}
                           if reading_by_provider is None else reading_by_provider)
    grouped = {}
    for request in requests:
        provider, role = request['provider'], request['role']
        scale = request.get('scale', 1)
        if not number(scale) or scale < 0:
            raise ValueError('reservation scale must be nonnegative')
        if not scale:
            continue
        cost = models[provider]['roles'][role]
        group = grouped.setdefault(provider, dict(pct={}, ttl=0, roles=[]))
        for window, value in cost['pct'].items():
            group['pct'][window] = group['pct'].get(window, 0) + value * scale
        group['ttl'] += cost['ttl']
        group['roles'].append(role)
    with lock() if commit else nullcontext():
        existing = reap(persist=commit) + list(extra_leases)
        remaining = [l for l in existing if l['id'] not in replace_ids]
        for provider, group in grouped.items():
            prior = {window: sum(lease_pct(l, window, models[provider]) for l in existing
                                 if l['id'] in replace_ids and l['provider'] == provider)
                     for window in reading_by_provider[provider]['windows']}
            if reduce_only:
                if any(group['pct'].get(window, 0) > value + 1e-9 for window, value in prior.items()):
                    raise ValueError('a reduction cannot add reserved cost')
                continue
            fits = all(capacity(reading_by_provider[provider], remaining, provider,
                                role, group['pct'], 1, model=models[provider]) for role in group['roles'])
            if diagnostics is not None:
                reading = reading_by_provider[provider]
                active = [lease for lease in remaining if lease['provider'] == provider]
                diagnostics.append({'provider': provider, 'roles': group['roles'],
                    'observed_at': reading.get('observed_at'), 'source': reading.get('source'),
                    'windows': {name: {'live': window.get('live'), 'cap': window.get('cap'),
                        'reserved': sum(lease_pct(lease, name, models[provider]) for lease in active),
                        'proposed': group['pct'].get(name, 0)}
                        for name, window in reading['windows'].items()},
                    'decision': 'fits' if fits else 'insufficient or unknown shared headroom'})
            if not fits:
                return None
        owner = pid or os.getpid()
        started = process_start(owner)
        if started is None:
            raise ProcessLookupError('lease owner exited')
        admitted = [dict(id=uuid.uuid4().hex, provider=p, role=g['roles'][0],
                         roles=g['roles'], pct=g['pct'], pid=owner, pid_started_at=started,
                         created=time.time(), ttl=ttl or g['ttl'], label=label)
                    for p, g in grouped.items()]
        if commit:
            write_json(budget_dir() / 'leases.json', remaining + admitted)
        return admitted


def transfer(lease_ids, pid):
    started = process_start(pid)
    if started is None:
        raise ProcessLookupError('lease owner exited')
    with lock():
        leases = reap()
        for lease in leases:
            if lease['id'] in lease_ids:
                lease.update(pid=pid, pid_started_at=started)
        write_json(budget_dir() / 'leases.json', leases)


def release_many(lease_ids):
    with lock():
        leases = reap()
        write_json(budget_dir() / 'leases.json', [l for l in leases if l['id'] not in lease_ids])


def release(lease_id):
    with lock():
        leases = reap()
        write_json(budget_dir() / 'leases.json', [l for l in leases if l['id'] != lease_id])


_tokens_module = None
_usage_memo = {}
SHELLS = ('sh', 'bash', 'zsh', 'dash')


def tokens_lib():
    """automations/advance-roadmap/lib/tokens.py: the roadmap's result-JSON and Codex rollout parsers."""
    global _tokens_module
    if _tokens_module is None:
        spec = importlib.util.spec_from_file_location('agent_budget_tokens', ROOT / 'automations/advance-roadmap/lib/tokens.py')
        _tokens_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_tokens_module)
    # tokens.py reads this once at import; callers (and tests) set the env later.
    _tokens_module.CODEX_SESSIONS = codex_sessions_dir()
    return _tokens_module


def codex_sessions_dir():
    return os.environ.get('ADVANCE_ROADMAP_CODEX_SESSIONS', str(Path.home() / '.codex/sessions'))


def blank_usage():
    return dict.fromkeys(USAGE_FIELDS, 0)


def whole(value):
    return int(value) if number(value) and value > 0 else 0


def usage_from_obj(obj):
    """{input, cache_write, cache_read, output} from a tokens.py record, a Claude/Cursor result
    JSON, a Codex usage event, or an explicit actual; None when it holds no usage."""
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get('actual'), dict):
        obj = obj['actual']
    if any(k in obj for k in USAGE_FIELDS):
        return {k: whole(obj.get(k)) for k in USAGE_FIELDS}
    if isinstance(obj.get('modelUsage'), dict) and obj['modelUsage']:
        total = blank_usage()
        for entry in obj['modelUsage'].values():
            for field, key in zip(USAGE_FIELDS, ('inputTokens', 'cacheCreationInputTokens', 'cacheReadInputTokens', 'outputTokens')):
                total[field] += whole((entry or {}).get(key))
        return total
    u = obj.get('usage') if isinstance(obj.get('usage'), dict) else obj
    pick = lambda *names: next((whole(u[n]) for n in names if n in u), 0)
    cached = pick('cached_input_tokens')
    found = {'input': max(0, pick('input_tokens', 'inputTokens') - cached),
             'cache_write': pick('cache_creation_input_tokens', 'cache_write_input_tokens', 'cacheWriteTokens'),
             'cache_read': pick('cache_read_input_tokens', 'cached_input_tokens', 'cacheReadTokens'),
             'output': pick('output_tokens', 'outputTokens')}
    return found if any(found.values()) else None


def add_usage(total, part):
    for field in USAGE_FIELDS:
        total[field] += part.get(field, 0)


def claude_session_usage(session_id, since=None):
    """New + cache usage of a session's transcript and its subagents' since `since` (a resumed
    session's earlier history is not this lease's work)."""
    projects = claude_home() / 'projects'
    files = list(projects.glob(f'*/{session_id}.jsonl')) + list(projects.glob(f'*/{session_id}/subagents/agent-*.jsonl'))
    if not files:
        return None
    total = blank_usage()
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        stamp = (stat.st_mtime_ns, stat.st_size)
        if _usage_memo.get((path, since), (None,))[0] != stamp:
            messages, _ = transcript_usage(path, since=since)
            part = blank_usage()
            for m in messages.values():
                part['input'] += m.get('input_tokens', 0)
                part['cache_write'] += m.get('cache_creation_input_tokens', 0)
                part['cache_read'] += m.get('cache_read_input_tokens', 0)
                part['output'] += m.get('output_tokens', 0)
            _usage_memo[(path, since)] = (stamp, part)
        add_usage(total, _usage_memo[(path, since)][1])
    return total


def codex_session_usage(session_id, since=None):
    """A rollout's final cumulative usage, less the cumulative total when the lease started."""
    def convert(total):
        cached = whole(total.get('cached_input_tokens'))
        return {'input': max(0, whole(total.get('input_tokens')) - cached), 'cache_write': whole(total.get('cache_write_input_tokens')),
                'cache_read': cached, 'output': whole(total.get('output_tokens'))}

    for path in Path(codex_sessions_dir()).glob(f'*/*/*/rollout-*{session_id}.jsonl'):
        final = baseline = None
        for row in rows(path):
            total = ((row.get('payload') or {}).get('info') or {}).get('total_token_usage')
            if not isinstance(total, dict):
                continue
            final = total
            at = epoch(row.get('timestamp'))
            if since is not None and at is not None and at < since:
                baseline = total
        if final:
            usage, base = convert(final), convert(baseline) if baseline else blank_usage()
            return {k: max(0, usage[k] - base[k]) for k in USAGE_FIELDS}
    return None


def result_usage(agent, path):
    """(usage, session id) from a file holding the child's stdout: Claude/Cursor result JSON,
    Codex --json events, or Codex's plain header and closing total."""
    import re
    if agent in ('claude', 'cursor'):
        data, _ = tokens_lib().load_result(str(path))
        return (usage_from_obj(data), data.get('session_id')) if data else (None, None)
    try:
        text = Path(path).read_text(errors='replace')
    except OSError:
        return None, None
    header = re.search(r'^session id: ([0-9a-f-]{36})\s*$', text, re.M)
    session_id = header.group(1) if header else None
    total, seen = blank_usage(), False
    for row in rows(Path(path)):
        session_id = session_id or row.get('thread_id')
        if row.get('type') == 'turn.completed' and usage_from_obj(row.get('usage')):
            add_usage(total, usage_from_obj(row['usage']))
            seen = True
    if not seen:
        closing = re.findall(r'^tokens used\s*\n\s*([\d,]+)\s*$', text, re.M)
        if closing:
            total['output'], seen = int(closing[-1].replace(',', '')), True
    return (total if seen else None), session_id


def usage_for_sessions(agent, session_ids, result_file=None, since=None):
    """(usage, source, extra session ids). Transcripts and rollouts are the truth; a result
    file counts only when it names a session they did not already cover.

    For Claude the result JSON's modelUsage also counts advisor and other server-tool models,
    which never reach the transcript (saved planner runs show input 214,797 vs 60), so where both
    cover one session the larger figure per field wins. Mid-run only the transcript exists.
    """
    part, result_sid = result_usage(agent, result_file) if result_file else (None, None)
    by_session = {'claude': claude_session_usage, 'codex': codex_session_usage}.get(agent, lambda _sid, _since: None)
    found = {}
    for sid in dict.fromkeys([*session_ids, *([result_sid] if result_sid else [])]):
        usage = by_session(sid, since)
        if usage:
            found[sid] = usage
    sources = ['sessions'] if found else []
    if part and result_sid in found and agent == 'claude':
        found[result_sid] = {k: max(found[result_sid][k], part[k]) for k in USAGE_FIELDS}
    total = blank_usage()
    for usage in found.values():
        add_usage(total, usage)
    if part and result_sid not in found:
        add_usage(total, part)
        sources.append('result')
    return total, '+'.join(sources) or 'none', [result_sid] if result_sid else []


def discover_sessions(agent, cwd, since, exclude=()):
    """Last resort: the one transcript or rollout the child started in its cwd. Ambiguity yields nothing."""
    import re
    found = []
    if agent == 'claude':
        for path in (claude_home() / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', cwd)).glob('*.jsonl'):
            try:
                if path.stat().st_mtime < since - 1:
                    continue  # untouched since before the lease: not worth opening
            except OSError:
                continue
            first = next((epoch(r.get('timestamp')) for r in rows(path) if r.get('timestamp')), None)
            if first is not None and first >= since - 1 and path.stem not in exclude:
                found.append(path.stem)
    elif agent == 'codex':
        for path in Path(codex_sessions_dir()).glob('*/*/*/rollout-*.jsonl'):
            try:
                if path.stat().st_mtime < since - 1:
                    continue
            except OSError:
                continue
            meta = next(rows(path), {}).get('payload') or {}
            if meta.get('cwd') == cwd and (epoch(meta.get('timestamp')) or 0) >= since - 1 and meta.get('id') not in exclude:
                found.append(meta['id'])
    return found if len(found) == 1 else []


def owner_pid():
    """The long-lived process a CLI-made reservation belongs to: the caller, past transient shells."""
    pid = os.getppid()
    for _ in range(8):
        result = subprocess.run(['ps', '-o', 'ppid=,comm=', '-p', str(pid)], capture_output=True, text=True, timeout=2)
        parts = result.stdout.strip().split(None, 1)
        # Stop at the last shell below launchd/init: pid 1 is always alive, so a lease
        # bound to it would only ever expire by ttl.
        if len(parts) != 2 or Path(parts[1]).name not in SHELLS or int(parts[0]) <= 1:
            break
        pid = int(parts[0])
    return pid


def ledger_row(lease_id):
    """The row that settled this lease, including a row that rolled it up as a child."""
    return next((r for r in rows(ledger_path()) if r.get('lease_id') == lease_id
                 or any(c.get('lease_id') == lease_id for c in r.get('children') or [])), None)


def drop_lease(lease_id):
    """Caller holds leases.lock."""
    write_json(budget_dir() / 'leases.json', [l for l in read_json(budget_dir() / 'leases.json', []) if l['id'] != lease_id])
    archive = read_json(budget_dir() / 'reaped.json', [])
    if any(e['lease'].get('id') == lease_id for e in archive):
        write_json(budget_dir() / 'reaped.json', [e for e in archive if e['lease'].get('id') != lease_id])


def settle(lease_id, actual=None, session_ids=(), outcome='ok', result_file=None, lease_hint=None,
           discover_in=None, models=None, ended_at=None, settled_by=None):
    """Release a reservation and append its ONE completed row to ledger.jsonl.

    Returns (status, row): settled | rolled | already_settled | missing. Idempotent on the
    ledger, not on the lease, so a lease reaped meanwhile (archived) or lost still yields
    exactly one row. The row append precedes the lease removal under one flock; a crash between
    them leaves a lease that the next settle removes without a second row. Actual tokens come
    from `actual`, else from every session id on the lease (transcripts and rollouts, counted
    from the lease's start), else from `result_file`.

    A child lease (`child_of`) whose parent is still live writes no row of its own: its actual
    tokens roll up into the parent's row, which lists it under `children`. An orphaned child
    (parent already settled or gone) writes its own row.
    """
    if outcome not in OUTCOMES:
        raise ValueError('outcome must be one of ' + ', '.join(OUTCOMES))
    with lock():
        leases = reap()
        row = ledger_row(lease_id)
        rolled = next((c for l in leases for c in l.get('children', []) if c.get('lease_id') == lease_id), None)
        if row or rolled:
            drop_lease(lease_id)
            return 'already_settled', row or rolled
        archived = next((e['lease'] for e in read_json(budget_dir() / 'reaped.json', []) if e['lease'].get('id') == lease_id), None)
        lease = find_lease(leases, lease_id) or archived or lease_hint
        if not lease:
            return 'missing', None
        lease = dict(lease)
    agent = lease.get('agent') or lease['provider']
    since = lease.get('created', 0) - 2
    # A session a child already rolled up is the child's: counting it here too would double it.
    rolled = set(lease.get('rolled_sessions', []))
    sids = [x for x in dict.fromkeys([*lease.get('session_ids', []), *session_ids, *read_session_file(session_file(lease_id))]) if x not in rolled]
    source = 'explicit'
    if actual is None:
        actual, source, found = usage_for_sessions(agent, sids, result_file, since)
        sids = [x for x in dict.fromkeys(sids + found) if x not in rolled]
        if source == 'none' and discover_in and not has_children(lease_id, lease):
            guess = discover_sessions(agent, discover_in, lease.get('created', time.time()), exclude=other_session_ids(lease_id))
            actual, source, _ = usage_for_sessions(agent, guess, None, since)
            sids = list(dict.fromkeys(sids + guess))
            source = 'discovered' if source != 'none' else 'none'
    else:
        actual = {k: whole(actual.get(k)) for k in USAGE_FIELDS}
    try:
        after, observed_after = window_snapshot(readings(agent) if agent == 'claude' else readings(agent, probe=False))
    except Exception:
        after, observed_after = None, None
    if 'reserved_tokens' not in lease and models is None:
        models = cached_estimates()
    with lock():
        leases = reap()
        row = ledger_row(lease_id)
        if row:
            drop_lease(lease_id)
            return 'already_settled', row
        lease = find_lease(leases, lease_id) or lease
        overlap = set(lease.get('rolled_sessions', [])) & set(sids)
        if overlap and source != 'explicit':  # a child rolled one of our sessions up between the two locks
            sids = [x for x in sids if x not in overlap]
            actual, source, _ = usage_for_sessions(agent, sids, result_file, since)
        now = ended_at or time.time()
        own = dict(actual)
        children = lease.get('children') or []
        if source != 'explicit' and lease.get('rolled_actual'):
            add_usage(actual, lease['rolled_actual'])
            source += '+children'
        total, reserved = actual_total(actual), round(lease_tokens(lease, models))
        row = dict(lease_id=lease_id, at=now, started_at=lease.get('created'), agent=agent, model=lease.get('model'),
                   role=lease.get('role'), kind=lease.get('kind'), task=lease.get('task') or lease.get('label'),
                   linear_id=lease.get('linear_id'), repo=lease.get('repo'),
                   session_ids=list(dict.fromkeys(sids + lease.get('session_ids', []) + lease.get('rolled_sessions', []))),
                   parent_lease_id=lease.get('parent_lease_id'), interactive=bool(lease.get('interactive')),
                   reserved_tokens=reserved, initial_tokens=round(lease.get('initial_tokens', reserved)),
                   actual=actual, actual_total=total, actual_source=source,
                   window_before=lease.get('window_before'), window_after=after,
                   observed_before=lease.get('observed_before'), observed_after=observed_after,
                   duration_s=round(now - lease.get('created', now), 1), outcome=outcome,
                   over_run=actual_total(own) > reserved or bool(lease.get('over_run')))
        if children:
            row['children'] = children
        if settled_by:
            row['settled_by'] = settled_by
        parent = find_lease(leases, lease.get('child_of')) if lease.get('child_of') else None
        if parent:
            parent.setdefault('children', []).append({k: row[k] for k in (
                'lease_id', 'task', 'linear_id', 'outcome', 'actual', 'actual_total', 'session_ids', 'over_run')})
            roll = parent.setdefault('rolled_actual', blank_usage())
            add_usage(roll, actual)
            parent['rolled_sessions'] = list(dict.fromkeys(parent.get('rolled_sessions', []) + row['session_ids']))
            parent['updated'] = time.time()
            write_json(budget_dir() / 'leases.json', leases)
            drop_lease(lease_id)
            return 'rolled', row
        fd = os.open(ledger_path(), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'a') as handle:
            handle.write(json.dumps(row) + '\n')
        drop_lease(lease_id)
        return 'settled', row


def sweep_reaped(now=None):
    """Settle leases whose owner (and child) died without settling, best effort and outside the
    flock. A dead owner is an `error`; a ttl-expired lease gets SWEEP_GRACE for its owner first,
    then is a `timeout`. Leases without a task (the subagent hook's) were never ledger work."""
    now = time.time() if now is None else now
    settled = 0
    for entry in read_json(budget_dir() / 'reaped.json', []):
        lease, why = entry['lease'], entry.get('reason')
        if not lease.get('task'):
            continue
        outcome = 'error' if why != 'ttl expired' else 'timeout' if now - entry['reaped_at'] > SWEEP_GRACE else None
        if outcome:
            try:
                settled += settle(lease['id'], outcome=outcome, ended_at=entry['reaped_at'], settled_by='sweep')[0] in ('settled', 'rolled')
            except Exception:
                pass
    return settled


def descendants(leases, lease_id):
    """Ids of every live lease whose `child_of` chain leads to lease_id."""
    found, frontier = set(), {lease_id}
    while frontier:
        frontier = {l['id'] for l in leases if l.get('child_of') in frontier and l['id'] not in found}
        found |= frontier
    return found


def other_session_ids(lease_id):
    """Sessions that belong to other work, so cwd discovery never claims them for this lease."""
    with lock():
        leases = reap()
        mine = find_lease(leases, lease_id) or {}
        claimed = {s for l in leases if l['id'] != lease_id for s in [*l.get('session_ids', []), *l.get('rolled_sessions', [])]}
        return claimed | set(mine.get('rolled_sessions', []))


def has_children(lease_id, lease=None):
    """A lease with live or rolled-up children is a supervisor: the work (and its sessions) is theirs."""
    with lock():
        leases = reap()
        return bool((lease or find_lease(leases, lease_id) or {}).get('children')) or bool(descendants(leases, lease_id))


def child_env():
    # Keep workspace/account attribution for leaderboard binding, but remove the
    # parent agent identity and all hook endpoints. Never print environment values.
    return {k: v for k, v in os.environ.items() if not (
        k.startswith(('SUPERSET_AGENT_', 'SUPERSET_HOOK_', 'SUPERSET_HOST_AGENT_')) or k in (
        'SUPERSET_TERMINAL_ID', 'SUPERSET_TAB_ID', 'SUPERSET_PANE_ID', 'SUPERSET_PORT', 'SUPERSET_DEBUG_HOOKS',
        'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID'))}


def pause(seconds, received):
    # Short sleeps make cancellation prompt even during long backoffs.
    until = time.monotonic() + seconds
    while not received and time.monotonic() < until:
        time.sleep(min(.2, max(0, until - time.monotonic())))


def admit(provider, role, wait=False, interactive=False, received=None, **kw):
    """The lease, or None (no headroom without --wait, or cancelled while waiting).

    Interactive reservations record and return at once, never queueing. Waiters queue in
    arrival order and re-poll with backoff up to 30s, using no model while they wait.
    """
    received = [] if received is None else received
    sweep_reaped()
    if interactive:
        return acquire(provider, role, force=True, interactive=True, **kw)
    waiter = None
    if wait:
        tokens, pct, _ = resolve_cost(provider, role, kw.get('tokens'), kw.get('kind'))
        waiter = new_waiter(provider, role, tokens, pct, kw.get('task'), kw.get('tokens'), kw.get('kind'))
    try:
        backoff = 1
        while not received:
            lease = acquire(provider, role, waiter=waiter, **kw)
            if lease or not wait:
                return lease
            print(f'agent-budget: {provider}/{role} queued; waiting {backoff}s', file=sys.stderr)
            pause(backoff, received)
            backoff = min(30, backoff * 2)
        return None
    finally:
        if waiter:
            dequeue(waiter['id'])


def plan_hold(watch, consumed, initial, cap, live, reserved):
    """(held tokens, new watch state, new reservation) for one tick. Pure, so it can be tested.

    What a job has already spent shows in the live reading, so the lease holds only the REMAINING
    expected need of the current window period: the period's estimate less what the job spent
    in it. The estimate grows by half when 80% is used; the hold never exceeds `cap` (the role's
    p95), an idle job drops to a quarter of what it held, and a window reset (the live reading
    falling) starts a fresh period at the initial estimate. The whole-job `reserved` estimate that
    the ledger row compares against grows on its own so over-runs stay visible.
    """
    # Only the five-hour window (or Cursor's pool) can mark a period: the weekly window and
    # rolling ones fall for other reasons. Reset ids from per-window readings (OG3) will replace this.
    live = {k: v for k, v in live.items() if k in ('five_hour', 'auto')}
    seen = watch.get('window_seen') or {}
    reset = any(number(v) and number(seen.get(k)) and v < seen[k] - 1 for k, v in live.items())
    base = consumed if reset else watch.get('base', 0)
    expected = initial if reset or not watch.get('period_expected') else watch['period_expected']
    spent = max(0, consumed - base)
    if spent > WATCH_FRACTION * expected:
        expected = max(math.ceil(expected * 1.5), math.ceil(spent * 1.25))
    idle = watch.get('idle_ticks', 0) + 1 if consumed == watch.get('last_consumed') else 0
    floor = max(1, round(IDLE_HOLD_FRACTION * initial))
    hold = min(cap, max(floor, expected - spent))
    if idle >= 2:
        hold = max(floor, hold // 4)
    if consumed > WATCH_FRACTION * reserved:
        reserved = max(math.ceil(reserved * 1.5), math.ceil(consumed * 1.25))
    return hold, dict(window_seen=live, base=base, period_expected=expected, last_consumed=consumed, idle_ticks=idle), reserved


def watch_tick(lease_id, session_out=None, result_file=None):
    """Re-read the job's usage and re-plan what it holds. Never touches the child.

    Session ids come from the lease, the session file, `session_out`, and, when none is known,
    the single transcript or rollout the job started in its cwd (the same discovery settle uses).
    A rise in the hold that does not fit is applied anyway and flagged over-run: the tokens are
    being spent, and other admitters must stop counting headroom that is gone.
    """
    lease = get_lease(lease_id)
    if not lease:
        return
    agent = lease.get('agent') or lease['provider']
    known = [*lease.get('session_ids', []), *read_session_file(session_file(lease_id)), *read_session_file(session_out or '')]
    if not known and lease.get('cwd') and not has_children(lease_id, lease):
        known = discover_sessions(agent, lease['cwd'], lease.get('created', 0), exclude=other_session_ids(lease_id))
    usage, _, found = usage_for_sessions(agent, known, result_file, lease.get('created', 0) - 2)
    sessions = [sid for sid in dict.fromkeys(known + found) if sid not in lease.get('session_ids', [])]
    try:
        reading = readings(agent) if agent == 'claude' else readings(agent, probe=False)
    except Exception:
        reading = None
    live = {k: v.get('live') for k, v in (reading or {}).get('windows', {}).items()}
    models = cached_estimates()
    initial = lease.get('initial_tokens') or lease_tokens(lease, models)
    cap = max(models[agent]['roles'][lease['role']]['tokens_p95'], initial)
    consumed = actual_total(usage)
    hold, watch, reserved = plan_hold(lease.get('watch') or {}, consumed, initial, cap, live, lease_tokens(lease, models))
    args = dict(tokens=math.ceil(reserved), hold=hold, session_ids=sessions, watch=watch, models=models, reading=reading)
    status, _ = update_lease(lease_id, **args)
    if status == 'would_exceed':
        update_lease(lease_id, force=True, **args)
        print(f'agent-budget: {agent} job needs {hold} more tokens held and they do not fit; recorded as an '
              f'over-run, job left running', file=sys.stderr)


def run(provider, role, command, wait=False, label=None, *, tokens=None, model=None, task=None, ticket=None,
        repo=None, kind=None, interactive=False, session_out=None, result_file=None, adopt_parent=False, ttl=None):
    """reserve -> exec -> watch -> settle.

    Under a live lease of the same agent (AGENT_BUDGET_LEASE_ID) the run takes a CHILD lease of its
    own, through capacity (waiting if asked); at settle its tokens roll up into the parent's row.
    Only `adopt_parent` attaches to the parent lease itself, which the owner alone settles. The
    command's stdout and stdin are untouched: session ids come from --session-out,
    AGENT_BUDGET_SESSION_FILE, --result-file or the cwd's new transcript, never a pipe.
    """
    child, lease, adopted, spawned, unreserved = None, None, False, False, False
    received, previous = [], {}
    started = time.time()
    meta = dict(model=model, task=task or label or Path(command[0]).name, linear_id=ticket, repo=repo)
    interval = float(os.environ.get('AGENT_BUDGET_WATCH_INTERVAL', WATCH_INTERVAL))

    def forward(signum, _frame):
        if interactive and signum == signal.SIGINT:
            return  # Ctrl-C reaches the child through the terminal; it is not a cancellation
        received.append(signum)
        if child:
            try:
                # An interactive child shares our process group and terminal, so signal only it.
                child.send_signal(signum) if interactive else os.killpg(child.pid, signum)
            except ProcessLookupError:
                pass

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        previous[sig] = signal.signal(sig, forward)
    try:
        try:
            parent = parent_lease(provider)
            if parent and adopt_parent:
                lease, adopted = adopt(parent, tokens, meta=meta, wait=wait, received=received), True
            else:
                other = os.environ.get('AGENT_BUDGET_LEASE_ID')
                lineage = dict(child_of=parent['id'], parent_lease_id=parent['id']) if parent else dict(parent_lease_id=other)
                lease = admit(provider, role, wait=wait, interactive=interactive, received=received, label=label,
                              tokens=tokens, kind=kind, ttl=ttl, cwd=os.getcwd(), **lineage, **meta)
        except Exception as error:
            if not interactive:
                raise
            # A broken ledger must never lock Jake out of his own tools.
            print(f'agent-budget: reservation skipped ({type(error).__name__}); session continues unreserved', file=sys.stderr)
            lease, unreserved = None, True
        if received:
            return 128 + received[-1]
        if not lease and not unreserved:
            print('agent-budget: no headroom; use bin/fanout to queue a terminal', file=sys.stderr)
            return 3
        if lease and interactive and lease.get('over_capacity'):
            print(f'agent-budget: {provider} headroom is short for this session; reserved anyway', file=sys.stderr)
        env = dict(child_env(), **child_lease_env(lease)) if lease else child_env()
        if lease:
            session_file(lease['id']).parent.mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen(command, env=env, start_new_session=not interactive)
        spawned = True
        if lease and not adopted:
            try:  # the reservation must outlive this wrapper for as long as the child it started does
                update_lease(lease['id'], fields=dict(child_pid=child.pid, child_started_at=process_start(child.pid)))
            except Exception:
                pass
        if received:
            forward(received[-1], None)
        # Heartbeat at most ttl/3 apart, independent of the (heavier) watch, so a lease never lapses mid-run.
        beat = min(interval, lease['ttl'] / 3) if lease else interval
        next_beat, next_watch = time.monotonic() + beat, time.monotonic() + interval
        while True:
            try:
                code = child.wait(timeout=min(.2, beat))
                break
            except subprocess.TimeoutExpired:
                if lease and time.monotonic() >= next_beat:
                    next_beat = time.monotonic() + beat
                    try:
                        update_lease(lease['id'])
                    except Exception as error:
                        print(f'agent-budget: heartbeat skipped ({type(error).__name__})', file=sys.stderr)
                if lease and not adopted and time.monotonic() >= next_watch:
                    next_watch = time.monotonic() + interval
                    try:
                        watch_tick(lease['id'], session_out, result_file)
                    except Exception as error:  # the watch must never hurt the job
                        print(f'agent-budget: watch skipped ({type(error).__name__})', file=sys.stderr)
        return code if code >= 0 else 128 - code
    except OSError as error:
        print(f'agent-budget: unable to start command: {error.strerror}', file=sys.stderr)
        return 127
    finally:
        if lease:
            try:
                finish(lease, adopted, spawned, received, child, started, session_out, result_file)
            except Exception:
                pass  # the command's exit status is the answer, whatever happened to the ledger
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def finish(lease, adopted, spawned, received, child, started, session_out, result_file):
    sessions = read_session_file(session_out or '')
    try:
        if adopted:
            _, _, found = usage_for_sessions(lease.get('agent') or lease['provider'], sessions, result_file, lease.get('created', 0) - 2)
            update_lease(lease['id'], session_ids=[*sessions, *found])
        elif not spawned:
            release(lease['id'])  # nothing ran, so there is no completed output to log
        else:
            code = child.returncode
            outcome = 'cancelled' if received else 'ok' if code == 0 else 'error'
            settle(lease['id'], session_ids=sessions, outcome=outcome, result_file=result_file,
                   lease_hint=lease, discover_in=os.getcwd())
    except Exception as error:
        print(f'agent-budget: settle failed ({type(error).__name__}); the lease is left for sweep', file=sys.stderr)
        if not adopted:
            try:
                release(lease['id'])
            except Exception:
                pass


def view(provider, reading, model, leases, waiters=()):
    mine = [l for l in leases if l['provider'] == provider]
    reserved_by_window = {name: sum(lease_pct(lease, name, model) for lease in mine)
                          for name in reading['windows']}
    reserved = reserved_by_window.get('five_hour', next(iter(reserved_by_window.values()), 0))
    now = time.time()
    return dict(reading, reserved_pct=reserved, reserved_pct_by_window=reserved_by_window, estimates=model,
                reserved_tokens=round(sum(lease_tokens(l, {provider: model}) for l in mine)),
                leases=[dict(id=l['id'], task=l.get('task') or l.get('label'), role=l.get('role'),
                             tokens=round(lease_tokens(l, {provider: model})), pct=l['pct'],
                             interactive=bool(l.get('interactive')), over_run=bool(l.get('over_run')))
                        for l in mine],
                waiting=[dict(task=w.get('task'), role=w['role'], tokens=round(w['tokens']), pct=w['pct'],
                              waited_s=round(now - w['arrived']), bypassed=w.get('bypassed', 0))
                         for w in waiters if w['provider'] == provider],
                windows={k: dict(v, reserved_pct=reserved_by_window[k],
                                 headroom=v['cap'] - v['live'] - reserved_by_window[k]
                                 if number(v.get('live')) else None)
                         for k, v in reading['windows'].items()})


def add_lease_args(p, required_role):
    p.add_argument('--provider', '--agent', dest='provider', choices=PROVIDERS, required=True)
    p.add_argument('--role', choices=ROLES, required=required_role)
    p.add_argument('--tokens', type=int, help='reserve this many new tokens instead of the role estimate')
    p.add_argument('--model')
    p.add_argument('--ticket', help='Linear ticket, e.g. DEV-7')
    p.add_argument('--repo')
    p.add_argument('--kind', help='task kind for estimates (default: the role)')
    p.add_argument('--interactive', action='store_true', help='never block: record the reservation and warn if short')


def emit(a, value, text):
    print(json.dumps(value) if a.json else text)


def cmd_reserve(a, parser):
    if a.tokens is not None and a.tokens <= 0:
        parser.error('--tokens must be positive')
    try:
        return reserve_flow(a)
    except Exception as error:
        if not a.interactive:
            raise
        # An interactive session is never blocked, not even by a broken ledger directory.
        print(f'agent-budget: reservation skipped ({type(error).__name__}); session continues', file=sys.stderr)
        return 0


def reserve_flow(a):
    meta = dict(model=a.model, task=a.task, linear_id=a.ticket, repo=a.repo)
    received, previous = [], {}
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        previous[sig] = signal.signal(sig, lambda signum, _f: received.append(signum))
    try:
        parent = parent_lease(a.provider)
        if parent and a.adopt:
            lease = adopt(parent, a.tokens, meta=meta, wait=a.wait, received=received)
            if lease and not received:
                emit(a, dict(lease, adopted=True), lease['id'])
        else:
            other = os.environ.get('AGENT_BUDGET_LEASE_ID')
            lineage = dict(child_of=parent['id'], parent_lease_id=parent['id']) if parent else dict(parent_lease_id=other)
            lease = admit(a.provider, a.role or 'worker', wait=a.wait, interactive=a.interactive, received=received,
                          tokens=a.tokens, kind=a.kind, pid=a.pid or owner_pid(), ttl=a.ttl, cwd=os.getcwd(), **lineage, **meta)
            if lease and not received:
                if a.interactive and lease.get('over_capacity'):
                    print(f'agent-budget: {a.provider} headroom is short for this session; reserved anyway', file=sys.stderr)
                emit(a, lease, lease['id'])
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    if received:
        return 128 + received[-1]
    if not lease:
        print('agent-budget: no headroom; retry with --wait', file=sys.stderr)
        return EXIT_NO_HEADROOM
    return 0


def read_actual_file(path):
    try:
        text = Path(path).read_text()
    except OSError as error:
        raise ValueError(f'cannot read {path}: {error.strerror}')
    try:
        data = json.loads(text)
    except ValueError:
        data, _ = tokens_lib().load_result(str(path))
    parts = [usage_from_obj(d) for d in (data if isinstance(data, list) else [data])]
    total = blank_usage()
    for part in parts:
        if part:
            add_usage(total, part)
    if not any(parts):
        raise ValueError(f'{path} holds no token usage')
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    status = sub.add_parser('status')
    status.add_argument('--json', action='store_true')
    for name in ('allow', 'lease', 'run'):
        p = sub.add_parser(name)
        p.add_argument('--provider', '--agent', dest='provider', choices=PROVIDERS, required=True)
        p.add_argument('--role', choices=ROLES, required=True)
        if name == 'allow':
            p.add_argument('--want', type=int, default=1)
        if name != 'run':
            p.add_argument('--json', action='store_true')
        if name in ('lease', 'run'):
            p.add_argument('--label')
        if name == 'lease':
            p.add_argument('--pid', type=int, required=True, help='long-lived lease owner, not this CLI')
            p.add_argument('--ttl', type=float)
        if name == 'run':
            p.add_argument('--wait', action='store_true')
            p.add_argument('--tokens', type=int, help='reserve this many new tokens instead of the role estimate')
            p.add_argument('--model')
            p.add_argument('--task')
            p.add_argument('--ticket', help='Linear ticket, e.g. DEV-7')
            p.add_argument('--repo')
            p.add_argument('--kind', help='task kind for estimates (default: the role)')
            p.add_argument('--interactive', action='store_true', help='never block: record the reservation and warn if short')
            p.add_argument('--adopt', action='store_true', help='attach to the parent lease instead of taking a child lease')
            p.add_argument('--ttl', type=float, help='seconds a lease may go without a heartbeat (default: from history)')
            p.add_argument('--session-out', help='file the command writes its session id(s) to')
            p.add_argument('--result-file', help='file holding the command\'s stdout, for its result JSON or Codex events')
            p.add_argument('command', nargs=argparse.REMAINDER)
    p = sub.add_parser('reserve', help='reserve tokens in the shared ledger; prints the lease id')
    add_lease_args(p, required_role=False)
    p.add_argument('--task', required=True)
    p.add_argument('--wait', action='store_true')
    p.add_argument('--adopt', action='store_true', help='attach to the live parent lease (AGENT_BUDGET_LEASE_ID) instead of taking a child lease')
    p.add_argument('--pid', type=int, help='long-lived owner of the reservation (default: the calling process, past transient shells)')
    p.add_argument('--ttl', type=float)
    p.add_argument('--json', action='store_true')
    p = sub.add_parser('update', help='revise a reservation; exits 4 when an increase does not fit')
    p.add_argument('--lease', required=True)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--tokens', type=int)
    group.add_argument('--add-tokens', type=int)
    p.add_argument('--session-id', action='append', default=[])
    p.add_argument('--force', action='store_true', help='apply an increase that does not fit and record an over-run')
    p.add_argument('--owner', action='store_true', help='act on a lease inherited through AGENT_BUDGET_LEASE_ID (refused otherwise)')
    p.add_argument('--json', action='store_true')
    p = sub.add_parser('settle', help='release a reservation and log its one completed ledger row')
    p.add_argument('--lease', required=True)
    p.add_argument('--actual-json', help='file with token counts, a Claude/Cursor result JSON or a Codex usage object')
    for field in ('input', 'cache-write', 'cache-read', 'output'):
        p.add_argument('--' + field, type=int)
    p.add_argument('--session-id', action='append', default=[])
    p.add_argument('--result-file', help='file holding the job\'s stdout, to read usage from when none is given')
    p.add_argument('--outcome', choices=OUTCOMES, default='ok')
    p.add_argument('--owner', action='store_true', help='act on a lease inherited through AGENT_BUDGET_LEASE_ID (refused otherwise)')
    p.add_argument('--json', action='store_true')
    p = sub.add_parser('release')
    p.add_argument('id')
    p.add_argument('--owner', action='store_true', help='act on a lease inherited through AGENT_BUDGET_LEASE_ID (refused otherwise)')
    sub.add_parser('sweep', help='settle leases whose owner died without settling')
    a = parser.parse_args(argv)
    target = {'release': lambda: a.id, 'update': lambda: a.lease, 'settle': lambda: a.lease}.get(a.cmd)
    if target and not a.owner and target() in inherited_ids():
        # The lease named in the environment belongs to the process that exported it, which
        # settles it; a nested job that settled or released it would end the parent's run early.
        print(f'agent-budget: {target()} belongs to the enclosing run; reserve your own lease '
              f'(add --adopt to attach to it) or pass --owner if you really own it', file=sys.stderr)
        return EXIT_NOT_OWNER
    if a.cmd == 'release':
        release(a.id)
    elif a.cmd == 'sweep':
        with lock():
            reap()
        print(sweep_reaped())
    elif a.cmd == 'status':
        sweep_reaped()
        models = cached_estimates()
        live = {p: readings(p) for p in PROVIDERS}
        with lock():
            leases = reap()
            waiting = reap_waiters()
            result = {p: view(p, live[p], models[p], leases, waiting) for p in PROVIDERS}
        if a.json:
            print(json.dumps(result))
        else:
            for p, v in result.items():
                factors = v["estimates"].get("factor_source")
                factor_note = (','.join(f'{w}={s}' for w, s in factors.items())
                               if isinstance(factors, dict) else factors)
                print(f'{p}: reserved ' + ', '.join(f'{w}={pct:.2f}%' for w, pct in v['reserved_pct_by_window'].items())
                      + f' / {v["reserved_tokens"]} tokens ({factor_note})')
                for w, value in v['windows'].items():
                    print(f'  {w}: live={value["live"]} cap={value["cap"]} headroom={value["headroom"]}')
                print('  job %: ' + ', '.join(f'{r}=' + '/'.join(
                    f'{w}:{pct:.2f}' for w, pct in c['pct'].items())
                    for r, c in models[p]['roles'].items()))
                for w in v['waiting']:
                    need = primary_pct(w['pct'], p)
                    print(f'  waiting: {w["task"] or w["role"]} needs {w["tokens"]} tokens ({need:.2f}%), '
                          f'queued {w["waited_s"]}s, overtaken {w["bypassed"]}x')
    elif a.cmd == 'allow':
        if a.want < 0:
            parser.error('--want must be nonnegative')
        count = allow(a.provider, a.role, a.want)
        print(json.dumps({'allowed': count}) if a.json else count)
    elif a.cmd == 'lease':
        if a.pid <= 0 or (a.ttl is not None and a.ttl <= 0):
            parser.error('--pid and --ttl must be positive')
        lease = acquire(a.provider, a.role, a.pid, a.ttl, a.label)
        print(json.dumps(lease) if a.json else lease['id'] if lease else '')
        return 0 if lease else 3
    elif a.cmd == 'reserve':
        return cmd_reserve(a, parser)
    elif a.cmd == 'update':
        if a.tokens is None and a.add_tokens is None and not a.session_id:
            parser.error('update needs --tokens, --add-tokens or --session-id')
        status_, lease = update_lease(a.lease, a.tokens, a.add_tokens, a.session_id, a.force)
        if status_ == 'missing':
            print(f'agent-budget: no live lease {a.lease}', file=sys.stderr)
            return EXIT_NO_LEASE
        emit(a, dict(lease, status=status_), f'{status_}: {round(lease_tokens(lease))} tokens reserved')
        if status_ == 'would_exceed':
            print('agent-budget: the increase would exceed headroom; the reservation is unchanged and nothing was stopped', file=sys.stderr)
            return EXIT_WOULD_EXCEED
    elif a.cmd == 'settle':
        flags = {k: getattr(a, k) for k in ('input', 'cache_write', 'cache_read', 'output')}
        try:
            if a.actual_json:
                actual = read_actual_file(a.actual_json)
            elif any(v is not None for v in flags.values()):
                actual = {k: v or 0 for k, v in flags.items()}
            else:
                actual = None
        except ValueError as error:
            parser.error(str(error))
        status_, row = settle(a.lease, actual, a.session_id, a.outcome, a.result_file)
        if status_ == 'missing':
            print(f'agent-budget: no lease or ledger row for {a.lease}', file=sys.stderr)
            return EXIT_NO_LEASE
        emit(a, dict(row, status=status_), f'{status_}: {row["actual_total"]} new tokens ({row["outcome"]})')
    else:
        command = a.command[1:] if a.command[:1] == ['--'] else a.command
        if not command:
            parser.error('run requires -- CMD...')
        return run(a.provider, a.role, command, a.wait, a.label, tokens=a.tokens, model=a.model, task=a.task,
                   ticket=a.ticket, repo=a.repo, kind=a.kind, interactive=a.interactive,
                   session_out=a.session_out, result_file=a.result_file, adopt_parent=a.adopt, ttl=a.ttl)
    return 0

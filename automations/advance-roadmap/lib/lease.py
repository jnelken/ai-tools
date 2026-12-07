#!/usr/bin/env python3
"""Mark which IN_PROGRESS.md items a live session is working, so agents don't duplicate work.

A lease is one indented sub-bullet under its item, so it moves with the item and is deleted with it:

    - [ ] CON-4570 post-cutover observation ...
      - Lease: <session> | <provider> | <host> | expected 2026-12-07T19:30Z

The expected time is a hint for readers, never an expiry: a lease is not released because the clock
passed it. It is released when its owner closes out or self-destructs (`release`), or when the owner
is no longer an active session on this machine (`reap`, and `claim` over a dead one). A lease whose
owner cannot be checked (another host, or a provider with no local session record) counts as held.
"""
import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import punchin

LEASE = re.compile(
    r'^[ \t]+- Lease: (?P<session>[A-Za-z0-9_.:-]{1,160}) \| (?P<provider>[^|\n]+) \| '
    r'(?P<host>[^|\n]+) \| expected (?P<expected>\d{4}-\d\d-\d\dT\d\d:\d\dZ)[ \t]*$'
)
ITEM = re.compile(r'^- \[ \] ')
LIVE, DEAD, UNKNOWN = 'live', 'dead', 'unknown'


def local_host():
    return socket.gethostname().split('.')[0]


def session_state(session, host, provider, sessions_dir=None, ps_output=None):
    """Is `session` still an active session? `live`, `dead`, or `unknown` (cannot be checked here).

    Claude Code keeps `~/.claude/sessions/<pid>.json` (with `sessionId`) for a running session and
    removes it when the process dies, so on the lease's own host a missing record means dead. Other
    hosts and other providers are only `live` when `ps` shows the id; otherwise `unknown`."""
    if host != local_host():
        return UNKNOWN
    if provider == 'claude':
        directory = Path(sessions_dir) if sessions_dir else Path.home() / '.claude' / 'sessions'
        for record in directory.glob('*.json'):
            try:
                data = json.loads(record.read_text(encoding='utf8'))
                if data.get('sessionId') == session:
                    os.kill(int(data['pid']), 0)
                    return LIVE
            except PermissionError:
                return LIVE  # the process exists; we just may not signal it
            except (OSError, ValueError, KeyError, TypeError):
                continue
    if ps_output is None:
        ps_output = subprocess.run(['ps', '-axo', 'command'], capture_output=True, text=True).stdout
    if session in ps_output:
        return LIVE
    return DEAD if provider == 'claude' else UNKNOWN


def _target(root):
    claude = root / '.claude' / 'IN_PROGRESS.md'
    target = claude if claude.exists() or claude.is_symlink() else root / 'IN_PROGRESS.md'
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError('IN_PROGRESS.md is a symlink')
    if not target.is_file():
        raise ValueError('no IN_PROGRESS.md in the primary checkout')
    return target


def _items(lines):
    """Yield (start, end) line spans of each open item, skipping agent-work registration blocks."""
    inside = False
    spans = []
    for index, line in enumerate(lines):
        if line.startswith('<!-- agent-work:'):
            inside = True
        elif line.startswith('<!-- /agent-work:'):
            inside = False
        elif not inside and ITEM.match(line):
            end = index + 1
            while end < len(lines) and lines[end][:1] in (' ', '\t'):
                end += 1
            spans.append((index, end))
    return spans


def leases(lines, span):
    return [(i, LEASE.match(lines[i])) for i in range(*span) if LEASE.match(lines[i])]


def _write(target, original, updated, root):
    if updated == original:
        return
    fd, name = tempfile.mkstemp(prefix='.lease-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf8') as out:
            out.write(updated)
        os.chmod(name, target.stat().st_mode & 0o777)
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _locked(workspace):
    root = punchin.primary_checkout(workspace)
    lock = Path(tempfile.gettempdir()) / ('agent-punch-in-' + hashlib.sha256(os.fsencode(root)).hexdigest() + '.lock')
    return root, lock.open('a+')


def _read(target):
    text = target.read_text(encoding='utf8')
    return text, text.split('\n')


def claim(workspace, session, provider, match, hours=4.0, now=None, state=session_state):
    """Lease the one open item containing `match` to `session`. Returns the item's first line.

    Raises LookupError when `match` finds no item or several, and PermissionError when another
    session holds a live (or unverifiable) lease on it. A dead owner's lease is replaced."""
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', session):
        raise ValueError('invalid session ID')
    clean = lambda v: ' '.join(str(v or 'unknown').split()).replace('|', '/').replace('`', '')[:60]
    root, handle = _locked(workspace)
    with handle, punchin.exclusive_lock(handle):
        target = _target(root)
        original, lines = _read(target)
        spans = [s for s in _items(lines) if match in '\n'.join(lines[s[0]:s[1]])]
        if len(spans) != 1:
            raise LookupError(f'{len(spans)} open items contain {match!r}; need exactly 1')
        start, end = spans[0]
        for index, found in leases(lines, (start, end)):
            if found['session'] != session:
                if state(found['session'], found['host'].strip(), found['provider'].strip()) != DEAD:
                    raise PermissionError(
                        f"held by {found['session']} ({found['provider'].strip()} on {found['host'].strip()}, "
                        f"expected {found['expected']})")
        expected = ((now or datetime.now(timezone.utc)) + timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%MZ')
        entry = f'  - Lease: {session} | {clean(provider)} | {local_host()} | expected {expected}'
        # Drop every other (dead) lease and any older lease of ours, then add one fresh line.
        kept = [l for i, l in enumerate(lines[start:end], start) if not LEASE.match(l)]
        kept.append(entry)
        updated = '\n'.join(lines[:start] + kept + lines[end:])
        _write(target, original, updated, root)
        return lines[start]


def release(workspace, session):
    """Remove every lease `session` holds. Run by close-out and self-destruct. Returns the count."""
    root, handle = _locked(workspace)
    with handle, punchin.exclusive_lock(handle):
        try:
            target = _target(root)
        except ValueError:
            return 0
        original, lines = _read(target)
        drop = {i for s in _items(lines) for i, m in leases(lines, s) if m['session'] == session}
        _write(target, original, '\n'.join(l for i, l in enumerate(lines) if i not in drop), root)
        return len(drop)


def reap(workspace, state=session_state):
    """Remove leases whose owner is verifiably gone. `unknown` owners keep their lease. Returns them."""
    root, handle = _locked(workspace)
    with handle, punchin.exclusive_lock(handle):
        try:
            target = _target(root)
        except ValueError:
            return []
        original, lines = _read(target)
        drop, gone = set(), []
        for span in _items(lines):
            for index, m in leases(lines, span):
                if state(m['session'], m['host'].strip(), m['provider'].strip()) == DEAD:
                    drop.add(index)
                    gone.append((lines[span[0]][:80], m['session']))
        _write(target, original, '\n'.join(l for i, l in enumerate(lines) if i not in drop), root)
        return gone


def status(workspace, state=session_state):
    """Every lease as (item first line, session, provider, host, expected, live|dead|unknown)."""
    root = punchin.primary_checkout(workspace)
    try:
        _, lines = _read(_target(root))
    except ValueError:
        return []
    return [(lines[s[0]][:80], m['session'], m['provider'].strip(), m['host'].strip(), m['expected'],
             state(m['session'], m['host'].strip(), m['provider'].strip()))
            for s in _items(lines) for _, m in leases(lines, s)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('claim', help='lease the one open item containing --match')
    c.add_argument('--workspace', required=True)
    c.add_argument('--session', required=True)
    c.add_argument('--provider', required=True)
    c.add_argument('--match', required=True, help='substring unique to the item')
    c.add_argument('--hours', type=float, default=4.0, help='expected hours of work (a hint, not an expiry)')
    r = sub.add_parser('release', help='drop every lease a session holds')
    r.add_argument('--workspace', required=True)
    r.add_argument('--session', required=True)
    for name, text in (('reap', 'drop leases whose owner is verifiably not running'), ('status', 'list leases')):
        s = sub.add_parser(name, help=text)
        s.add_argument('--workspace', required=True)
    a = p.parse_args()
    try:
        if a.cmd == 'claim':
            print('leased:', claim(a.workspace, a.session, a.provider, a.match, a.hours)[:100])
        elif a.cmd == 'release':
            print('released', release(a.workspace, a.session))
        elif a.cmd == 'reap':
            for item, session in reap(a.workspace):
                print(f'reaped {session} from {item}')
        else:
            for row in status(a.workspace):
                print(' | '.join(row))
    except PermissionError as error:
        print('held:', error)
        return 3
    except (LookupError, ValueError) as error:
        print('error:', error)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

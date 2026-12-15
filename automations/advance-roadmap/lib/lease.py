#!/usr/bin/env python3
"""Mark which `.in-progress/` items a live session is working, so agents don't duplicate work.

A lease is one indented sub-bullet under its item. Claiming moves the item from open.md to
claimed.md; releasing or reaping the lease moves it back (see inprogress.py), and `finish` deletes
it once its work is done:

    - [ ] CON-4570 post-cutover observation ...
      - Lease: <session> | <provider> | <host> | expected 2026-12-07T19:30Z

The expected time is a hint for readers, never an expiry: a lease is not released because the clock
passed it. It is released when its owner closes out or self-destructs (`release`), or when the owner
is no longer an active session on this machine (`reap`, and `claim` over a dead one). A lease whose
owner cannot be checked (another host, or a provider with no local session record) counts as held.
`reap` also drops punch-in blocks in owners.md whose session is verifiably gone, and leases each
unleased item whose `Owner` anchor names a live local session to that session (inprogress.py).

`--session` and `--from` take a session id or a live session's current name. `claim --from <holder>`
moves a live lease from that holder, which is how a handoff passes an item to its successor.
"""
import argparse
from datetime import datetime, timedelta, timezone

import inprogress
from inprogress import DEAD, LIVE, UNKNOWN, LEASE, local_host, session_state  # noqa: F401  (re-exported)


def claim(workspace, session, provider, match, hours=4.0, now=None, state=session_state, takeover_from=None):
    """Lease the one open item containing `match` to `session` (taking it from `takeover_from` when
    that session holds it). Returns the item's first line."""
    expected = ((now or datetime.now(timezone.utc)) + timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%MZ')
    return inprogress.claim(workspace, session, provider, match, expected, now=now, state=state,
                            takeover_from=takeover_from)


def finish(workspace, session, match):
    """Delete this session's claimed item containing `match` because its work is done."""
    return inprogress.finish(workspace, session, match)


def release(workspace, session):
    """Remove every lease `session` holds. Run by close-out and self-destruct. Returns the count."""
    try:
        return inprogress.release(workspace, session)
    except ValueError:
        return 0


def reap(workspace, state=session_state):
    """Remove leases and punch-ins whose owner is verifiably gone. Returns (item, session) pairs."""
    try:
        return inprogress.sync(workspace, reap=True, state=state)['reaped']
    except ValueError:
        return []


def status(workspace, state=session_state):
    """Every lease as (item first line, session, provider, host, expected, live|dead|unknown)."""
    return inprogress.lease_status(workspace, state=state)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('claim', help='lease the one open item containing --match')
    c.add_argument('--workspace', required=True)
    c.add_argument('--session', required=True)
    c.add_argument('--provider', required=True)
    c.add_argument('--match', required=True, help='substring unique to the item')
    c.add_argument('--hours', type=float, default=4.0, help='expected hours of work (a hint, not an expiry)')
    c.add_argument('--from', dest='takeover_from', help='take the lease over from this live holder (a handoff)')
    f = sub.add_parser('finish', help="delete this session's finished claimed item containing --match")
    f.add_argument('--workspace', required=True)
    f.add_argument('--session', required=True)
    f.add_argument('--match', required=True, help='substring unique to the item')
    r = sub.add_parser('release', help='drop every lease a session holds; its items return to open.md')
    r.add_argument('--workspace', required=True)
    r.add_argument('--session', required=True)
    for name, text in (('reap', 'drop leases and punch-ins whose owner is verifiably not running'),
                       ('status', 'list leases')):
        s = sub.add_parser(name, help=text)
        s.add_argument('--workspace', required=True)
    a = p.parse_args()
    try:
        if hasattr(a, 'session'):
            a.session = inprogress.resolve_session(a.session)
        if a.cmd == 'claim':
            holder = inprogress.resolve_session(a.takeover_from) if a.takeover_from else None
            print('leased:', claim(a.workspace, a.session, a.provider, a.match, a.hours, takeover_from=holder)[:100])
        elif a.cmd == 'finish':
            print('finished:', finish(a.workspace, a.session, a.match)[:100])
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

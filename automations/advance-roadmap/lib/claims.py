#!/usr/bin/env python3
"""Cross-machine repo claims for advance-roadmap schedulers (ADR 0012).

Each personal machine (JMIV, OMEN, ...) runs its own scheduler. The only state they share is
one claim per repo, kept on GitHub as the ref `refs/roadmap/claim` in that repo's `origin`:

- claim:     push a parentless commit to the ref. A plain push can't overwrite a ref that
             already exists, so when two machines race, GitHub accepts exactly one.
- heartbeat: push a child commit (a fast-forward) every 15 minutes while the worker runs.
- release:   delete the ref with --force-with-lease, so a machine only ever deletes its own.
- takeover:  a claim whose last heartbeat is older than the stale window (48 hours) may be
             replaced with --force-with-lease against that exact stale commit.

The claim commit's tree is empty; its message is one title line plus a JSON body. The ref isn't
a branch, so it shows in no PR list, starts no CI, and a normal `git fetch` ignores it.

Exit codes for the CLI: 0 done, 3 held by another host (claim refused), 2 usage or git error.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inprogress import local_host  # noqa: E402

REF = 'refs/roadmap/claim'
LOCAL_REF = 'refs/roadmap/remote-claim'
TITLE = 'advance-roadmap claim'
FORMAT = 1
STALE_HOURS = float(os.environ.get('ADVANCE_ROADMAP_CLAIM_STALE_HOURS', '48'))
HELD = 3
EMPTY_TREE_INPUT = b''


class ClaimError(RuntimeError):
    pass


def root():
    return Path(os.environ.get('ADVANCE_ROADMAP_ROOT', Path.home() / '.claude/automations/advance-roadmap'))


def enabled():
    """ADVANCE_ROADMAP_CLAIMS=1/0 wins; unset, the machine-local switch file `claims.on` in ROOT decides."""
    value = os.environ.get('ADVANCE_ROADMAP_CLAIMS')
    if value is not None:
        return value == '1'
    return (root() / 'claims.on').exists()


def host():
    return os.environ.get('ADVANCE_ROADMAP_HOST') or local_host()


def now_utc():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_stamp(value):
    return datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def git(repo, *args, input_bytes=None, check=True):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'advance-roadmap', 'GIT_AUTHOR_EMAIL': 'advance-roadmap@localhost',
           'GIT_COMMITTER_NAME': 'advance-roadmap', 'GIT_COMMITTER_EMAIL': 'advance-roadmap@localhost',
           'GIT_TERMINAL_PROMPT': '0'}
    proc = subprocess.run(['git', '-C', str(repo), *args], input=input_bytes, capture_output=True,
                          env=env, timeout=120)
    if check and proc.returncode != 0:
        raise ClaimError(f"git {' '.join(args)} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc


def remote_sha(repo):
    """The claim commit on origin, or None when the repo is unclaimed."""
    out = git(repo, 'ls-remote', 'origin', REF).stdout.decode().split()
    return out[0] if out else None


def read(repo):
    """The current claim as a dict (with its `sha`), or None."""
    sha = remote_sha(repo)
    if not sha:
        return None
    git(repo, 'fetch', '--quiet', '--no-tags', 'origin', f'+{REF}:{LOCAL_REF}')
    body = git(repo, 'log', '-1', '--format=%B', sha).stdout.decode()
    try:
        record = json.loads(body.split('\n', 1)[1])
    except (IndexError, json.JSONDecodeError):
        record = {'host': 'unknown', 'format': None}
    record['sha'] = sha
    return record


def is_stale(record, moment=None):
    try:
        beat = parse_stamp(record.get('heartbeat') or record['started'])
    except (KeyError, ValueError):
        return True
    return (moment or now_utc()) - beat > timedelta(hours=STALE_HOURS)


def ours(record, item=None):
    return bool(record) and record.get('host') == host() and (item is None or record.get('item') == item)


def _commit(repo, record, parent=None):
    tree = git(repo, 'mktree', input_bytes=EMPTY_TREE_INPUT).stdout.decode().strip()
    message = TITLE + '\n\n' + json.dumps(record, sort_keys=True) + '\n'
    args = ['commit-tree', tree, '-m', message]
    if parent:
        args += ['-p', parent]
    return git(repo, *args).stdout.decode().strip()


def _push(repo, sha, lease=None):
    args = ['push', '--quiet', '--porcelain']
    if lease is not None:
        args.append(f'--force-with-lease={REF}:{lease}')
    return git(repo, *args, 'origin', f'{sha}:{REF}', check=False).returncode == 0


def _ai_tools_commit():
    proc = subprocess.run(['git', '-C', str(Path(__file__).resolve().parents[3]), 'rev-parse', '--short', 'HEAD'],
                          capture_output=True, text=True, timeout=10)
    return proc.stdout.strip() or None


def claim(repo, item, branch=None, run_stamp=None, touchpoints=None, moment=None):
    """Claim `repo` for `item`. Returns (True, record) when this host holds it afterwards,
    (False, holder) when another host's live claim stands."""
    moment = moment or now_utc()
    current = read(repo)
    if current and isinstance(current.get('format'), int) and current['format'] > FORMAT:
        raise ClaimError(f"claim format {current.get('format')} is newer than this scheduler knows ({FORMAT})")
    if current and ours(current, item):
        return True, current
    if current and not is_stale(current, moment):
        return False, current
    record = {'format': FORMAT, 'host': host(), 'item': item, 'branch': branch, 'stamp': run_stamp,
              'touchpoints': touchpoints or [], 'started': stamp(moment), 'heartbeat': stamp(moment),
              'ai_tools': _ai_tools_commit()}
    if current:
        record['took_over_from'] = {'host': current.get('host'), 'item': current.get('item'),
                                    'heartbeat': current.get('heartbeat')}
    sha = _commit(repo, record)
    if not _push(repo, sha, lease=current['sha'] if current else None):
        holder = read(repo)
        if holder and ours(holder, item):
            return True, holder
        return False, holder or {'host': 'unknown'}
    record['sha'] = sha
    return True, record


def heartbeat(repo, item=None, moment=None):
    """Move this host's claim forward. Returns False when the claim is no longer ours."""
    current = read(repo)
    if not ours(current, item):
        return False
    record = {k: v for k, v in current.items() if k != 'sha'}
    record['heartbeat'] = stamp(moment or now_utc())
    sha = _commit(repo, record, parent=current['sha'])
    return _push(repo, sha)


def release(repo, item=None):
    """Delete this host's claim. Returns False when there is no claim of ours to delete."""
    current = read(repo)
    if not ours(current, item):
        return False
    proc = git(repo, 'push', '--quiet', f"--force-with-lease={REF}:{current['sha']}", 'origin', f':{REF}',
               check=False)
    return proc.returncode == 0


def holder_elsewhere(repo, moment=None):
    """Another host's live claim on `repo`, or None (unclaimed, ours, or stale)."""
    current = read(repo)
    if not current or current.get('host') == host() or is_stale(current, moment):
        return None
    return current


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('show', 'claim', 'heartbeat', 'release'):
        p = sub.add_parser(name)
        p.add_argument('--repo', required=True)
        if name != 'show':
            p.add_argument('--item')
        if name == 'claim':
            p.add_argument('--branch')
            p.add_argument('--stamp')
    args = parser.parse_args(argv)
    try:
        if args.command == 'show':
            print(json.dumps(read(args.repo)))
            return 0
        if args.command == 'claim':
            if not args.item:
                parser.error('claim needs --item')
            ok, record = claim(args.repo, args.item, args.branch, args.stamp)
            print(json.dumps(record))
            return 0 if ok else HELD
        if args.command == 'heartbeat':
            return 0 if heartbeat(args.repo, args.item) else HELD
        return 0 if release(args.repo, args.item) else HELD
    except (ClaimError, subprocess.TimeoutExpired) as error:
        print(f'claims: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

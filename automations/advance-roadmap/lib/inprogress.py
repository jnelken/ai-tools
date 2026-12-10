#!/usr/bin/env python3
"""The per-repository `.in-progress/` folder: work that outlives one agent session.

It lives only in the primary checkout (never in a linked worktree), is gitignored, and holds one
file per list, so the file an item sits in says what state it is in:

    open.md       actionable now, plus the context prose and close-out history. The only file
                  /pick-up and the pick-up-nudge hook read.
    scheduled.md  items tagged `[not before YYYY-MM-DD]` (local date) or
                  `[not before YYYY-MM-DDTHH:MMZ]` (UTC) whose time has not come yet.
    claimed.md    items a session has leased (an indented `- Lease: …` sub-bullet).
    owners.md     punch-in ownership blocks (`<!-- agent-work:<session> -->`), machine-written.

`sync` keeps that true. It migrates the legacy single file (`.claude/IN_PROGRESS.md` or a root
`IN_PROGRESS.md`), optionally reaps leases and punch-ins whose owner is verifiably gone, then
re-files every item by its tag and lease: a scheduled item whose time has passed and a claimed
item whose lease was released both return to open.md. Items keep their `## Section` heading when
they move, so writers only need to get the tag or the lease line right.

    inprogress.py sync --workspace <repo-or-worktree> [--reap]   # JSON counts; run before reading
    inprogress.py path --workspace <repo-or-worktree>            # the folder, after migrating
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

DIR = '.in-progress'
OPEN, SCHEDULED, CLAIMED, OWNERS = 'open.md', 'scheduled.md', 'claimed.md', 'owners.md'
FILES = (OPEN, SCHEDULED, CLAIMED, OWNERS)
TITLES = {OPEN: '# In Progress', SCHEDULED: '# Scheduled', CLAIMED: '# Claimed', OWNERS: '# Owners'}
LEGACY = ('.claude/IN_PROGRESS.md', 'IN_PROGRESS.md')
TEMPLATE = '# In Progress\n\n_Nothing outstanding._\n'
EMPTY_LINE = '_Nothing outstanding._'

ITEM = re.compile(r'^(?P<indent>[ \t]*)- \[ \] ')
LEASE = re.compile(
    r'^[ \t]+- Lease: (?P<session>[A-Za-z0-9_.:-]{1,160}) \| (?P<provider>[^|\n]+) \| '
    r'(?P<host>[^|\n]+) \| expected (?P<expected>\d{4}-\d\d-\d\dT\d\d:\d\dZ)[ \t]*$'
)
DEFER = re.compile(r'^[ \t]*- \[ \] \[not before (\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d)Z)?\]')
BLOCK_START = re.compile(r'^<!-- agent-work:(?P<session>[^ >]+) -->')
BLOCK_END = '<!-- /agent-work:'
LIVE, DEAD, UNKNOWN = 'live', 'dead', 'unknown'


# ---- checkout, lock, time -------------------------------------------------------------------

@contextlib.contextmanager
def exclusive_lock(handle):
    """Hold an exclusive lock on an open file: flock on POSIX, msvcrt byte lock on Windows."""
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
        return
    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)  # retries ~10s, then raises OSError
    try:
        yield
    finally:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def primary_checkout(path):
    """The primary checkout that owns `path`. The folder lives only there, never in a linked worktree."""
    root = Path(path).resolve(strict=True)
    dotgit = root / '.git'
    if dotgit.is_dir() and not dotgit.is_symlink():
        return root
    if dotgit.is_file() and not dotgit.is_symlink():
        # A linked worktree's .git is a file: "gitdir: <primary>/.git/worktrees/<name>".
        text = dotgit.read_text(encoding='utf8').strip()
        if not text.startswith('gitdir:'):
            raise ValueError('unrecognised .git file')
        gitdir = Path(text[len('gitdir:'):].strip())
        if not gitdir.is_absolute():
            gitdir = root / gitdir
        common = gitdir.resolve().parent.parent
        if common.name == '.git' and common.is_dir():
            return common.parent
    raise ValueError('workspace must be inside a Git checkout')


def find_root(path):
    """Like primary_checkout, but `path` may be any directory inside the checkout."""
    start = Path(path).resolve(strict=True)
    for candidate in (start, *start.parents):
        if (candidate / '.git').exists():
            return primary_checkout(candidate)
    raise ValueError('workspace must be inside a Git checkout')


@contextlib.contextmanager
def locked(root):
    """The per-checkout lock every writer of the folder (and punch-in) shares. Not reentrant."""
    lock = Path(tempfile.gettempdir()) / ('agent-punch-in-' + hashlib.sha256(os.fsencode(root)).hexdigest() + '.lock')
    with lock.open('a+') as handle, exclusive_lock(handle):
        yield


def current_time(now=None):
    """`now`, else $IN_PROGRESS_NOW (ISO date or datetime; naive means local), else the clock."""
    if now is None:
        raw = os.environ.get('IN_PROGRESS_NOW')
        now = datetime.fromisoformat(raw) if raw else datetime.now(timezone.utc)
    return now if now.tzinfo else now.astimezone()


def local_host():
    return socket.gethostname().split('.')[0]


def session_state(session, host, provider, sessions_dir=None, ps_output=None):
    """Is `session` still an active session? `live`, `dead`, or `unknown` (cannot be checked here).

    Claude Code keeps `~/.claude/sessions/<pid>.json` (with `sessionId`) for a running session and
    removes it when the process dies, so on the owner's own host a missing record means dead. Other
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


# ---- parsing --------------------------------------------------------------------------------

def blocks(lines):
    """(start, end, session) of each agent-work block, end exclusive (past the closing marker)."""
    spans, start = [], None
    for index, line in enumerate(lines):
        found = BLOCK_START.match(line)
        if found and start is None:
            start, session = index, found['session']
        elif start is not None and line.startswith(BLOCK_END):
            spans.append((start, index + 1, session))
            start = None
    return spans


def items(lines):
    """(start, end) of each open item outside agent-work blocks: a `- [ ]` line plus every
    following non-blank line indented deeper. A nested checkbox belongs to its parent."""
    inside = {i for s, e, _ in blocks(lines) for i in range(s, e)}
    spans, index = [], 0
    while index < len(lines):
        found = ITEM.match(lines[index])
        if index in inside or not found:
            index += 1
            continue
        depth, end = len(found['indent'].expandtabs(2)), index + 1
        while (end < len(lines) and lines[end].strip() and end not in inside
               and len(lines[end]) - len(lines[end].lstrip()) > depth):
            end += 1
        spans.append((index, end))
        index = end
    return spans


def leases(lines, span):
    return [(i, LEASE.match(lines[i])) for i in range(*span) if LEASE.match(lines[i])]


def not_before(line):
    """The `[not before …]` time on an item line: a date, a UTC datetime, or None (absent/malformed)."""
    found = DEFER.match(line)
    if not found:
        return None
    try:
        if found[2]:
            return datetime.fromisoformat(f'{found[1]}T{found[2]}:00+00:00')
        return date.fromisoformat(found[1])
    except ValueError:
        return None


def is_scheduled(line, now):
    when = not_before(line)
    if isinstance(when, datetime):
        return when > now
    return when is not None and when > now.astimezone().date()


def heading_of(lines, index):
    for line in reversed(lines[:index]):
        if line.startswith('## '):
            return line
    return None


def destination(lines, span, now):
    if leases(lines, span):
        return CLAIMED
    return SCHEDULED if is_scheduled(lines[span[0]], now) else OPEN


def urgent_count(lines):
    count, inside = 0, False
    for line in lines:
        if line.startswith('## '):
            inside = line.startswith('## Urgent')
        elif inside and re.match(r'^[ \t]*- ', line):
            count += 1
    return count


# ---- file io --------------------------------------------------------------------------------

def folder(root):
    path = Path(root) / DIR
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError(f'{DIR} is a symlink or not a directory')
    return path


def _path(root, name):
    path = folder(root) / name
    if path.is_symlink():
        raise ValueError(f'{DIR}/{name} is a symlink')
    return path


def _load(root, name):
    path = _path(root, name)
    return path.read_text(encoding='utf8').split('\n') if path.is_file() else None


def _save(root, name, lines):
    """Write atomically. A side file left with nothing in it is removed instead."""
    path = _path(root, name)
    text = '\n'.join(lines).rstrip('\n') + '\n'
    if name != OPEN and not items(lines) and not blocks(lines):
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, name_tmp = tempfile.mkstemp(prefix='.in-progress-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf8') as out:
            out.write(text)
        os.chmod(name_tmp, mode)
        os.replace(name_tmp, path)
    finally:
        if os.path.exists(name_tmp):
            os.unlink(name_tmp)


def ensure_ignored(root):
    """Make sure git ignores the folder, adding it to `.git/info/exclude` (local, never committed)
    when nothing else does. Returns whether it is ignored; False when git can't tell (not a repo)."""
    def ignored():
        return subprocess.run(['git', '-C', str(root), 'check-ignore', '-q', '--', f'{DIR}/{OPEN}'],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    code = ignored()
    if code != 1:
        return code == 0
    exclude = Path(root) / '.git' / 'info' / 'exclude'
    if not exclude.parent.parent.is_dir() or exclude.is_symlink():
        return False
    exclude.parent.mkdir(exist_ok=True)
    existing = exclude.read_text(encoding='utf8') if exclude.exists() else ''
    with exclude.open('a', encoding='utf8') as out:
        out.write(('' if not existing or existing.endswith('\n') else '\n') + f'/{DIR}/\n')
    return ignored() == 0


# ---- moving items ---------------------------------------------------------------------------

def _insert(lines, heading, chunk, name):
    """Insert `chunk` at the end of `heading`'s section (created if missing) or the document."""
    lines = [l for l in lines if l.strip() != EMPTY_LINE] if name == OPEN else list(lines)
    while lines and not lines[-1].strip():
        lines.pop()
    if heading:
        try:
            at = lines.index(heading) + 1
            while at < len(lines) and not lines[at].startswith('## '):
                at += 1
            while at > 0 and not lines[at - 1].strip():
                at -= 1
            return lines[:at] + chunk + lines[at:]
        except ValueError:
            pass
    # A new section goes before close-out's history in open.md, else at the end.
    history = next((i for i, l in enumerate(lines) if l.startswith('## Close-out sessions')), len(lines))
    while history > 0 and not lines[history - 1].strip():
        history -= 1
    block = [''] + ([heading] if heading else []) + chunk
    if history < len(lines) and lines[history].strip():
        block.append('')
    return lines[:history] + block + lines[history:]


def _tidy(docs, now):
    """Re-file every item and block into the file its state names. Returns the moves made."""
    moves = []
    for name in FILES:
        lines = docs[name]
        if lines is None:
            continue
        outgoing = [(s, e, OWNERS, None) for s, e, _ in blocks(lines) if name != OWNERS]
        outgoing += [(s, e, d, heading_of(lines, s)) for s, e in items(lines)
                     for d in [destination(lines, (s, e), now)] if d != name]
        for start, end, dest, heading in sorted(outgoing, reverse=True):
            chunk = lines[start:end]
            del lines[start:end]
            if start < len(lines) and start > 0 and not lines[start].strip() and not lines[start - 1].strip():
                del lines[start]
            moves.append((dest, heading, chunk, name))
    for dest, heading, chunk, source in reversed(moves):
        target = docs[dest] if docs[dest] is not None else [TITLES[dest], '']
        docs[dest] = _insert(target, heading if dest != OWNERS else None, chunk, dest)
    return [(chunk[0], source, dest) for dest, _, chunk, source in moves]


def _local_transcript(session):
    """Did `session` run on this machine? Claude keeps every transcript under ~/.claude/projects."""
    return any((Path.home() / '.claude' / 'projects').glob(f'*/{session}.jsonl'))


def _block_host(lines, session, provider):
    """The host a punch-in ran on: its `- Host:` line, else this machine when a local Claude
    transcript proves it (older blocks have no host line), else unknown."""
    for line in lines:
        found = re.match(r'^[ \t]+- Host: (\S+)', line)
        if found:
            return found[1]
    return local_host() if provider == 'claude' and _local_transcript(session) else '?'


def _cached_state(state):
    """Run `ps` at most once per reap when using the real session check."""
    if state is not session_state:
        return state
    cache = {}
    def cached(session, host, provider):
        if 'ps' not in cache and host == local_host():
            cache['ps'] = subprocess.run(['ps', '-axo', 'command'], capture_output=True, text=True).stdout
        return session_state(session, host, provider, ps_output=cache.get('ps', ''))
    return cached


def _reap(docs, state):
    """Drop leases and punch-in blocks whose owner is verifiably gone. Returns (line, session)."""
    state = _cached_state(state)
    gone = []
    for name in FILES:
        lines = docs[name]
        if lines is None:
            continue
        drop = set()
        for s, e, session in blocks(lines):
            provider = next((m[1] for l in lines[s:e] for m in [re.search(r'Provider: ([^|\n]+)', l)] if m),
                            'unknown').strip()
            if state(session, _block_host(lines[s:e], session, provider), provider) == DEAD:
                drop.update(range(s, e))
                gone.append((f'punch-in {session}', session))
        for span in items(lines):
            for index, m in leases(lines, span):
                if state(m['session'], m['host'].strip(), m['provider'].strip()) == DEAD:
                    drop.add(index)
                    gone.append((lines[span[0]][:80], m['session']))
        docs[name] = [l for i, l in enumerate(lines) if i not in drop]
    return gone


def _tracked(root, rel):
    return subprocess.run(['git', '-C', str(root), 'ls-files', '--error-unmatch', '--', rel],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def _migrate(root, docs, today):
    """Fold legacy single files into open.md, backing each up under .git first. Returns their paths."""
    migrated = []
    for rel in LEGACY:
        path = Path(root) / rel
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(f'{rel} is a symlink')
        if not path.is_file() or _tracked(root, rel):
            continue  # a committed IN_PROGRESS.md is project documentation, not this state
        text = path.read_text(encoding='utf8')
        body = text.split('\n')
        if body and body[0].startswith('# '):
            body = body[1:]
        meaningful = [l for l in body if l.strip() and l.strip() != EMPTY_LINE]
        if meaningful:
            current = docs[OPEN]
            if current is None or not [l for l in current[1:] if l.strip() and l.strip() != EMPTY_LINE]:
                docs[OPEN] = [TITLES[OPEN]] + body
            else:
                docs[OPEN] = current + ['', f'## Migrated from {rel} ({today})'] + body
        backup_dir = Path(root) / '.git'
        if backup_dir.is_dir():
            stamp = datetime.now().strftime('%Y%m%d%H%M%S')
            (backup_dir / f'in-progress-legacy-{rel.replace("/", "_")}-{stamp}.md').write_text(text, encoding='utf8')
        migrated.append((path, rel))
    return migrated


def sync_locked(root, now, reap=False, state=session_state):
    """Migrate, optionally reap, re-file and write. Caller holds `locked(root)`.
    Returns (docs, migrated rels, reaped, moves, reset)."""
    docs = {name: _load(root, name) for name in FILES}
    before = {name: list(lines) if lines is not None else None for name, lines in docs.items()}
    migrated = _migrate(root, docs, now.astimezone().date().isoformat())
    reaped = _reap(docs, state) if reap else []
    moved = _tidy(docs, now)
    reset = _reset_if_empty(docs)
    changed = [name for name in FILES if docs[name] != before[name]]
    if changed:
        ensure_ignored(root)
        # Write files that gained items before files that lost them: a crash duplicates, never loses.
        gained = {dest for _, _, dest in moved} | ({OPEN} if migrated else set())
        for name in sorted(changed, key=lambda n: n not in gained):
            if docs[name] is not None:
                _save(root, name, docs[name])
    for path, _ in migrated:
        path.unlink()
    return docs, [rel for _, rel in migrated], reaped, moved, reset


def sync(workspace, now=None, reap=False, state=session_state):
    """Migrate, optionally reap, and re-file. Returns a report with the per-file counts."""
    root = find_root(workspace)
    now = current_time(now)
    with locked(root):
        docs, migrated, reaped, moved, reset = sync_locked(root, now, reap, state)
    report = counts(root, docs)
    report.update(migrated=migrated, reaped=reaped,
                  moved=[f'{source} -> {dest}: {line[:80]}' for line, source, dest in moved], reset=reset)
    return report


def _reset_if_empty(docs):
    """With no item anywhere and no urgent pointer, open.md's history has nothing left to explain."""
    lines = docs[OPEN]
    if lines is None or any(items(docs[n] or []) for n in (OPEN, SCHEDULED, CLAIMED)):
        return False
    if any(ITEM.match(l) for l in lines) or blocks(lines) or urgent_count(lines):
        return False
    if '\n'.join(lines).rstrip('\n') + '\n' == TEMPLATE:
        return False
    docs[OPEN] = TEMPLATE.rstrip('\n').split('\n')
    return True


def counts(root, docs=None):
    docs = docs or {name: _load(root, name) for name in FILES}
    open_lines = docs[OPEN] or []
    last = next((m[1] for l in open_lines for m in [re.search(r'_Last updated: (\d{4}-\d\d-\d\d)', l)] if m), None)
    return {
        'root': str(root), 'folder': str(Path(root) / DIR), 'open_file': str(Path(root) / DIR / OPEN),
        'exists': docs[OPEN] is not None,
        'open': len(items(open_lines)), 'scheduled': len(items(docs[SCHEDULED] or [])),
        'claimed': len(items(docs[CLAIMED] or [])), 'owners': len(blocks(docs[OWNERS] or [])),
        'urgent': urgent_count(open_lines), 'last_updated': last,
    }


# ---- leases (lease.py is the CLI for these) -------------------------------------------------

def _clean(value, limit=60):
    return ' '.join(str(value or 'unknown').split()).replace('|', '/').replace('`', '')[:limit]


def claim(workspace, session, provider, match, expected, now=None, state=session_state):
    """Lease the one open or claimed item containing `match` to `session`; it moves to claimed.md.

    Raises LookupError when `match` finds no item or several, and PermissionError when another
    session holds a live (or unverifiable) lease on it. A dead owner's lease is replaced."""
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', session):
        raise ValueError('invalid session ID')
    root = find_root(workspace)
    now = current_time(now)
    with locked(root):
        docs = sync_locked(root, now)[0]
        found = [(name, s, e) for name in (OPEN, CLAIMED) for s, e in items(docs[name] or [])
                 if match in '\n'.join(docs[name][s:e])]
        if len(found) != 1:
            raise LookupError(f'{len(found)} open items contain {match!r}; need exactly 1')
        name, start, end = found[0]
        lines = docs[name]
        for _, held in leases(lines, (start, end)):
            if held['session'] != session and state(held['session'], held['host'].strip(),
                                                     held['provider'].strip()) != DEAD:
                raise PermissionError(f"held by {held['session']} ({held['provider'].strip()} on "
                                      f"{held['host'].strip()}, expected {held['expected']})")
        first = lines[start]
        indent = ITEM.match(first)['indent']
        kept = [l for l in lines[start:end] if not LEASE.match(l)]
        kept.append(f'{indent}  - Lease: {session} | {_clean(provider)} | {local_host()} | expected {expected}')
        docs[name] = lines[:start] + kept + lines[end:]
        _tidy(docs, now)
        ensure_ignored(root)
        for each in (CLAIMED, OPEN, SCHEDULED, OWNERS):
            if docs[each] is not None:
                _save(root, each, docs[each])
        return first


def finish(workspace, session, match, now=None):
    """Delete the one item `session` has claimed that contains `match`: its work is done, so it
    must not return to open.md when the lease is released. Returns the item's first line.

    Raises LookupError unless exactly one claimed item matches, and PermissionError when that
    item's lease belongs to another session."""
    root = find_root(workspace)
    now = current_time(now)
    with locked(root):
        docs = sync_locked(root, now)[0]
        lines = docs[CLAIMED] or []
        found = [(s, e) for s, e in items(lines) if match in '\n'.join(lines[s:e])]
        if len(found) != 1:
            raise LookupError(f'{len(found)} claimed items contain {match!r}; need exactly 1')
        start, end = found[0]
        owners = {m['session'] for _, m in leases(lines, (start, end))}
        if session not in owners:
            raise PermissionError(f"claimed by {', '.join(sorted(owners))}, not {session}")
        first = lines[start]
        docs[CLAIMED] = lines[:start] + lines[end:]
        _save(root, CLAIMED, docs[CLAIMED])
        return first


def release(workspace, session, now=None):
    """Remove every lease `session` holds; its items return to open.md. Returns the count."""
    root = find_root(workspace)
    now = current_time(now)
    with locked(root):
        docs = {name: _load(root, name) for name in FILES}
        dropped = 0
        for name in FILES:
            lines = docs[name]
            if lines is None:
                continue
            drop = {i for s in items(lines) for i, m in leases(lines, s) if m['session'] == session}
            dropped += len(drop)
            docs[name] = [l for i, l in enumerate(lines) if i not in drop]
        if dropped:
            _tidy(docs, now)
            for each in (OPEN, SCHEDULED, CLAIMED, OWNERS):
                if docs[each] is not None:
                    _save(root, each, docs[each])
        return dropped


def lease_status(workspace, state=session_state):
    """Every lease as (item first line, session, provider, host, expected, live|dead|unknown)."""
    root = find_root(workspace)
    rows = []
    for name in FILES:
        lines = _load(root, name) or []
        for span in items(lines):
            for _, m in leases(lines, span):
                rows.append((lines[span[0]][:80], m['session'], m['provider'].strip(), m['host'].strip(),
                             m['expected'], state(m['session'], m['host'].strip(), m['provider'].strip())))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('sync', help='migrate, re-file items, print JSON counts')
    s.add_argument('--workspace', required=True)
    s.add_argument('--reap', action='store_true', help='also drop leases and punch-ins whose owner is gone')
    p = sub.add_parser('path', help='print the folder path, after migrating')
    p.add_argument('--workspace', required=True)
    args = parser.parse_args()
    try:
        report = sync(args.workspace, reap=getattr(args, 'reap', False))
    except ValueError as error:
        print('error:', error, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.cmd == 'sync' else report['folder'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""Record the exact owner of in-progress work without replacing another session's notes."""
import argparse
import contextlib
from contextlib import closing
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import inprogress
from inprogress import exclusive_lock, primary_checkout  # noqa: F401  (re-exported for callers)


def _write(target, text):
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
    target.parent.mkdir(exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.punch-in-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf8') as out:
            out.write(text)
        os.chmod(name, mode)
        os.replace(name, target)
    finally:
        if os.path.exists(name): os.unlink(name)


def punch_in(workspace, ticket, session, model, provider, *, automatic=False, enrich_only=False):
    """Record `session` as an owner in the primary checkout's `.in-progress/owners.md`.

    Automatic punch-ins (the work-punchin hook) write only when git ignores the folder; the folder is
    added to `.git/info/exclude` first when nothing else ignores it. Returns the file, or None."""
    root = primary_checkout(workspace)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', session):
        raise ValueError('invalid session ID')
    def clean(value):
        return ' '.join(str(value or 'unknown').split()).replace('|', '/').replace('`', '')[:200]
    if automatic and not inprogress.ensure_ignored(root):
        return None
    marker = f'<!-- agent-work:{session} -->'
    end = f'<!-- /agent-work:{session} -->'
    entry = (f'{marker}\n- [ ] Ticket: {clean(ticket)} | Session: {session} | '
             f'Provider: {clean(provider)} | Model: {clean(model)}\n  - Host: {inprogress.local_host()}\n{end}')
    now = inprogress.current_time()
    with inprogress.locked(root):
        inprogress.sync_locked(root, now)  # migrate a legacy file first; a no-op otherwise
        target = inprogress._path(root, inprogress.OWNERS)
        original = target.read_text(encoding='utf8') if target.exists() else '# Owners\n'
        start = original.find(marker)
        if start >= 0:
            stop = original.find(end, start + len(marker))
            if stop < 0:
                raise ValueError('incomplete existing session marker')
            if automatic:
                # Preserve launch-time and manual metadata, except a missing model.
                if not enrich_only:
                    return target
                block = original[start:stop]
                missing_model = f'| Session: {session} | Provider: {provider} | Model: unknown\n'
                if missing_model not in block:
                    return target
                updated = original[:start] + block.replace(
                    missing_model, missing_model.removesuffix('unknown\n') + clean(model) + '\n', 1
                ) + original[stop:]
            else:
                updated = original[:start] + entry + original[stop + len(end):]
        elif enrich_only:
            return target
        else:
            updated = original.rstrip() + '\n\n' + entry + '\n'
        if updated != original:
            _write(target, updated)
    return target


def release(workspace, session):
    """Remove one finished session's punch-in block from the primary checkout.

    Other sessions' blocks and handoff notes stay. Returns True when a block was removed."""
    root = primary_checkout(workspace)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', session):
        raise ValueError('invalid session ID')
    # owners.md is the home; open.md and the legacy files may still hold one mid-migration.
    folder = root / inprogress.DIR
    candidates = [folder / inprogress.OWNERS, folder / inprogress.OPEN] + [root / rel for rel in inprogress.LEGACY]
    marker = f'<!-- agent-work:{session} -->'
    end = f'<!-- /agent-work:{session} -->'
    removed = False
    with inprogress.locked(root):
        for target in candidates:
            if target.is_symlink() or not target.is_file():
                continue
            original = target.read_text(encoding='utf8')
            start = original.find(marker)
            if start < 0:
                continue
            stop = original.find(end, start + len(marker))
            if stop < 0:
                raise ValueError('incomplete existing session marker')
            updated = original[:start].rstrip() + '\n' + original[stop + len(end):].lstrip('\n')
            if not updated.endswith('\n'):
                updated += '\n'
            if target.name == inprogress.OWNERS and not inprogress.blocks(updated.split('\n')):
                target.unlink()
            else:
                _write(target, updated)
            removed = True
    return removed


def sweep(code_dir, queue):
    """Release punch-in blocks whose session belongs to a work item that reached `done`.

    `code_dir` holds each repo's primary checkout; `queue` is the work-queue SQLite file, opened
    read-only. Returns the (repo, session) pairs it released."""
    released = []
    if not code_dir or not Path(queue).exists():
        return released
    with closing(sqlite3.connect(f'file:{queue}?mode=ro', uri=True, timeout=5)) as con:
        rows = con.execute('select w.repo, s.binding from sessions s join work w on w.id = s.work_id '
                           "where w.state = 'done'").fetchall()
    for repo, binding in rows:
        try:
            session = json.loads(binding).get('session_id')
            checkout = Path(code_dir) / repo
            if not isinstance(session, str) or not session or not checkout.is_dir():
                continue
            if release(checkout, session):
                released.append((repo, session))
        except (ValueError, OSError, TypeError, AttributeError):
            continue  # one unreadable row or checkout must not stop the batch
    for repo, session in released:
        print(f'released {session} in {repo}')
    return released


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd')
    p.add_argument('--workspace')
    p.add_argument('--ticket', default='none')
    p.add_argument('--session')
    p.add_argument('--model')
    p.add_argument('--provider')
    r = sub.add_parser('release')
    r.add_argument('--workspace', required=True)
    r.add_argument('--session', required=True)
    s = sub.add_parser('sweep')
    s.add_argument('--code-dir', required=True)
    s.add_argument('--queue', required=True)
    a = p.parse_args()
    if a.cmd == 'release':
        print(release(a.workspace, a.session))
    elif a.cmd == 'sweep':
        sweep(a.code_dir, a.queue)
    else:
        if not (a.workspace and a.session and a.model and a.provider):
            p.error('--workspace, --session, --model and --provider are required')
        print(punch_in(a.workspace, a.ticket, a.session, a.model, a.provider))


if __name__ == '__main__':
    main()

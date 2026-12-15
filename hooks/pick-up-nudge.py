#!/usr/bin/env python3
"""SessionStart hook: keep the repo's `.in-progress/` folder tidy and run the weekly sweep.

The folder lives in the primary checkout (sessions usually run in linked worktrees). Before
counting, it syncs the folder (automations/advance-roadmap/lib/inprogress.py): migrates a legacy
`IN_PROGRESS.md`, drops leases and punch-ins whose owner is verifiably gone, leases items whose
`Owner` anchor names a live local session to that session, promotes scheduled
items whose `[not before …]` time has passed, and moves claimed items whose lease is gone back to
open.md. Only open.md counts, so scheduled, claimed and owner records never trigger anything.

Once nothing is left in any list, open.md is reset to the empty template. When open items exist
but open.md's `_Last updated:` date is outside the current ISO week, it asks for a background
`/pick-up sweep`. It never offers /pick-up: the statusline shows the open count. PICK_UP_NUDGE_TODAY (YYYY-MM-DD) fixes the
clock for tests.
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'automations/advance-roadmap/lib'))
import inprogress  # noqa: E402


def emit(text):
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': text}}, indent=2))


def main():
    if os.environ.get('PICK_UP_NUDGE_TODAY'):
        os.environ['IN_PROGRESS_NOW'] = os.environ['PICK_UP_NUDGE_TODAY']
    try:
        root = inprogress.find_root(os.getcwd())
        if not (root / inprogress.DIR).exists() and not any((root / rel).exists() for rel in inprogress.LEGACY):
            return
        report = inprogress.sync(root, reap=True)
    except (OSError, ValueError):
        return
    rel = f'{inprogress.DIR}/{inprogress.OPEN}'
    notes = []
    if report['migrated']:
        notes.append(f"Moved {', '.join(f'`{m}`' for m in report['migrated'])} into `{inprogress.DIR}/` "
                     '(open.md, scheduled.md, claimed.md, owners.md); the old file is backed up under `.git/`.')
    if report['adopted']:
        n = len(report['adopted'])
        notes.append(f"Leased {n} `{inprogress.DIR}/` item{'' if n == 1 else 's'} to the live session{'' if n == 1 else 's'} "
                     'named as owner, so no other session picks them up.')
    if report['reset']:
        notes.append(f'Reset `{rel}` to the empty template -- every item was already resolved, so the stale '
                     'close-out log was cleared too.')
    count = report['open']
    if not count:
        if notes:
            emit(' '.join(notes))
        return
    # Jake, 2026-12-14: agents raised /pick-up on nearly every turn. The open count now lives in the
    # statusline (statusline/awesome-statusline.sh), so a reconciled repo gets no offer at all.
    today = inprogress.current_time().astimezone().date()
    last = report['last_updated']
    this_week = today.isocalendar()[:2]
    if last is not None and date.fromisoformat(last).isocalendar()[:2] == this_week:
        if notes:
            emit(' '.join(notes))
        return
    items = f"{count} open item{'' if count == 1 else 's'}"
    message = (f"`{rel}` has {items} and hasn't been reconciled this week (last: {last or 'never'}). Run the "
               'weekly sweep without blocking the user: launch one background Agent (subagent_type "fork") '
               f"whose prompt is to invoke the `pick-up` skill with args `sweep` for {report['root']}, then carry "
               "on with the user's request. When it reports back, relay what it removed (each item with its "
               "evidence) in one line. Don't offer /pick-up, and don't read the file or act on its items yourself.")
    emit(' '.join(notes + [message]))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""SessionStart hook: offer /pick-up when the repo's `.in-progress/open.md` has open items.

The folder lives in the primary checkout (sessions usually run in linked worktrees). Before
counting, it syncs the folder (automations/advance-roadmap/lib/inprogress.py): migrates a legacy
`IN_PROGRESS.md`, drops leases and punch-ins whose owner is verifiably gone, promotes scheduled
items whose `[not before …]` time has passed, and moves claimed items whose lease is gone back to
open.md. Only open.md counts, so scheduled, claimed and owner records never trigger anything.

Once nothing is left in any list, open.md is reset to the empty template. When open items exist
but open.md's `_Last updated:` date is outside the current ISO week, it asks for a background
`/pick-up sweep` instead of just offering /pick-up. PICK_UP_NUDGE_TODAY (YYYY-MM-DD) fixes the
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
    if report['reset']:
        notes.append(f'Reset `{rel}` to the empty template -- every item was already resolved, so the stale '
                     'close-out log was cleared too.')
    count = report['open']
    if not count:
        if notes:
            emit(' '.join(notes))
        return
    items = f"{count} open item{'' if count == 1 else 's'}"
    # Jake, 2026-12-11: a bare `go` (do all of Next) once started /pick-up because the offer sat in Next.
    NO_GO = (' Make the offer one line in Notes, never a Next item or a recommended Decisions option: `go`, '
             '`next` or a number must never start /pick-up. Run it only when the user types `/pick-up`.')
    today = inprogress.current_time().astimezone().date()
    last = report['last_updated']
    this_week = today.isocalendar()[:2]
    if last is None or date.fromisoformat(last).isocalendar()[:2] != this_week:
        message = (f"`{rel}` has {items} and hasn't been reconciled this week (last: {last or 'never'}). Run the "
                   'weekly sweep without blocking the user: launch one background Agent (subagent_type "fork") '
                   f"whose prompt is to invoke the `pick-up` skill with args `sweep` for {report['root']}, then carry "
                   'on with the user\'s request. When it reports back, relay its result (each removed item with its '
                   "evidence, and how many are still open) and offer `/pick-up` for what's left. Don't read the "
                   'file or act on its items yourself.' + NO_GO)
    else:
        message = (f'This repo has unresolved work recorded in `{rel}` ({items}). Mention this to the user and '
                   "offer to run `/pick-up` to resume it -- don't read the file or act on its items yourself; "
                   '/pick-up owns that flow (verification against current state, then each open item put to the '
                   'user as a decision).' + NO_GO)
    emit(' '.join(notes + [message]))


if __name__ == '__main__':
    main()

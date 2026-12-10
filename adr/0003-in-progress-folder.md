# ADR 0003: One `.in-progress/` folder per repository, one file per list

- **Status:** Accepted; implemented and rolled out on jake1 and jake2
- **Decision date:** 2026-12-10

## Context

Sessions hand unfinished work to later sessions through a per-repository note that close-out and wrapup-repos write and `/pick-up` reads back. It was one Markdown file, `.claude/IN_PROGRESS.md` or a root `IN_PROGRESS.md`, holding four kinds of record:

- actionable items and the context prose around them;
- deferred items tagged `[not before YYYY-MM-DD]`;
- items leased by a live session (an indented `- Lease:` sub-bullet);
- punch-in ownership blocks (`<!-- agent-work:<session> -->`), which every provider's edit hook writes.

Several problems had piled up by December 2026:

- **Unclear what counted as open.** Telling the kinds apart was the reader's job. Only `lease.py` skipped punch-in blocks. The pick-up-nudge hook counted them as open, so ai-tools reported 8 open items when 6 were ownership records, and internal-tools reported 16 when 12 were.
- **Hidden items still surfaced.** `/pick-up` was told in prose to hide deferred and leased items, but it still read them, and it listed them in its Notes.
- **No time of day.** Deferral could name a date but not a time.
- **Notes split across two files.** Three repos had both `.claude/IN_PROGRESS.md` and a root `IN_PROGRESS.md`. Every reader preferred `.claude/`, so the root notes were invisible.
- **Claude-specific location.** The file lived under `.claude/`, but Codex and Cursor sessions read and write it too.

## Decision

Each primary checkout keeps a gitignored `.in-progress/` folder. It holds one file per list, so the file an item sits in states what kind of item it is:

| File | Holds |
|---|---|
| `open.md` | Actionable items, context prose, close-out history. The only file `/pick-up` and the nudge read. |
| `scheduled.md` | Items tagged `[not before YYYY-MM-DD]` (local date) or `[not before YYYY-MM-DDTHH:MMZ]` (UTC) whose time hasn't come. |
| `claimed.md` | Leased items. |
| `owners.md` | Punch-in blocks, now with a `- Host:` line. |

`automations/advance-roadmap/lib/inprogress.py` owns the format. `lease.py`, `punchin.py` and the `pick-up-nudge` hook delegate to it.

Its `sync` command does four things:
- migrates the legacy single files into the folder, backing each one up under `.git/`;
- optionally reaps leases and punch-ins whose owner is verifiably gone;
- moves every item to the file its tag and lease call for, keeping its `## Section` heading;
- adds `/.in-progress/` to `.git/info/exclude` when nothing else ignores it.

The Zen tag for these items becomes `[in-progress]`.

## Alternatives considered

- **Keep one file and filter by tag.** This was the existing design with a shared parser added. It was rejected because the reader still sees every hidden item, so "ignore it" stays a prose rule a model can break. With separate files, the boundary between files does the filtering.
- **A root `IN_PROGRESS.md`.** It would sit next to `AGENTS.md` as a convention any coding tool can find. It was rejected once the lists were split: four files don't belong at the repo root.
- **`.local/in-progress/`.** No coding tool uses `.local/`, and a nested path adds nothing over a self-describing folder name.
- **Other names.** `.carryover/`, `.loose-ends/`, `.wip/`, `.baton/` and `.agenda/` were considered. Jake kept the established name, in folder form.
- **Index files that point at items in `open.md`, instead of moving them.** Rejected because the separation would then exist only in references, and a reader would still need a filter.

## Consequences

- **Items move between files.** Claiming moves an item to `claimed.md`. Releasing the lease, or reaping a dead owner, moves it back. A scheduled item returns to `open.md` when its time passes. Moves run under the existing per-checkout punch-in lock and write the destination file before the source, so a crash can leave a duplicate but never loses an item.
- **Finished claimed items need an explicit command.** Close-out edits only `open.md`, and releasing a lease brings an item back to open, so a finished item has to be deleted with `lease.py finish`. Skipping it brings finished work back as open.
- **Migration is lazy.** Each repo converts the first time anything touches its state on a machine running the new code: the nudge at session start, a punch-in on the first edit, or any skill that syncs. Dashboards and reap guards keep reading the legacy paths until then. jake1 and jake2 were migrated by hand on 2026-12-10.
- **Older punch-in blocks may never be reaped.** A block written before this change has no host. It is reaped only when a local Claude transcript proves it ran on this machine, so a Dropbox-synced checkout never loses another laptop's live entry. Blocks that can't be proven local stay in `owners.md`. They are harmless, since `owners.md` is never surfaced.
- **Ignore rules.** The global git excludes in dotfiles add `.in-progress/`. On other machines, the automatic `.git/info/exclude` entry covers any repo without a commit, which includes work repos with an explicit-commit policy.

## References

- `automations/advance-roadmap/lib/inprogress.py`, `lease.py`, `punchin.py`
- `hooks/pick-up-nudge.py` and the README section "pick-up-nudge.sh"
- Skills: `pick-up`, `close-out`, `wrapup-repos`, `unblock-roadmap`, `self-destruct`
- `instructions/development/shared.md`, section "Work ownership"

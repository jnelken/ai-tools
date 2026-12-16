---
name: pick-up
description: >-
  Resume where a previous session left off: read this repo's .in-progress/open.md, running plan docs
  and recent harness plans, verify them, present each still-open item as a lettered decision in the Zen
  reply format, reconcile open.md, and compact the session before starting work. Offers to copy
  recent harness plans into the repo. `sweep` runs unattended: removes only items with hard evidence
  they are done or tracked and starts no work (the weekly pick-up-nudge sweep).
---

# pick-up

The other end of [[close-out]]. Close-out writes what still needs a human into
`.in-progress/open.md`; pick-up reads it back in a fresh session, checks it against
the repo's current state, and puts every open item in front of the user as a decision
before anything runs.

Its only automatic writes are reconciling `open.md` (step 5), and only after the user has
answered, and the mechanical `sync --reap` in step 2, which also leases items a live session owns.
It touches no other state before that. Copy a harness
plan into the repo only if the user accepts the offer in step 2.

**Invoked with `sweep`?** Jump to [Sweep mode](#sweep-mode-pick-up-sweep). It skips the
decisions and the compact because it only reconciles the file and never resumes work.

## 1. Stay out of plan mode; answer in the Zen format

Do not call `EnterPlanMode` and do not build a plan or a table. This skill reuses the Zen
reply format instead (the output style's **Notes / Verdict / Next / Decisions** layout and
its rules for reading the user's reply: `go`, `next`, numbers, letters, `B?`, `Drop it`).
If the Zen output style is not active in this session, follow that layout anyway.

The guard that plan mode used to give still holds, by construction: steps 2–4 are read-only,
and every open item reaches the user as a decision, not as something already underway. A
picked-up item is often mid-flight work with a live blast radius; the user approves the
resumption, not this skill.

## 2. Read open.md and running plan docs

The repo's `.in-progress/` folder lives only in the **primary checkout** (gitignored, never in a
linked worktree), and it files each item by state, one file per list:

| File | Holds | Pick-up |
|---|---|---|
| `open.md` | actionable items, the context prose, close-out history | reads and reconciles it |
| `scheduled.md` | items tagged `[not before …]` whose time hasn't come (new items are scheduled by default, so an empty `open.md` is normal; any item you add here gets a time too) | ignores it |
| `claimed.md` | items a session has leased (`- Lease:` sub-bullet) | ignores it |
| `owners.md` | punch-in ownership records | ignores it |

Sync first, from wherever the session is (a worktree is fine; do not `cd` to the primary checkout):

```bash
python3 ~/.ai-tools/automations/advance-roadmap/lib/inprogress.py sync --workspace "$PWD" --reap
```

It migrates a legacy `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` into the folder, drops
leases and punch-ins whose owner is verifiably no longer running, leases each item whose `Owner`
anchor names a live local session to that session (listed in the JSON's `adopted`), moves scheduled
items whose time has passed and claimed items whose lease is gone back to `open.md`, and prints JSON
with the paths and per-file counts. Then read `open_file` from that JSON by absolute path; everything else
(plan docs, `git log` verification, the work itself) stays in the current workspace.

**Read only `open.md`.** Never open `scheduled.md`, `claimed.md` or `owners.md`, and never
mention, verify or edit their items: a scheduled item's action was designated for later, and a
claimed item belongs to a live session. They reach `open.md` on their own once the time passes or
the lease ends. Their counts in the JSON are not items to report.

If `open.md` is missing or has no open items, check for running plan docs before stopping. Do not
reconstruct a to-do list from `git log` either. If neither source has open items, say so plainly
and offer to survey the repo instead, and let the user decide.

Then collect the running plan threads this machine can act on:

```bash
python3 ~/.ai-tools/skills/pick-up/scripts/plan_threads.py --workspace "$PWD"
```

It lists the unchecked `- [ ]` items under `## Open threads` in the repo's top-level
`docs/plans/*.md` (never `archive/`), the root checkout's gitignored `.in-progress/plans/*.md` and in top-level `~/.claude/plans/*.md` files modified in
the last 7 days, each with its plan path and line. In ai-tools and dotfiles only (the repos
checked out on both work and personal machines), it leaves out plans and threads scoped to
other machines: a `**Machines:**` line in a plan's preamble, or a `[work]`, `[personal]` or
`[on <host>]` tag on a thread (see `instructions/reference/plan-files.md`; ADR 0005). Plan docs
are committed, so a scoped thread still surfaces on a machine that can act on it.

**Its `threads` list is the complete set of plan threads.** Read a listed plan for context, but
never mention, verify or edit a plan or thread the script left out, the same rule as
`scheduled.md`. Present the listed threads beside the `open.md` items, each with its plan path.
If `open.md` has no items, these plan threads still form a valid pickup list. Keep the plan docs
as their own source of truth; reconcile them when an item is answered or moved, rather than
copying them into `open.md`.

For each harness plan in the list, offer to copy it into the target repo so it survives outside
the harness: `.in-progress/plans/` in a Concentro repo, `docs/plans/` in a personal one. If accepted, make that copy the first action after the user's
reply, before resuming work.

Both [[close-out]] and [[wrapup-repos]] write `open.md`. Items under `## Ticket candidates`
are work to *file* in Linear, not to execute — offer to file them rather than planning
their implementation. `## Code state notes` are context about the tree, not tasks.

Read all of `open.md`, including its context section — not just the checkboxes. Then
**follow every pointer it makes**: a named commit, a source file's header comment, a
`CLAUDE.md` gotcha list. Those pointers exist because the previous session paid for
that knowledge; a plan that skips them replans a solved problem, and in repos with
hard-won DOM/API quirks it re-walks a dead end the file explicitly warns about.

## 3. Verify each open item against current state

`open.md` is a snapshot from a previous session and items go stale — someone may
have finished, abandoned, or invalidated one since it was written. For each unchecked
`open.md` item and collected plan thread, confirm cheaply that it's still real: does the
file it names still exist, does `git log` since the handoff's `_Last updated:_` date
already contain the work, is the stated blocker still a blocker. Plan threads remain in
their source docs; step 5 reconciles only `open.md`. When approved work answers or
moves a plan thread, update that thread in its source doc with the answer or destination.

Classify every item as **still open**, **already done**, or **stale/invalid**, with the
evidence for anything not still open. Don't silently drop an item — an item you
believe is done is a claim the user gets to see and correct.

**Items a live session owns are already leased** (Jake, 2026-12-14/15). Step 2's `sync --reap` leases
each item whose `Owner` anchor (`Owner: <session id>` or ``Owner: `<session name>` ``, in the item or its
section's prose) names exactly one live local session, so it never reaches `open.md`. Name each entry of
the JSON's `adopted` list in one Notes line ("Leased to <id>: <item>"). Don't judge ownership from other
wording or lease anything by hand here: an item that mentions a session any other way, or names one on
another machine, is a normal pick-up item.

Note the exact edits this implies for the file, but don't make them yet — a verdict the
user is about to correct must not already be on disk. Step 5 applies them once the user
has answered.

## 4. Present the items in the Zen format

One reply, in the Zen layout and order, with no table and no plan:

- **Notes**: context from the file and the pointers you followed that the user needs to
  judge the items (a gotcha, a warning the previous session left). Terse bullets. Nothing
  from `scheduled.md`, `claimed.md` or `owners.md` appears anywhere in the reply.
- **Verdict**: one or two sentences: how many items are open, how many you believe are
  done or stale.
- **Next**: the work that needs no decision, one numbered line each:
  - each removal step 5 will make, with its evidence ("Remove X from `open.md`:
    landed in a1b2c3d"; "Remove Y: CON-1234 is Done"). Leaving a number out of the user's
    reply is their one chance to say "no, that isn't done" before a wrong verdict is
    applied;
  - the offer to copy a recent harness plan into the repo (`.in-progress/plans/` in Concentro repos, `docs/plans/` in personal ones);
  - `## Ticket candidates` items as "File X in Linear" (never plan their implementation).
- **Decisions**: **first, a defer offer**, then **every still-open item, each as its own decision**,
  tagged `[in-progress]` for `open.md` items and with the source path for plan threads. Use the
  Zen option rules: letters continue across the conversation, one option `(recommended)`,
  last option exactly `Drop it`. The first option names the concrete first action ("Yes:
  Claude re-runs the migration check on stage"), not a category of action.
  **Sort the items by inferred urgency, most urgent first** (Jake, 2026-12-14). Infer it from
  what the evidence shows: a blocked teammate or open PR, a deadline, a live or prod
  problem, a time-boxed window closing, a dependency others wait on, and the file's own
  "Next step" section, which is the previous session's judgment about what comes first.
  Items with no clock on them sort last. Say nothing about the scoring beyond the order.
  **The defer offer is the first decision**, ahead of the resume decisions: "Defer some of
  these?", listing the least urgent items (those nothing is waiting on) each with the
  `[not before …]` time you chose per the shared scheduling rule (a UTC time from `date -u`,
  even if only 30 minutes out). Options: **Yes: defer these to the times shown**
  `(recommended)`, **Yes: defer only the numbers Jake names**, and `Drop it` (defer nothing).
  Skip the offer only when every open item is urgent. Deferred items still appear, tagged
  "(defer proposed)", in the resume decisions below, so the completion criterion holds; a
  Yes to the defer offer overrides their resume answer. Flag anything with real-world side effects
  (live account mutations, prod changes, outbound messages) in the option that causes it.
  Items the file left to the human (`## Decisions needed`) are decisions here too, with the
  options the file names; never pick one for them.

`Drop it` on an `[in-progress]` item deletes its entry in step 5, as the Zen rules say.

**Fold four or more open items into one decision** (Jake, 2026-12-14, session audit SA-09). With
three or fewer still-open items, use the per-item decisions above. With four or more, put all of them
in a single decision instead: a numbered list under one question ("Resume these N open items?"), each
line tagged and ordered as above with its first action, then three options: **Yes: resume all**
`(recommended)`, **Yes: resume only the numbers Jake names** (`1 3` after the letter), and `Drop it`
(drop the whole set). A number list after `Drop it` (`Drop 2 4`) deletes only those entries and
resumes the rest. Items the file left to the human (`## Decisions needed`) are never folded: each
keeps its own decision with the file's options. The completion criterion still holds, since every
item stays on the numbered list.

Completion criterion: every unchecked `open.md` item and every collected repo or recent harness
plan thread appears in the reply — as a decision, as a Next removal with evidence, or in
Notes as "no longer applies" with evidence. An item that exists in either source and nowhere
in the reply is the failure mode this skill exists to prevent.

## 5. Reconcile open.md

When the user replies, first copy any accepted recent harness plan into the repo (`.in-progress/plans/` in Concentro repos, `docs/plans/` in personal ones). Do
this even if no handoff reconciliation is needed. Apply only the Next numbers they
selected (`go` selects all) and delete the entries they `Drop it`-ed.

If step 3 found nothing stale and the user deferred nothing, skip this — rewriting a file that was already accurate is
churn, and it costs the `_Last updated:_` date its meaning.

Otherwise, edit `open.md` **before starting the work**, with targeted edits to the lines that
change, never a whole-file rewrite.
A session that dies mid-task should still leave the file more accurate than it found it,
and that only holds if the reconciliation is the first thing that lands. Apply the
verdicts the user approved, not the ones you arrived at — if they corrected one, theirs
is the one that goes in the file.

- **Remove** items verified done. The evidence (`landed in a1b2c3d`) goes in the plan
  and the chat, not into the file as a `- [x]` row — the file holds live, untracked work
  only, and checked rows are noise the next reader has to skip past. Same for items the
  user confirmed as stale or invalid: delete them, and state why in the chat.
- **Remove** items that are now tracked in Linear or as an open PR — the ticket/PR is the
  durable copy. Keep at most a one-line `CON-1234 — <why it can't wait>` pointer, and
  only when the item is urgent or high-priority.
- Rewrite prose that a verdict falsified. A context section asserting something that is
  no longer true is worse than a stale checkbox, because nothing signals it as stale —
  if the file says "we decided not to build X" and X shipped, that sentence has to go.
  Keep the context to a few orienting sentences; investigation detail belongs in tickets.
- **Defer** items the user accepted deferring: prefix the line with the proposed `[not before …]`
  tag (`- [ ] [not before 2026-12-14T21:30Z] …`) as a targeted edit, then `sync` files it in
  `scheduled.md`. Do this even when nothing was stale, and never claim or start a deferred item.
- Leave still-open, untracked items, and the reasoning behind them, exactly as they are.
- Update `_Last updated:_`, and append a `_Picked up:_` line with the date and session id
  so the provenance of the edit is visible next to close-out's own record.
- **If nothing open remains, let sync reset it.** After the edits, run the step 2 `sync` again
  (without `--reap`). When no item is left in `open.md`, `scheduled.md` or `claimed.md` and no
  urgent tracked pointer survives, it replaces `open.md` with the empty template — no context
  line, no `_Last updated:_`, no `## Close-out sessions` history. Never write that reset by hand:
  only sync sees the files this skill doesn't read.

**Claim what the user chose to resume.** Whether or not the file needed edits, lease each item the
user picked before starting it, so a parallel session doesn't duplicate the work. Claiming moves
the item into `claimed.md`, out of every other session's pick-up:

```bash
python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py claim --workspace "$PWD" --session "$CLAUDE_CODE_SESSION_ID" --provider claude \
  --match '<text unique to the item>'
```

Exit 3 means another live session took it meanwhile: stop and tell the user. Exit 2 means the text
matched no item or several; refine it. When an item's work is done, delete it with `lease.py finish --workspace "$PWD" --session
"$CLAUDE_CODE_SESSION_ID" --match '<text>'`; editing `open.md` can't remove it, because it now lives in
`claimed.md`. Leave the lease on unfinished items when the session ends; its close-out or
self-destruct releases them, which moves them back to `open.md`.

What this skill owns is reconciling the file with reality; [[close-out]] still owns
adding new open items and decisions at the end of a session.

## 6. Compact, then start the work

The survey (the file, every followed pointer, the verification output) has done its job
once the user has answered, and it is most of this session's context. Run `/compact`
before the work instead of carrying it along, with a focus that keeps only what the work
needs: the items the user chose to resume, their first actions, the pointers and gotchas
that apply to them, and the decisions already made.

`/compact` is a built-in command, not a tool or skill, so the model cannot call it. After
step 5 lands, end the turn with the exact line for Jake to run — `/compact Keep: <chosen
items, first actions, pointers/gotchas, settled decisions>` — then start the work when the
session continues. If the user answered `Drop it` to every item, or no item was chosen to
resume (including an `open.md` with no open items), skip this step: there is no work to protect context for.

## Sweep mode (`/pick-up sweep`)

The weekly, unattended version of this skill. The `pick-up-nudge` SessionStart hook asks for it
(in a background agent) when a repo's `open.md` has open items and its `_Last updated:_` date
isn't in the current ISO week. The job is to keep `open.md` honest, not to resume work, so:

- **No decisions, no approval, no compact, no work.** Skip steps 1, 4 and 6. Never start, edit,
  or run any item; the only writes are step 2's `sync --reap` and edits to `open.md`.
  Never claim a lease yourself; the leases `sync --reap` makes for owned items are expected.
- **Steps 2–3 as normal**, following pointers only as far as verification needs. As in step 2,
  `scheduled.md`, `claimed.md` and `owners.md` are out of scope, whatever the evidence.
- **Delete only on hard evidence.** An item goes when it's verifiably done, such as:
  - a commit on the default branch that does the work;
  - a Linear ticket in a completed or canceled state;
  - the named branch, worktree, or file is gone *and* the work landed.

  It also goes when it's now tracked by a ticket or an open PR (close-out's filter, including its
  urgent-pointer exception). Anything that takes judgment stays exactly as written. That includes
  every `## Decisions needed` item, unless the evidence shows the decision was made and acted on,
  because only the human resolves a decision. Leave `## Ticket candidates` for close-out to file.
- **Plan threads are report-only.** Take them from step 2's `plan_threads.py` list (repo plans
  and recent harness plans, minus those scoped to other machines). Flag only threads with hard
  evidence that they are done or tracked (for example, a merged commit or linked ticket/open PR);
  include the evidence. Do not edit or remove plan threads, do not flag items based on inference,
  and do not offer or copy harness plans in this unattended mode.
- **Write per step 5**, with one difference: set `_Last updated: <date +%F> (pick-up sweep)_` and
  append `- <date> — $CLAUDE_CODE_SESSION_ID (pick-up sweep)` to `## Close-out sessions` **even
  when nothing was removed**. That date is how the hook knows this week's sweep ran. Then run
  `sync` once more, which applies step 5's reset when nothing is left anywhere.
- **Report every deletion with its evidence** in the final message ("removed 2: X (landed in
  a1b2c3d), Y (CON-1234 Done); leased 1 to its owner; 3 still open"), plus each `adopted` entry. The file is gitignored, so that message is the only
  record of what was dropped.

## Notes

- Multiple repos can each carry their own `.in-progress/`. This skill reads the current
  repo's. If the user wants a cross-repo sweep, ask which repos rather than guessing.
- The folder is gitignored local session state. Step 5 edits `open.md` on disk and nothing more —
  never `git add` it, and never commit a change to it as part of picking up.
- Step 5 only ever *reconciles*: it records what is already true. It never marks an item
  done because the plan intends to do it, and never adds items — that's close-out's job.
  If picking up reveals new work, it belongs in the reply's decisions, not appended to the file.

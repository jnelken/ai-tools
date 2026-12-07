---
name: pick-up
description: >-
  Resume where a previous session left off: read this repo's IN_PROGRESS.md, running plan docs and
  recent harness plans, verify them, present each still-open item as a lettered decision in the Zen
  reply format, reconcile IN_PROGRESS.md, and compact the session before starting work. Offers to copy
  recent harness plans into the repo. `sweep` runs unattended: removes only items with hard evidence
  they are done or tracked and starts no work (the weekly pick-up-nudge sweep).
---

# pick-up

The other end of [[close-out]]. Close-out writes what still needs a human into
`.claude/IN_PROGRESS.md`; pick-up reads it back in a fresh session, checks it against
the repo's current state, and puts every open item in front of the user as a decision
before anything runs.

Its only automatic writes are reconciling the handoff file (step 5), and only after the user has
answered, and reaping a lease whose owner is verifiably gone (step 2), which is mechanical. It touches
no other state before that. Copy a harness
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

## 2. Read the handoff file and running plan docs

Resolve the **primary checkout** first. The handoff file is gitignored and lives only there, never in
a linked worktree, and Jake does not run sessions from the primary checkout, so pick-up normally
starts in a worktree that has no copy. Do not `cd` there and do not ask for a session there:

```bash
ROOT=$(cd "$(git rev-parse --git-common-dir)/.." && pwd -P)   # primary checkout, from any worktree
```

Read and reconcile the file at `$ROOT` by absolute path; everything else (plan docs, `git log`
verification, the work itself) stays in the current workspace.

Look in this order under `$ROOT`, take the first that exists:

1. `$ROOT/.claude/IN_PROGRESS.md` — close-out's convention, the normal case.
2. `$ROOT/IN_PROGRESS.md` at the repo root.

If neither exists, check for running plan docs before stopping. Do not reconstruct a to-do
list from `git log` either. If neither source has open items, say so plainly and offer to
survey the repo instead, and let the user decide.

Also inspect `docs/plans/*.md` (top-level Markdown files only; exclude `archive/`). Read each
file's `## Open threads` section and collect its unchecked `- [ ]` items. Present these beside
the `IN_PROGRESS.md` items in the interactive plan, with the source plan path for each. If
there is no `IN_PROGRESS.md`, these plan threads still form a valid pickup list. Keep the plan
docs as their own source of truth; reconcile them when an item is answered or moved, rather
than copying them into `IN_PROGRESS.md`.

Also inspect top-level `~/.claude/plans/*.md` files whose modification time is within the last
7 days. Read their `## Open threads` sections and collect unchecked `- [ ]` items alongside
the repo items, with each source path. Offer in the plan to copy a relevant harness plan into
the target repo's `docs/plans/` so it survives outside the harness. If accepted, make that
copy the first action after the user's reply, before resuming work. Do not include older
harness plan files.

Both [[close-out]] and [[wrapup-repos]] write this file. Items under `## Ticket candidates`
are work to *file* in Linear, not to execute — offer to file them rather than planning
their implementation. `## Code state notes` are context about the tree, not tasks.

**Deferred items.** An unchecked item may carry a `[not before YYYY-MM-DD]` tag right after
its `- [ ]` (close-out writes it for work whose action is scheduled for later: a soak week
before retiring old keys, a ticket due date). Get today from `date +%F`. A tag dated **after**
today makes the item *deferred*: set it aside before step 3. Do not verify it, follow its
pointers, or present it as a decision, because its action was designated for later and the
survey is the wrong time to reopen it. An item whose date is today or earlier, an untagged item
and an item with a malformed date are all ordinary open items. Indented sub-bullets belong to
their parent item. Deferred items stay in the file untouched and count as open, so they block
the empty-template reset.

Read the whole file, including its context section — not just the checkboxes. Then
**follow every pointer it makes**: a named commit, a source file's header comment, a
`CLAUDE.md` gotcha list. Those pointers exist because the previous session paid for
that knowledge; a plan that skips them replans a solved problem, and in repos with
hard-won DOM/API quirks it re-walks a dead end the file explicitly warns about.

**Leases.** An open item may carry an indented sub-bullet
`- Lease: <session> | <provider> | <host> | expected <UTC>`: a live session is working it. The
expected time is a hint, never an expiry; only three things remove a lease: the owning session's
[[close-out]] or [[self-destruct]], the reap below, or the user telling you to take the item over.
Never remove one because it looks old.

```bash
python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py reap --workspace "$ROOT"     # drops leases whose owner is verifiably not running on this machine
python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py status --workspace "$ROOT"   # what is left: <item> | <session> | <provider> | <host> | <expected> | live|unknown
```

`live` and `unknown` (another host, or a provider with no local session record) both mean held. A
held item is not verified and not a decision: step 4 names it in Notes and nothing more. If the user
says to take it over, give them the owner's session link first (`/find`), then delete only that
lease line and resume.

## 3. Verify each open item against current state

The handoff file is a snapshot from a previous session and items go stale — someone may
have finished, abandoned, or invalidated one since it was written. For each unchecked
handoff item (deferred ones excepted) and collected plan thread, confirm cheaply that it's still real: does the
file it names still exist, does `git log` since the handoff's `_Last updated:_` date
already contain the work, is the stated blocker still a blocker. Plan threads remain in
their source docs; step 5 reconciles only the handoff file. When approved work answers or
moves a plan thread, update that thread in its source doc with the answer or destination.

Classify every item as **still open**, **already done**, or **stale/invalid**, with the
evidence for anything not still open. Don't silently drop an item — an item you
believe is done is a claim the user gets to see and correct.

Note the exact edits this implies for the file, but don't make them yet — a verdict the
user is about to correct must not already be on disk. Step 5 applies them once the user
has answered.

## 4. Present the items in the Zen format

One reply, in the Zen layout and order, with no table and no plan:

- **Notes**: context from the file and the pointers you followed that the user needs to
  judge the items (a gotcha, a warning the previous session left). Terse bullets. Add one
  bullet for deferred items, as a single line naming each with its date ("Deferred, not
  shown: Anthropic key retire pass until 2026-11-23"). That line is the only place they appear. Add
  one line per held item ("Held, not shown: X by <session> (<provider>, <host>), expected <time>").
- **Verdict**: one or two sentences: how many items are open, how many you believe are
  done or stale.
- **Next**: the work that needs no decision, one numbered line each:
  - each removal step 5 will make, with its evidence ("Remove X from `IN_PROGRESS.md`:
    landed in a1b2c3d"; "Remove Y: CON-1234 is Done"). Leaving a number out of the user's
    reply is their one chance to say "no, that isn't done" before a wrong verdict is
    applied;
  - the offer to copy a recent harness plan into `docs/plans/`;
  - `## Ticket candidates` items as "File X in Linear" (never plan their implementation).
- **Decisions**: **every still-open item, each as its own decision**, tagged
  `[IN_PROGRESS]` for handoff-file items and with the source path for plan threads. Use the
  Zen option rules: letters continue across the conversation, one option `(recommended)`,
  last option exactly `Drop it`. The first option names the concrete first action ("Yes:
  Claude re-runs the migration check on stage"), not a category of action. Order the
  decisions by the file's own ordering — its "Next step" section is the previous session's
  considered judgment about what comes first. Flag anything with real-world side effects
  (live account mutations, prod changes, outbound messages) in the option that causes it.
  Items the file left to the human (`## Decisions needed`) are decisions here too, with the
  options the file names; never pick one for them.

`Drop it` on an `[IN_PROGRESS]` item deletes its entry in step 5, as the Zen rules say.

Completion criterion: every unchecked handoff item (deferred and held ones appear only in the Notes
lines) and every collected repo or recent harness
plan thread appears in the reply — as a decision, as a Next removal with evidence, or in
Notes as "no longer applies" with evidence. An item that exists in either source and nowhere
in the reply is the failure mode this skill exists to prevent.

## 5. Reconcile the handoff file

When the user replies, first copy any accepted recent harness plan into `docs/plans/`. Do
this even if no handoff reconciliation is needed. Apply only the Next numbers they
selected (`go` selects all) and delete the entries they `Drop it`-ed.

If step 3 found nothing stale, skip this — rewriting a file that was already accurate is
churn, and it costs the `_Last updated:_` date its meaning.

Otherwise, edit the handoff file **before starting the work**.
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
- Leave still-open, untracked items, and the reasoning behind them, exactly as they are.
  That includes deferred items: keep their `[not before …]` tag and text byte for byte, even
  when a reconcile happens for other reasons.
- Update `_Last updated:_`, and append a `_Picked up:_` line with the date and session id
  so the provenance of the edit is visible next to close-out's own record.
- **If nothing open remains, reset instead.** When no `- [ ]` item (deferred ones included)
  and no urgent tracked pointer survives the reconcile, replace the whole file with exactly the empty template —
  no context line, no `_Last updated:_`, no `## Close-out sessions` history:

  ```markdown
  # In Progress
  
  _Nothing outstanding._
  ```

  The session history only exists to trace open items back to the sessions that wrote them;
  with nothing open it's noise. The `pick-up-nudge` SessionStart hook applies the same reset.

**Claim what the user chose to resume.** Whether or not the file needed edits, lease each item the
user picked before starting it, so a parallel session doesn't duplicate the work:

```bash
python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py claim --workspace "$ROOT" --session "$CLAUDE_CODE_SESSION_ID" --provider claude \
  --match '<text unique to the item>'
```

Exit 3 means another live session took it meanwhile: stop and tell the user. Exit 2 means the text
matched no item or several; refine it. Leave the lease in place when the session ends; its close-out
or self-destruct releases it.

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
resume (including a file whose only open items are deferred), skip this step: there is no work to protect context for.

## Sweep mode (`/pick-up sweep`)

The weekly, unattended version of this skill. The `pick-up-nudge` SessionStart hook asks for it
(in a background agent) when a repo's handoff file has open items and its `_Last updated:_` date
isn't in the current ISO week. The job is to keep the file honest, not to resume work, so:

- **No decisions, no approval, no compact, no work.** Skip steps 1, 4 and 6. Never start, edit,
  or run any item; the only write is the handoff file.
- **Reap first** (`python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py reap --workspace "$ROOT"`), the one mechanical write besides the file edit.
  Keep every remaining lease line byte for byte; a deleted item takes its lease sub-bullet with it.
  Never claim a lease.
- **Steps 2–3 as normal**, following pointers only as far as verification needs. Deferred
  items (step 2) are skipped: never verify, edit or delete one, whatever the evidence, until its
  date arrives.
- **Delete only on hard evidence.** An item goes when it's verifiably done, such as:
  - a commit on the default branch that does the work;
  - a Linear ticket in a completed or canceled state;
  - the named branch, worktree, or file is gone *and* the work landed.

  It also goes when it's now tracked by a ticket or an open PR (close-out's filter, including its
  urgent-pointer exception). Anything that takes judgment stays exactly as written. That includes
  every `## Decisions needed` item, unless the evidence shows the decision was made and acted on,
  because only the human resolves a decision. Leave `## Ticket candidates` for close-out to file.
- **Plan threads are report-only.** Inspect unchecked items under `## Open threads` in top-level
  `docs/plans/*.md` files, excluding `archive/`. Flag only threads with hard evidence that they
  are done or tracked (for example, a merged commit or linked ticket/open PR); include the
  evidence. Do not edit or remove plan threads and do not flag items based on inference.
- **Recent harness plans:** inspect top-level `~/.claude/plans/*.md` files modified in the last
  7 days for unchecked `## Open threads`. This unattended mode cannot offer or copy them; only
  flag a thread when hard evidence shows it's done or tracked, and include that evidence.
- **Write per step 5**, with one difference: set `_Last updated: <date +%F> (pick-up sweep)_` and
  append `- <date> — $CLAUDE_CODE_SESSION_ID (pick-up sweep)` to `## Close-out sessions` **even
  when nothing was removed**. That date is how the hook knows this week's sweep ran. If nothing
  open remains, write the empty template instead (step 5's reset rule).
- **Report every deletion with its evidence** in the final message ("removed 2: X (landed in
  a1b2c3d), Y (CON-1234 Done); 3 still open"). The file is gitignored, so that message is the only
  record of what was dropped.

## Notes

- Multiple repos can each carry their own `IN_PROGRESS.md`. This skill reads the current
  repo's. If the user wants a cross-repo sweep, ask which repos rather than guessing.
- The file is gitignored local session state. Step 5 edits it on disk and nothing more —
  never `git add` it, and never commit a change to it as part of picking up.
- Step 5 only ever *reconciles*: it records what is already true. It never marks an item
  done because the plan intends to do it, and never adds items — that's close-out's job.
  If picking up reveals new work, it belongs in the reply's decisions, not appended to the file.

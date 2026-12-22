---
name: close-out
description: >-
  Use at the end of a long session to confirm nothing is orphaned before closing the thread: sweeps
  the conversation and machine for unanswered questions, unfiled findings, open plan threads, stray
  processes, uncommitted or unpushed worktrees and stale sswt workspaces, files follow-ups into
  Linear, records human-only decisions in .in-progress/, then prints a confirmation banner. Trigger
  phrases: "wrap up this session", "close out", "can I close this thread", "file the follow-ups",
  "anything left hanging", "safe to end the session".
---

# Close Out

## Overview

A long session accumulates debris: a question you asked that never got answered, a bug you found in passing and never filed, a `nohup`'d job still burning CPU, a `tmp-*.ts` prod-DB script sitting untracked in a repo, a PR that never made it to `#pr-review`. None of that is visible from the last few messages — it's spread across hours of transcript and across the filesystem.

This skill is the closing checklist. Five steps, in order: sweep the conversation (1), sweep the machine (2), file follow-ups into Linear (3), write what only the human can decide into a running `.in-progress/open.md` (4), and — **only once everything is either resolved or durably captured** — print a confirmation banner (5).

Two different outcomes call for two different responses, and conflating them is the bug this redesign fixes:

- **Things this session left behind that it could still fix itself** — a background job it started, a temp script with a live secret, unpushed work in a worktree it touched. These are **dangerous, not just undecided**, and the skill must not paper over them. They still hard-block the banner.
- **Things only the user can decide** — an unanswered question, a prod change awaiting authorization, a blocked thread with no ticket. Blocking the thread on these just to keep them visible was the wrong trade: the user loses nothing by closing as long as the decision is written somewhere durable. `.in-progress/open.md` is that durable place for the items **nothing else tracks** — a future session (or the user, next week) reads it and picks up exactly where this one left off. Anything Linear or GitHub already tracks stays there and out of the file, so the file stays short enough to actually read.

You rarely type this directly. [[self-destruct]] (the one command for ending a session) offers it as the first option when its loss check finds loose ends, and [[handoff]] runs it before spawning a successor. When called from one of those, run the full sweep as written, print the verdict, and stop: the caller re-checks and decides whether to close. Do not close the tab or reap anything from here.

The single worst outcome this skill can produce is a **false all-clear**: a banner that says "nothing orphaned" while a background job is still running, a finding is unfiled, a temp credential script is sitting in a repo, or a decision exists only in this transcript and nowhere else. Every gate in step 5 exists to make that impossible — when in doubt, print the NOT CLEAN block instead.

## Report shape

Open the response with a start marker, before step 1's findings print — a long session's transcript makes the sweep hard to relocate later, and this is the anchor to scroll back to:

```
────────────────────────────  CLOSE-OUT SWEEP  ────────────────────────────
```

Everything from step 1 through step 3 — every path, PID, SHA, ticket id, exactly as those steps produce it — is printed below that marker, in order. **Step 4's output does not get reprinted in the chat.** Its content lives in `.in-progress/open.md`; the transcript gets only a one-line pointer (file path + item count) — see step 4. Restating the full list of open questions in the response is exactly the failure mode this redesign removes: it's ephemeral the moment the thread closes, while the file persists. The step 5 banner (success or NOT CLEAN) is the **last** thing in the response, after all of it. It points back at both the detail above the marker and at `.in-progress/open.md`, it doesn't repeat either. This gives the response three fixed landmarks regardless of outcome: the start marker, the full detail, and the verdict at the very bottom.

## When NOT to use

- The user wants in-progress *code* tidied and committed across repos under the personal code dir — that's [[wrapup-repos]]. This skill closes out a *conversation*; it does not finish anyone's half-written feature. Both skills write into the same `.in-progress/open.md` with the same reconcile rules (step 4): wrapup-repos adds `Decisions needed`, `Ticket candidates`, and `Code state notes` entries, and its lines are as much yours to reconcile as a previous close-out's.
- The user only wants to know which PRs haven't been announced in `#pr-review` — that's [[pr-review-gaps]], much cheaper.
- The user only wants stray dev servers killed — that's [[reap-dev-servers]].
- The session was short and single-purpose (one file edited, one question answered). Say so and skip; a five-step sweep on a ten-message session is noise.

## Steps

### 1. Sweep the conversation for unfinished business

Re-read the **whole** session, start to finish — not the last few exchanges. Build a list, one row per item:

| Category | What to look for | Where it ends up |
|---|---|---|
| **Pending decision** | A question you asked the user that never got a direct answer. Scrolling past it is not an answer. | `.in-progress/open.md` (step 4) |
| **Unfiled finding** | A bug, perf problem, security smell, or observability gap you discovered and only ever mentioned in chat. | Linear (step 3) |
| **Retracted claim** | Anything you asserted in a *durable artifact* (Linear comment, PR body, ticket description, commit message, doc) that you later corrected or walked back. | Fixed in place — verified, not filed |
| **Blocked work** | Something you started and stopped. Record *what* it's blocked on, by name. | `.in-progress/open.md` (step 4) |
| **Deferred promise** | Any "I'll do that after…", "worth doing later", "next step is…" you wrote and never came back to. | `.in-progress/open.md` (step 4) |
| **Running plan thread** | An unchecked item in `## Open threads` of a top-level repo or recent harness plan file that this session touched. | Answer and tick with an annotation, move to a ticket or `.in-progress/open.md` (noting where), or explicitly leave open with a reason |

Inspect top-level `docs/plans/*.md` files, excluding `archive/`, and the root checkout's `.in-progress/plans/*.md`. Only threads touched in this
session are in this close-out sweep. Before the session counts as closed, account for each one:
record its answer and tick it with an annotation, move it to a ticket or `.in-progress/open.md` and
note where, or leave it unchecked with a specific reason it remains open. Never silently remove
a touched thread.

Also inspect top-level `~/.claude/plans/*.md` files modified in the last 7 days for unchecked
items under `## Open threads`. Include threads touched this session in the same close-out
accounting. Offer to copy a relevant harness plan into the target repo (`.in-progress/plans/` in Concentro repos, `docs/plans/` in personal ones) so its
open threads are durable there; copy only if the user accepts. Mention eligible recent plans
that were not touched as copy candidates, without treating them as this session's unfinished
work. If a plan is copied, account for its unchecked threads as touched in this session.

A **pending decision**, **blocked work**, or **deferred promise** is not an item you keep holding until step 5 — hand it straight to step 4's `.in-progress/open.md` write. An **unfiled finding** is concrete, actionable work with no decision attached; it goes to Linear, same as before. The distinction is "does closing this out require someone's judgment?" — if yes, `.in-progress/open.md`; if no, file it and move on.

**Retracted claims get verified, not remembered.** If you corrected yourself mid-session, the correction is only real if it landed in the artifact. Go read the artifact — `gh pr view <n> --json body`, `linear issue view <ID>` and its comments (see [[linear-cli]]) — and confirm the wrong claim is actually gone or annotated. A correction that exists only in chat is an **outstanding item**: the durable record still says the wrong thing, and whoever reads it next has no idea.

This applies more broadly: **prefer the durable system over the conversation's own narrative.** The transcript is a record of what you believed at the time, and parts of it were superseded. Linear, GitHub, and the filesystem are what's actually true now.

### 2. Sweep for orphaned state

Run these. Report findings as evidence (paths, PIDs, SHAs), not as conclusions.

**a. Background processes and live tasks.**
```bash
ps aux | grep -Ei 'nohup|codex review|remote-exec|tsx watch|vite|pg_dump' | grep -v grep
```
Also enumerate in-harness background work with `TaskList` and any Monitor/background Bash still live. Anything this session started and no longer needs gets stopped with `TaskStop` (or reported with its PID if it's a detached shell process — do not kill processes you can't attribute to this session; see [[reap-dev-servers]] for the orphan-vs-live classification).

**b. Temp/scratch scripts left inside a repo.** These must never be committed, and the dangerous ones are the ones that reach prod.
```bash
git status --porcelain | grep -Ei 'tmp-|scratch|scripts/tmp|\.bak$|debug-.*\.(ts|js|sh)$'
```
For each hit, check whether it touches credentials or prod:
```bash
grep -lE 'PROD_MGMT|DATABASE_URL|decryptConnectionUrl|API_KEY|SECRET|xoxp-' <paths>
```
**Report the path and why it's dangerous — do not print the file's contents into the transcript, and never `git add` it.** Recommend moving it to the session scratchpad or deleting it, and let the user choose.

**c. Uncommitted and unpushed work across every worktree touched this session.** `git worktree list` alone is not enough — it only covers the current repo's set. Take the union of:
- Superset `workspaces_list` (the authoritative sswt set), plus
- `git worktree list` run from each root checkout touched this session (e.g. `/Users/jake/code/api`, `/Users/jake/code/woodrow`).

Then, per worktree:
```bash
git -C "$WT" status --porcelain
git -C "$WT" log --oneline @{u}..HEAD 2>/dev/null   # unpushed commits; error = no upstream, also a finding
```

**Split the results into two buckets — this matters for step 5.** A worktree counts as **touched this session** if you ran a command in it, edited a file in it, or acted on its branch/PR. Only touched worktrees gate the banner. Everything else — parked sswt workspaces, long-lived branches the session never went near — is **reported as context and does not block the close**. Without this split the gate latches NOT CLEAN forever on work that was never this session's to finish, and a banner that can never print teaches the user to ignore it.

**d. PRs opened this session that never got reviewed or announced.** Per the work profile's Post-PR Workflow (`instructions/development/work.md`), an open PR needs a clean `/loop /peer-review` and a `#pr-review` Slack post.
```bash
gh pr list --repo <repo> --head "$BRANCH" --state open --json number,title,url,reviewDecision
```
Cross-check `~/.claude/state/pr-review-posted.jsonl` for the URL, then `~/.claude/state/pr-review-queue.jsonl`. In the posted file → done; in the queue → pending (the `pr-review-batch` flusher posts it at the next `:00`/`:30` window), not outstanding; in neither → outstanding. Do **not** post to Slack from this skill without asking; see [[pr-review-gaps]] for the gated posting flow.

**e. sswt workspaces that are now empty or whose PR merged.** Verify emptiness *before* acting:
```bash
git -C "$WT" status --porcelain          # must be empty
git -C "$WT" log --oneline origin/main..HEAD   # must be empty
```
A workspace whose PR is **merged**, with a clean tree, no stash, no unpushed commits and no live session attached, is finished work: reap it without asking, under "Reap finished local work without asking" in the work profile (`instructions/development/work.md`), which holds the checks and the mechanics (a squash merge leaves commits in the second output, so confirm they landed the way that rule says). Report each reap in one line with the two command outputs as evidence. When [[self-destruct]] or [[handoff]] called this skill, list these instead of reaping; the caller decides.

Everything else is only *proposed*: a workspace with no merged PR (empty, or its PR closed unmerged), a dirty or stashed tree, or one whose owning session may still be live. Show the two outputs and ask before deleting, because deletion is irreversible. (Jake, 2026-12-21: the old blanket "never without confirmation" contradicted the standing reap rule.)

**f. Stale `pr-review-posted.jsonl` entries.** An entry is dead once its PR is merged or closed and its branch and workspace are gone. For each line in `~/.claude/state/pr-review-posted.jsonl`, check the PR's state, whether the branch still resolves and whether a workspace still exists; remove the dead ones without asking and name them in the report. Leave every entry whose PR is still open: it is what stops a second `#pr-review` post.

**g. Durable learnings not yet written to memory.** Derive the project memory directory rather than hardcoding it (this skill runs in any repo):
```bash
MEM="$HOME/.claude/projects/$(pwd | sed 's:/:-:g')/memory"
ls "$MEM"
```
If the session produced a durable, reusable fact — a gotcha, a corrected assumption, a convention — and it isn't in there, that's an outstanding item.

### 3. File follow-ups in Linear

For personal DEV work, only create tickets explicitly requested by Jake or describing concrete
future work outside the current branch. Do not backfill tickets for finished/current work, and
log hygiene observations with `~/.ai-tools/bin/hygiene-log` instead of filing them. Existing
planned tickets are retained after completion; preserve their details on merged PRs with
`~/.ai-tools/bin/linear-pr-archive`. Work (CON/DEVX) backfill requirements remain unchanged.

Follow [[linear-ticket-gen]] for access, ID resolution, and the state/cycle defaults (including the Triage trap). If Linear MCP tools aren't authenticated, that skill owns the fallback — don't re-derive it here.

**Duplicate-check FIRST, before creating anything.** Search Linear (the `linear` CLI via [[linear-ticket-gen]]; connectors are off in code projects) with a keyword query built from the finding's core terms, and read descriptions, not just titles. If an overlapping ticket exists, **comment on it** (a Linear comment) instead of filing a near-duplicate. Creating a second ticket for work someone already tracked is a worse outcome than a slightly-off comment.

Rules for what you file:

- **Assign every ticket to the user.** `jake@concentro.io`, assignee id `20d3377a-786b-41e2-8308-3c7e1c07df2e`.
- **Bundle by change, not by symptom.** Three findings that all get fixed by one edit and one deploy are **one ticket** — filing three means three restarts of the same work. Genuinely independent work gets its own ticket. Ask yourself: "would fixing these ship together?"
- **Bodies carry the evidence, not a summary of it.** `file.ts:142` with the offending lines quoted; the verbatim error string; the measured number ("p99 3.4s across 812 requests, 2026-07-28"); the log excerpt; the PR/commit SHA. Someone picking this up cold in three weeks must not have to re-derive anything you already knew. "Investigate the slow query in the files route" is a failed ticket; the query, its plan, and its timing is a real one.
- **Observability gaps get the `telemetry` label**, id `df76fea0-b81f-4c48-8068-c0f3a50271d0`. The separate `datadog` label exists for a different purpose — do not reach for it because the finding came from Datadog. Confirm label ids with the label list in [[linear-cli]] if anything looks off.
- **If a ticket corrects an earlier claim, say so explicitly and date it.** e.g. "Correction (2026-07-30): the 2026-07-28 comment on CON-3271 said the rows were nulled by the migration. They were not — verified against prod, 19 rows still carry the old value."
- **Never fabricate ticket content.** If you can't produce the evidence for a finding — the line number is gone, the log has rotated, the number was a guess — write *"evidence not captured; re-derive by <specific step>"* in the ticket. Inventing a plausible file:line is worse than admitting the gap, because it reads as verified.

Create/update through [[linear-ticket-gen]]. **Exception: tickets for a personal repo (team Dev, `jnelken` workspace — including every `## Ticket candidates` entry from [[wrapup-repos]]) go through [[jnelken-linear]]'s `jlin.py new --repo <dir>`**, which applies the required `repo/*` label; those are assigned to nobody, not to the Concentro id above. Record every identifier and URL you touched — step 5 reports them.

### 4. Write what still needs the human to `.in-progress/`

The repo's `.in-progress/` folder (primary checkout, gitignored) holds one file per list: `open.md` (actionable items plus context and history), `scheduled.md` (items dated for later), `claimed.md` (items a live session has leased) and `owners.md` (punch-in records). The folder exists to hold **what nothing else tracks**. Its job is to minimise the cognitive load on the next session, so the test for every line is: *if this file didn't exist, would this item be lost?* If Linear, GitHub, or memory already carries it, the answer is no and the item does not go in.

Collect what this skill **cannot** close out itself **and** that has no other durable home:

- **Decisions only the user can make** — the unanswered questions from step 1, restated as decisions with the options.
- **Prod changes awaiting authorisation** — anything you deliberately did not run and did not ticket.
- **Destructive cleanups you proposed but did not perform** — workspace deletions, temp-file removals, state-file edits.
- **Blocked work and deferred promises from step 1's table** — only the ones without a ticket.

**Schedule every item you write; almost nothing goes in undated.** Write each as `- [ ] [not before YYYY-MM-DDTHH:MMZ] <text>` (a UTC time from `date -u`) or `- [ ] [not before YYYY-MM-DD] <text>` (a local date, for day-level waits), even when the time is only 30 minutes out. You choose the time: the known time of a soak week, deadline, cutover or review window; the likely finish of a human step or running session; otherwise now plus about 30 minutes, so this session ends before the item is surfaced again. `inprogress.py sync` files it in `scheduled.md` and moves it back to `open.md` once that time passes; until then [[pick-up]] and the `pick-up-nudge` hook never see it. Leave an item untagged only when it is actionable right now and the next session should see it immediately. If an item mixes a doable step and a waiting step, split it: the doable part stays untagged, the waiting part carries the time. Ask only when the right time depends on something you can't infer (Jake's availability, an external decision date): write the item with your best time and put concrete alternatives in Decisions, recommended first. Leave `scheduled.md` and `claimed.md` alone when you reconcile: their items aren't due or belong to another session.

**An item a live session owns is leased, not scheduled.** If a session is still driving the follow-up (an agent it dispatched, a PR it watches, a review of its work), claim the item to that session's id with `lease.py claim` (see the shared `.in-progress/` rule; `--from <holder>` takes it over from a session still holding it) instead of writing a time; it then stays out of every other session's `/pick-up` until that session ends. If the item names its owner in text, use the anchor `Owner: <full session id>`; a workspace id or passing mention is invisible to the mechanical owner check.

**`## Ticket candidates` are a to-file queue, not a resting place.** [[wrapup-repos]] writes them there because it runs headless and never contacts Linear. When you reconcile a file that has any, file each through step 3 (duplicate check first, `repo/*` label from the candidate) and then delete it from the file — once filed it's tracked, so the filter below drops it. If you can't file one (no Linear access), leave it in place and say so in the chat pointer.

**Filter before writing:**

- **Tracked in Linear → drop it.** A ticket is the durable copy; repeating it here is a second list to keep in sync. The one exception is an item that is *urgent or high-priority* and would be missed if the next session doesn't open Linear first — that gets a single line: `CON-1234 — <five words why it can't wait>`, nothing more.
- **An open PR → drop it.** GitHub tracks open PRs; `gh pr list` is the source of truth. Mention a PR only if the human has to do something the PR itself doesn't show (e.g. "PR #1121 — merge order: must land after #1118").
- **Resolved → delete it.** Never leave a `- [x]` line. Evidence that something got done belongs in the chat pointer ("resolved 2 items: … landed in a1b2c3d"), a Linear comment, or a commit — not as a permanent checked row in this file. A file full of checked boxes is exactly the overload this rule prevents.
- **Investigation narrative → drop it.** Findings that were ticketed have their evidence in the ticket. The file's context section is two or three sentences of orientation, not a log.

**In a cloud session (`CLAUDE_CODE_REMOTE=true`), don't write the file at all.** The VM's disk is discarded when the session ends, so a `.in-progress/` folder there is lost. Run the same filter, then put the surviving items in the chat reply (or, under [[handoff]], into the handoff prompt's "Open decision points") — in the cloud the transcript the user actually receives is the durable copy. Skip the `.gitignore` and reconcile steps below.

None of this blocks the close on its own anymore — it gets written to `.in-progress/open.md` instead, in the primary checkout of whichever repo it's about (usually just the current repo; if step 2's worktree sweep touched others with their own open items, each repo gets its own folder). Writing it down is what makes closing safe: nothing is lost, because a future session — or you, next week — opens the repo and finds exactly where things stood.

**This folder must never be committed.** It's local session-continuity state, not project documentation — a future *session*, not a teammate reading the repo, is the audience. `inprogress.py sync` makes sure git ignores the folder (adding `/.in-progress/` to the repo's local `.git/info/exclude` when nothing else does), so never edit a shared `.gitignore` for it. Never `git add` or commit anything in it, in any repo — same rule as the temp/scratch scripts in step 2b.

**This is a running document, not a snapshot — reconcile, don't overwrite, and prune.** Before writing:
0. Run `python3 ~/.ai-tools/automations/advance-roadmap/lib/inprogress.py sync --workspace <repo>` first. It migrates a legacy `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` into the folder and files every item where its state says, and prints the folder's path.
1. Read the existing `.in-progress/open.md` if one is present, and note its `_Last updated:_` date — that becomes the "previous entry" date in the resolved-since line.
2. **Delete** anything it lists that got resolved this session — remove the line, don't check it off. Say so in the chat pointer ("resolved 2 items from the prior file: …").
3. **Delete** anything it lists that is now tracked in Linear or as an open PR, unless it meets the urgent/high-priority exception above. Say so in the chat pointer ("dropped 3 items now tracked in CON-…").
4. Keep anything still open **and untracked** that this session didn't touch — a previous session's unresolved item is not yours to drop just because you didn't get to it.
5. Append this session's new items, after running them through the filter above.
6. Get today's actual date from the system clock (e.g. `date +%F`) — never reuse the file's previous date and never guess or infer it from conversation context. Set the `_Last updated:_` line to that date on every write, even if nothing else changed.
7. Get this session's id from the `$CLAUDE_CODE_SESSION_ID` env var (e.g. `echo $CLAUDE_CODE_SESSION_ID`) and append a line to `## Close-out sessions` — date + session id. Append, never overwrite: this list is the full history of every session that has reconciled this file, and it's how a future session finds the `claude --resume <id>` (or Superset agent) that did the work described above. The one exception is the reset below: once nothing is open, the history goes too.
8. Write the merged result to `.in-progress/open.md` (dated items may go straight to `scheduled.md` under the same heading, or into `open.md` for sync to file).
9. Settle this session's leases after that write. Items it claimed sit in `claimed.md`, out of the `open.md` you just edited, so first delete each one whose work is done: `python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py finish --workspace <repo> --session "$CLAUDE_CODE_SESSION_ID" --match '<text unique to the item>'`. Then `lease.py release --workspace <repo> --session "$CLAUDE_CODE_SESSION_ID"`: each remaining claimed item moves back to `open.md` without a lease, free for the next session, and `Owner` anchors naming this session become `Former owner` so another session's `sync --reap` doesn't lease them back while this one is still open. Skipping `finish` resurrects finished work as an open item.
10. Run `inprogress.py sync --workspace <repo>` again so every item lands in its file. Closing out is one of the two ways a lease ends; a lease never expires on its own.

If the filter leaves nothing open (no `- [ ]` item in `open.md`, `scheduled.md` or `claimed.md`, and no urgent tracked pointer), replace `open.md` with exactly the empty template. That means no context line, no `_Last updated:_`, and no `## Close-out sessions` history:

```markdown
# In Progress

_Nothing outstanding._
```

The session history only exists to trace open items back to the sessions that wrote them; with nothing open it's noise. The file's presence with that one line is the signal that the last reconcile found nothing untracked. The `pick-up-nudge` SessionStart hook applies the same reset.

Suggested shape (note: no checked items, no ticketed items, no PR list — those live elsewhere):

```markdown
# In Progress

_Last updated: 2026-08-03 (close-out)_

Context: two sentences on what the recent sessions were about, so the items below make
sense cold. Tracked work lives in Linear/GitHub, not here.

## Decisions needed
- [ ] Retention: keep 30-day default or match the customer's ask of 90? (asked 2026-08-01, still open)

## Blocked (untracked)
- [ ] Sync script — blocked on a third-party credential rotation; no ticket because the vendor owns it

## Deferred (untracked)
- [ ] Revisit the shared write-path guard once TICKET-1200 lands — not worth a ticket until then
- [ ] [not before 2026-08-24] Retire the old API key — the new one needs a week of clean usage first

## Ticket candidates
- [ ] Offline mode for the editor — service worker + IndexedDB queue; `repo/typey.site`; see `src/sync.ts`

## Code state notes
- `npm run build` fails on `src/legacy/*.ts` (TS2307) — left for the migration, not a quick fix

## Urgent, tracked elsewhere
- CON-1234 — prod write failures recur nightly; check first thing

## Close-out sessions
- 2026-08-01 — 3f9a1c2e-...
- 2026-08-03 — 939449f5-...
```

In the chat, do **not** reprint this list — point at it: *"N open items in `.in-progress/open.md` (resolved X, dropped Y now tracked in Linear) — see the file for details."* Restating the full text in the transcript defeats the purpose; the file is the durable copy, the chat is not.

### 5. The confirmation banner

**The gate is now about danger and mechanics, not decisions.** Print the success banner only if **every one** of these is true:

1. Every item from step 1, including each touched running-plan thread, is accounted for: filed in Linear, fixed in place (retracted claims), moved to `.in-progress/open.md`, or explicitly left open with a reason. None exists **only** in this transcript.
2. Every retracted claim's correction was **verified in the durable artifact**, not just in chat.
3. Step 2 found nothing **this session** left behind that it could have resolved itself: no background process it started and should have stopped, no temp script it wrote into a repo, no uncommitted or unpushed work in a worktree it touched, no PR it opened that's missing its review/announcement, no state entry it made stale. Pre-existing debris the session never touched is reported, not gated on.
4. Every follow-up from step 3 is actually filed or commented — you have the identifiers.
5. Step 4's items are all **written into `.in-progress/open.md` and the file is saved** — not just described in chat. The list no longer has to be *empty* to pass; it has to be *durable*.

**What still hard-blocks:** condition 3 — things this session itself caused and left in a state that costs money, leaks a secret, or would strand work if the thread closes right now. Those are fixable *tonight*, by you, and closing without fixing them is the false all-clear this skill exists to prevent.

**What no longer blocks:** an unmade decision, an unauthorized prod change, a PR awaiting someone else's approval — anything that was never yours to resolve. Those move from "block the thread" to "write it down" once step 4 runs. A ticket filed in Linear was already treated this way (future work tracked there isn't an orphan); `.in-progress/open.md` extends the same logic to the human-judgment items that don't fit a ticket.

If all five hold, print the full findings from steps 1–3 first, in order, below the start marker, then a one-line pointer to `.in-progress/open.md` (path + item count) — then close with this banner **last**, after all of it, not instead of it:

```
╔══════════════════════════════════════════════════════════════════╗
║                                                                  ║
║        ███  SESSION WRAPPED — SAFE TO CLOSE  ███                 ║
║                                                                  ║
╚══════════════════════════════════════════════════════════════════╝

  Scroll up to the CLOSE-OUT SWEEP marker for the full rundown. Recap:

  Tickets filed/updated : CON-1234 (new), CON-1200 (commented)
  PRs                   : #1118 merged, #1121 open (awaiting approval — see below)
  Worktrees             : 4 checked, all clean and pushed
  Background tasks      : 2 stopped, 0 running
  Memory                : 1 learning written (project_foo_gotcha.md)
  Temp files            : none left in any repo
  Open items            : 3 written to api/.in-progress/open.md (not committed) — nothing lost on close
```

**Called from [[self-destruct]]:** when the sweep is clean, print only the recap lines (starting at `Recap:`), without the `SESSION WRAPPED — SAFE TO CLOSE` box. Self-destruct prints its artwork right after the recap, as the last thing in the reply. The artwork stands in for the box, so the reply never shows both. A NOT CLEAN result keeps its box, and no artwork is printed.

If **anything** in condition 3 (or 2 or 4) fails, report the full findings from steps 1–3 first, in the body of the response, in order, below the start marker — every path, PID, SHA, and ticket id, exactly as those steps produced them. The box goes **last, after that detail, not instead of it** — it's a closing marker, not a substitute summary:

```
████████████████████████████████████████████████████████████████
█                                                              █
█             NOT CLEAN — DO NOT CLOSE THIS THREAD             █
█                                                              █
████████████████████████████████████████████████████████████████

  Scroll up to the CLOSE-OUT SWEEP marker for the full evidence. This session left something behind it can still fix:

  1. <one line: the dangerous or mechanical thing itself, not the evidence behind it>
  2. ...
```

This box now holds **only** condition-3-style items — things the assistant caused and can still resolve, plus any retracted claim not yet verified or step-3 follow-up not yet filed. Pending decisions and other human-only items do **not** belong in this box anymore; they belong in `.in-progress/open.md` regardless of whether the banner is success or NOT CLEAN. Each line must be phrased as something actionable right now ("stop process 41213 or confirm it should keep running", "delete the temp script at scripts/tmp/dump-prod.ts or move it out of the repo", "push the 3 unpushed commits in the woodrow worktree") — if a finding can't be compressed to that, it isn't ready for the box; go resolve it further.

Never soften a partial result into the success banner, never print both, and never print the success banner "except for one small thing." One small thing left in condition 3 is a NOT CLEAN — but a long `.in-progress/open.md` is not "one small thing," it's the mechanism working as designed.

## Common mistakes

- **Printing the banner because the sweep was tidy rather than because every gate condition holds.** Condition 3 (session-caused, still-dangerous debris) has no partial credit. Walk it literally.
- **Dumping the full open-questions list into the chat instead of `.in-progress/open.md`.** That's the exact failure this redesign fixes — a list that only exists in the transcript is gone the moment the thread closes. Write it to the file; point at it in chat.
- **Overwriting `.in-progress/open.md` wholesale.** It's a running document across sessions, not a snapshot from this one. Read it first, keep what's still open and untracked, delete what got resolved, then merge in the new. Blind-overwriting silently drops another session's unresolved item.
- **Leaving `- [x]` lines in `.in-progress/open.md`.** A resolved item is deleted, not checked off. Checked rows are noise the next session has to read past to find the live ones; the evidence of resolution belongs in chat, a Linear comment, or a commit.
- **Mirroring Linear (or the PR list) into `.in-progress/open.md`.** A ticket or an open PR is already durable and already findable. Restating it here creates a second list that drifts. Only an urgent/high-priority ticket earns a one-line pointer.
- **Turning the context section into an investigation log.** Ticketed findings carry their own evidence. Two or three orienting sentences is the ceiling.
- **Committing `.in-progress/`, or writing a `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` instead.** It's local session-continuity state, not a project artifact — never `git add` it. The old single-file locations are legacy: `inprogress.py sync` migrates them, and a new write there is invisible until it does.
- **Putting a pending decision or an awaiting-approval PR into the NOT CLEAN box.** Those aren't condition-3 material anymore — they belong in `.in-progress/open.md` regardless of which banner prints.
- **Treating a long `.in-progress/open.md` as reason to hold the banner back.** The banner's job is to confirm the machine is safe and nothing's lost, not that there's nothing left to think about. A well-populated file with real, actionable entries is success, not partial credit.
- **Reading only the recent context in step 1.** The items most likely to be orphaned are the ones from hours ago that got buried under later work — that's precisely why they're orphaned.
- **Trusting a mid-session correction.** You said "actually that's wrong" in chat; the Linear comment still says the wrong thing. Open the artifact and look.
- **Filing five tickets for one deploy.** Bundle by change. Five tickets means five context reloads for the same fix.
- **Writing summary-grade tickets.** "Look into the flaky test" costs the future reader everything you already knew. Paste the failure output.
- **Inventing evidence to make a ticket look complete.** A fabricated `file.ts:88` will be trusted and will waste someone's afternoon. Write "evidence not captured" instead.
- **Deleting a workspace, branch, or file because it "looked empty."** Verify with the two commands and show the output. Only a merged PR's clean workspace is reaped without asking (step 2e); for anything else, ask first. Deletion is irreversible.
- **`cat`-ing a temp script that touches prod credentials into the transcript** to decide whether it matters. The path and a `grep -l` hit are enough to know it matters.
- **Hardcoding the memory path.** It's derived from cwd — this skill runs in any repo.
- **Only running `git worktree list` from the current repo.** sswt worktrees and the other root checkout both get missed. Take the union.
- **Gating the banner on a parked worktree the session never touched.** That's someone's deliberately-parked work, not this session's debris — sweep it wide, report it, but gate narrow. A NOT CLEAN that can never clear is as useless as a false all-clear.
- **Auto-posting to `#pr-review` during the sweep.** Report the gap; the posting flow is gated on confirmation ([[pr-review-gaps]]).
- **Creating a duplicate Linear ticket because the search was title-only.** Read descriptions; comment on the existing issue when it overlaps.
- **Re-pasting evidence into the closing box (either outcome).** The box is a marker at the bottom pointing back at the detail above, not a second copy of it — condense to one line per item.
- **Skipping the start marker, or burying it after some findings already printed.** It only works as a scroll-back anchor if it's the very first thing in the report, before step 1's output.

## Why this exists

The cost of an orphaned item isn't the item — it's that nobody knows it exists. A bug found and not filed is worse than a bug never found, because the session's cost was paid and the value was thrown away on close. A background job left running burns money invisibly. A temp script with a prod connection string sitting untracked in a repo is one `git add -A` away from being a real incident.

Closing a long thread is exactly when all of that gets dropped, because the interesting work is over and the remaining work is bookkeeping. This skill makes the bookkeeping mechanical and — crucially — makes "everything is fine" something that has to be *earned* against a checklist rather than *felt* at the end of a productive day.

The earlier version of this skill earned that trust by blocking the close on anything unresolved, including things only the user could ever decide — which meant a pile of open questions could hold a thread open indefinitely for no reason other than that nobody had re-typed them somewhere durable. The fix isn't to lower the bar; it's to recognize that a decision written into `.in-progress/open.md` is exactly as safe as a ticket filed in Linear — durable, findable, not lost when the thread closes. What still has to be *resolved* before closing is narrower and sharper now: only the things this session itself broke and could still fix tonight.

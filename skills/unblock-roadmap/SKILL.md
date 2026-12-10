---
name: unblock-roadmap
description: >-
  Interactive sweep of personal repos blocked from advance-roadmap by dirty trees, Needs Input tickets or unresolved decisions. Ask Jake for decisions in a terminal or through Slackagent Slack mode, then record his answer as a Linear directive for advance-roadmap. Never implements work or mutates git.
---

> **Personal machines only (OMEN, JXIV).** `install.sh` doesn't link this skill on the work laptop
> (`~/dotfiles/bin/is-personal-machine`).

# Unblock the roadmap

`/advance-roadmap` refuses to touch a repo with a dirty working tree, sets a Linear ticket
to `Needs Input` rather than guess at a decision that's the user's to make, and can't decide a
product/taste question either — so all three classes of repo sit stuck indefinitely, run
after run, until a human clears them. This skill is that human pass: sweep every candidate
repo, surface what's blocking each one, ask Jake for decisions, and record each
answer immediately — so a sweep he abandons halfway through still leaves every repo he did
answer fully unblocked.

**This skill requires a human answer.** In a terminal, run it interactively; a standalone
headless invocation must stop. The explicit Slackagent mode below uses Slack as its interactive
surface while discovery and answer formatting run headlessly.

## Slack mode (Slackagent, DEV-320)

Slackagent runs this pass in **#agent-blockers** by default (`UNBLOCK_ROADMAP_CHANNEL`), with a
durable SQLite question queue. Every weekday at **8:45 America/New_York**, resume and re-post
an outstanding question before considering a fresh sweep. Independently check dirty primary checkouts and linked worktrees every five minutes, queue each distinct snapshot once, and show its status, diff summary,
and a redacted excerpt. Before asking, verify any session recorded in `.in-progress/` against Memex, then search for sessions
mentioning the changed files and verify their repository metadata. A recorded session can span repos;
treat filename matches as leads, not proof of ownership. Automatically resume only one exact recorded
session with a ticket, existing transcript, exact local `advance-roadmap`-tagged workspace and no live terminal or open
transcript; recheck the diff and provider usage gate immediately before launch and deduplicate launch
attempts. Wait when that provider is quota-gated. Otherwise ask.
Never automatically resume an unverified or active session. Post dirty-workspace questions independently
in their own threads so an unrelated unanswered question cannot block them; ask other questions one
at a time. Lead with the repo and ticket and show the blocker evidence. For a dirty tree offer exactly: commit the changes to main, commit them to
another branch, find a matching ticket, or hold/skip. Offer 2–6 numbered choices, seed
1️⃣…6️⃣ reactions, and accept only `SLACK_OWNER_USER_ID`'s answer. An owner's thread reply is
an **Other** answer; bot seed reactions and other users never authorize a decision.

The application acquires live read-only evidence using Step 1's repo exclusions, dirty trees,
open decisions and Needs Input rules (including stale hand-parked tickets). A headless sweep
formats that evidence into a `QUESTIONS_JSON` fence: a list of
`{repo, linear_id, blocker, evidence, question, options}` entries, with a
source identity for reconciliation. Acquire/format evidence in a background job outside the answer
lock; unrelated household events must return without waiting for a sweep. Use Codex first, then Claude, through runtime profiles:
Codex is sandboxed read-only with tools disabled; Claude receives supplied text with no tools.
Before launching, gate each provider with
`agent-budget allow --provider P --role planner --want 1 --json`. With no headroom, post a
short deferral and retry at a scheduler tick **at most hourly, weekdays 8:45–18:00**. Each model
call is recorded through Slackagent's existing runners as `unblock-sweep` or `unblock-directive`.

Before posting and recording a dirty-tree answer, recheck both status and tracked/untracked content
hashes, and supersede a changed snapshot. Recheck Linear state as well. Mark
resolved or changed blockers **superseded** and skip them; never apply an old destructive choice
to a changed tree. Hash the newest blocker comment (including its identity and content) at enqueue
and re-fetch it before posting and under the recording lock. Supersede replaced/edited blocker
comments and re-sweep that ticket. Allow at most one undecided question per repo, and check for
pending directives repo-wide before writing. Preserve skip, close and park
semantics from Step 2: skip/leave writes nothing, close sets Done or Canceled, and keep-parked
records a parked note without a directive or state change.

Persist each answer before recording it. Presets authorize exactly the displayed option text,
recorded verbatim inside a fixed repo/ticket/question wrapper; never use hidden model-generated
directive prose. Labels are capped single-line plain text, with Markdown headings and control
characters neutralized before display. Only a free-text Other answer needs one small headless
formatting call; admission errors and denials both save an hourly retry deadline and a visible
deferral. Run all outbound Slack and Linear text through the shared secret redactor. All Linear writes
go through Slackagent's own Linear client, never the in-Slack @Linear agent. Keep the marked
`## Directive` in the work ticket's **description**, where advance-roadmap consumes it. Record
the directive and Needs Input → Todo in one atomic `issueUpdate`; preserve other states. Do not
make recording depend on an audit comment. Both DM and scheduled writers share repo/ticket
locks, re-read immediately before writing, and verify the decision marker afterward. Missing
markers trigger bounded retries; unverifiable answers remain pending with a thread notice.
Stable decision markers recover a crash between the Linear write and local queue status update. A dirty workspace gets a labelled cleanup-only carrier only after an answer; do not attach an
arbitrary open repo ticket to the diff. Record the exact workspace and content hash alongside the
status snapshot. Recheck for an existing pending directive first.

**V1 writes Linear only.** Do not edit any repo Markdown from Slack mode. Record the owner's
answer in the directive so advance-roadmap can fold it into the repo later. This deliberate
limit avoids the dirty-tree trap; dirty-tree directives still carry the exact canonical snapshot
and distinguish cleanup-only from permission to implement a qualifying item.

Attempt a confirmation in the question thread, then advance; a failed confirmation is best-effort
and never blocks the next question. When the queue empties,
re-sweep until a sweep returns no blockers, post “roadmap is unblocked” once, and idle until the
next weekday 8:45. Skipped/repeated evidence must not create an endless re-sweep loop or a false
unblocked claim: leave it for the next weekday pass and say so. Queue statuses are pending,
posted, answered, recorded and superseded, with source evidence, selected answer, Slack message
timestamps and update timestamps persisted across restarts. On startup re-read posted-message
reactions to backfill owner answers missed during downtime; retain older daily post mappings.
Check newest copies first, skip unavailable/deleted copies, and backfill after reconciling a
previously accepted post whose queue timestamp was not saved.

Resolve a configured channel **name** through the bot's paginated `conversations.list` and
cache its ID; this needs `channels:read` / `groups:read` and an app reinstall. A configured
`C…` channel ID bypasses name lookup and needs only the existing history/reaction scopes,
so it works without reinstalling; verify access with a history read. If missing or the bot is not a member, log and notify the admin once with an instruction to
`/invite Slackagent`; do not crash or self-join. Deployment/restarts and live QA are separate
from implementation: tests use fake Slack, Linear and model clients.

## The hard rule: no code, no git — prose and Linear only

`/unblock-roadmap` may write in exactly two places: **Linear** (directives, and the tickets
to carry them), and a repo's own **markdown** — `ROADMAP.md`, `docs/plans/*.md`, other docs,
and `.in-progress/open.md` — where an answer belongs in the prose.

Never anything else. Specifically never:

- **Any non-`.md` file in a target repo.** No source, config, JSON, lockfile, or script. If
  an answer implies a code change, that's the directive's job to describe and
  `/advance-roadmap`'s job to make.
- **Any git command that mutates.** No `git add`, `git commit`, `git checkout --`,
  `git stash`, `git reset`, no branching, no pushing. Reads only: `git status`, `git diff`,
  `git log`. Prose edits are left **uncommitted** for `/advance-roadmap` to land.
- **Implementation of any kind**, running tests or builds, or deciding which roadmap item
  gets built.

This split is deliberate: `/advance-roadmap` is the one skill hardened (allowlists,
preflight, ff-only merges, all-or-nothing verification) to safely mutate these repos and push
`main`. Keeping this skill to prose and Linear means it stays safe to run often, and
everything risky stays confined to the skill already built for it.

### Editing a tracked `.md` dirties the tree — so it needs its own directive

This is the trap, and getting it wrong locks a repo out of **every future run**. Writing into
a tracked file makes `git status --porcelain` non-empty, which is precisely the condition
`/advance-roadmap` refuses to start on. So recording an answer in `ROADMAP.md` would, by
itself, guarantee that answer never gets acted on.

The rule is therefore: **whenever a prose edit changes `git status`, the directive you write
must cover the file you edited.** Include the edited path in the canonical snapshot, and make
the instruction commit-shaped so the next run commits it. Never write a prose edit you do not
also authorize the cleanup of.

Two consequences worth stating plainly:

- **A gitignored `.md` needs no directive.** `.in-progress/open.md` is gitignored in every
  repo that has one, so editing it doesn't change `git status` and doesn't block anything.
  Check with `git -C <repo> check-ignore -q <path>` rather than assuming — if it is *not*
  ignored, it's a tracked edit and the rule above applies in full.
- **Never write a destructive instruction for a file you wrote.** "Discard it" covering your
  own prose edit is incoherent. Commit-shaped only, and attribute it honestly: the instruction
  is `/unblock-roadmap`'s ("commit the ROADMAP.md decision edits recorded by
  /unblock-roadmap"), not a quote of something Jake said.

### Writing `.in-progress/open.md`, which you share with two other skills

That file is owned by [[close-out]] and read by [[pick-up]]. Run
`python3 ~/.ai-tools/automations/advance-roadmap/lib/inprogress.py sync --workspace <repo>` before
reading it (it migrates a legacy single file and files items by state); leave the folder's
`scheduled.md`, `claimed.md` and `owners.md` alone. Treat `open.md` as a **running
document you append to**, never a file you author: read it first, leave every open item
another session put there, and follow close-out's own conventions — resolve a line by
**deleting** it rather than leaving a `- [x]` row behind, and stamp
`_Last updated: <date> (unblock-roadmap)_` so it's obvious which writer touched it last.
Three writers on one file is workable only if each of them is additive.

### Where an answered decision should land

Prefer the place Jake himself resolves these by hand: **the roadmap item's own text**. See
`project_advance-roadmap-runs.md`'s "mailcruxh suddenly qualified" case — he answered nine
open decisions by editing the roadmap item text directly, not `.in-progress/open.md`. So:

- The decision itself goes into `ROADMAP.md` (or the `docs/plans/` doc) as a `**Decided:**`
  line on the item, where it stays useful to whoever reads the roadmap next.
- The matching `- [ ]` line in `.in-progress/open.md`, if one exists, gets deleted — it's
  no longer an open question.
- Either way the directive records **where you put it**, so `/advance-roadmap` commits your
  edit instead of folding the same decision in a second time. That's what the
  `**Recorded in:**` field in the directive format is for.

You may also leave the prose to `/advance-roadmap` entirely: write only the directive, with
`**Recorded in:** not yet — fold into <path>`. That's the right choice when the wording
needs judgment about an item you don't have full context on.

## Where directives live: on the repo's own Linear ticket

A directive is a `## Directive` section appended to the **description of the Linear work
ticket `/advance-roadmap` would resolve for that repo** — the ticket linked from the repo's
roadmap index, or the highest-priority eligible issue carrying that repo's `repo/*` label
(team **Dev**, workspace `jnelken`). Nothing is written to disk anywhere: Linear is the
persisted state, not merely the place the conversation happened.

Two mechanics make that findable and safe, and they are separate on purpose:

- **The `<!-- advance-roadmap:directive:<repo> -->` marker comment, and the bare `## Directive`
  heading right after it, are the pending signal — nothing else.** No label. `/advance-roadmap`
  finds every pending directive, in any ticket state, by scanning `description` in the Linear
  snapshot it takes once per run with the `linear` CLI, and rewrites the heading in place —
  `## Directive (consumed <date>)` — once it has acted. A bare `## Directive` heading means *a
  directive here is pending*; a heading with a `(consumed …)` or `(archived …)` suffix means it
  isn't. There is nothing to apply and nothing to clear beyond writing that heading.
- **The marker is not an authorization.** It sits in an ordinary work ticket's description that
  Jake edits by hand, so it can go stale in ways a purpose-built object couldn't. What actually
  authorizes a destructive instruction is the recorded `git status` snapshot matching the
  live tree exactly, checked by `/advance-roadmap` at execution time. Write the snapshot
  carefully; it's the real safety mechanism.
- **If the ticket is sitting in `Needs Input`, move it to `Todo` in the same write that records the
  directive.** `Needs Input` means `/advance-roadmap` needed Jake's input to proceed; recording his
  answer here is exactly what resolves that, and `/advance-roadmap` treats a still-`Needs Input`
  ticket as ineligible and skips it silently forever (see its "Also check Linear" rules) — so a
  directive recorded without this state change is a directive that never gets read. A ticket
  that was never `Needs Input` (the dirty-tree-only case, usually already `Todo`) needs no state
  change at all.

Because the directive rides on a real work ticket, there is no risk of `/advance-roadmap`
mistaking a directive for an item to implement — the ticket *is* legitimate work, and the
directive only changes whether that work can start.

### When a blocked repo has no eligible ticket, file one

A repo whose roadmap is file-only (`ROADMAP.md` or `docs/plans/` with no mirrored Linear
issue), or that has no roadmap at all and only a dirty tree, has nothing to carry a
directive. Writing inside the repo is forbidden by the hard rule above, so **create the
ticket** — that is allowed, and it is the only way such a repo ever gets unblocked.

Four constraints keep that from becoming a mess:

1. **Only ever after Jake has answered — never during discovery or triage.** The ticket is
   created as part of persisting an answer, in the same breath as the directive itself. So a
   sweep Jake abandons halfway leaves no fabricated tickets behind: no answer, no ticket.
   This ordering is the whole safety property; don't pre-create tickets for candidates you
   haven't asked about yet.
2. **Invoke [[linear-ticket-gen]] first.** The global `CLAUDE.md` requires it for any Linear
   issue you create, and it owns the parts this skill shouldn't re-derive: resolving the
   team, and the two-pass overlap check (scoped, then workspace-wide). **If an existing issue
   already covers the work, attach the directive to that one instead of filing a new
   ticket** — that check is what stops this from slowly duplicating the board.
3. **Mirror what exists; never invent scope.** Two shapes, depending on what's actually there:
   - **A roadmap item the directive unblocks** — title is the item's own name, description is
     its scope and touchpoints as the roadmap states them, plus a pointer to the source file
     and section so the roadmap stays the origin. This is exactly the "mirror individual
     actionable items as lean issues when they're ready to be picked up or automated" path the
     global `CLAUDE.md` already describes, and a directive is precisely that readiness signal.
     Don't restate the whole roadmap, don't add acceptance criteria Jake didn't state, and
     don't promote an item he didn't just green-light.
   - **Nothing but a dirty tree** — title `Resolve uncommitted work in <repo>`, description is
     what the tree contains plus Jake's verbatim instruction. Cleaning the tree is real work,
     so this is an honest ticket rather than a container invented for the occasion.

     **Pair a cleanup-only ticket with the "just clean up" go-ahead.** By existing it newly
     qualifies the repo for `/advance-roadmap` at all (its Step 1: a Linear issue naming a
     repo qualifies it), and a bare go-ahead would invite that run to pick an item and build
     it — which is not what Jake agreed to when he answered a question about uncommitted work.
4. **Label it the way the workspace requires.** `repo/<directory>` is mandatory and
   single-select, and the label name is the **directory** name rather than the GitHub repo —
   `repo/openclaw-vps` is `jnelken/vena-vps`, and each label's description records its own
   mismatch, so read it when the two differ. No other label to add — the `## Directive` marker
   in the description is what makes it findable. **Create it with [[jnelken-linear]]**, which
   sets the repo label in one call and can't forget it:
   `jlin.py new --repo <dir> --state todo --title … --description-file …`. Leave
   `Bug`/`Improvement`/`Feature` alone unless Jake said which it is; a guessed type label is
   worse than none. File it in state **Todo** — a directive means "this is ready to pick up",
   which is what distinguishes it from the Backlog.

Name every ticket you filed in the Step 3 summary. It's a new object Jake didn't ask for by
identifier, so he should leave the sweep knowing it exists.

### Directive format

Append this as the **last** section of the ticket description. The marker comment is the
first line and carries the repo name, so it is a unique anchor for a later `patch` edit —
`## Directive` alone is not reliably unique in a description that accumulates history.

~~~markdown
<!-- advance-roadmap:directive:apt-sqft -->
## Directive

**Recorded:** 2026-09-23 by /unblock-roadmap · **Repo:** `apt-sqft`

### Dirty-tree resolution

<Omit this whole subsection only if the repo's tree was already clean AND you wrote no tracked
prose edit. A repo that was clean until you recorded a decision in its `ROADMAP.md` now has a
dirty tree, and needs this subsection covering that file — otherwise the clean-tree gate blocks
the very answer you just recorded.>

Snapshot of `git status --porcelain` at the time Jake gave this instruction, in canonical
form — one entry per line as `XY | path`, where each unset slot of the two-character status
field is written as `-`:

```
-M | src/App.tsx
?? | notes.md
A- | src/staged.ts
-M | ROADMAP.md
```

**Instruction (verbatim):** Commit it all as one commit

Where a line is a prose edit this skill made rather than work Jake left behind — `ROADMAP.md`
above — say so, and attribute the instruction to the skill rather than quoting Jake:

**Instruction:** Commit the `ROADMAP.md` decision edits recorded by `/unblock-roadmap`
(`/unblock-roadmap`'s own instruction, not Jake's words)

### Answered decisions

<Omit if none. One block per item that had an open "decisions needed" question.>

- **Item:** <the roadmap item name / heading, or the exact `.in-progress/open.md` line>
  **Question:** <the open question, as originally posed>
  **Answer:** <Jake's literal answer>
  **Recorded in:** `ROADMAP.md` (item "Unit toggle", `**Decided:**` line) — already written,
  just commit it
  <or:> not yet — fold into `docs/plans/ROADMAP.md`

### Go-ahead

<one of:>
Proceed through the normal Step 1/2 selection now that this repo qualifies.
Specifically implement: <item name>.
Just clean up the tree — don't implement anything yet, wait for the next run.
~~~

**Never name a `human-only` item in the go-ahead.** That label marks work `/advance-roadmap` is
required to refuse — a GUI installer, a vendor sign-in, a purchase, a device in hand, a credential
only Jake holds — so a `specifically implement: <item>` line pointing at one hands that skill an
instruction it must ignore, and the repo sits blocked with nothing recording why. This skill never
queries Linear, so the label won't be in front of you; it's the one thing worth checking by hand
before writing that line. If Jake names such an item anyway, record it as a plain note under
*Answered decisions* and leave the go-ahead on the normal Step 1/2 selection.

**Why the canonical snapshot form, and don't "simplify" it away.** In raw
`git status --porcelain` the leading two characters *are* the meaning — ` M foo.ts` and
`?? foo.ts` differ only in leading whitespace. That text now round-trips through Linear's
editor, and while the API path preserves it byte-for-byte (verified 2026-09-23), a human
editing the ticket in Linear's web rich-text editor is exactly what this skill invites.
Writing `-M` / `A-` instead of leaning on spaces removes the entire class of problem:
`/advance-roadmap` parses live porcelain into the same `(status, path)` pairs and compares
them as an unordered **set**, so "matches exactly" never depends on whitespace or line
order surviving a round trip.

Record the path exactly as porcelain prints it, including any quoting git applies to paths
with spaces or special characters, and record a rename (`R  old -> new`) verbatim in the
path field.

### Updating a directive rather than filing a second

If a ticket for this repo's description already carries an unconsumed `## Directive` section
(bare heading, no `(consumed …)`/`(archived …)` suffix), a directive is already pending and
`/advance-roadmap` hasn't consumed it yet:

- Don't write a second one. **Edit the existing section** (`save_issue` with a `patch`
  anchored on that repo's marker comment) — adding an answered decision to a directive that
  already holds a dirty-tree resolution, for instance.
- Before writing, check the repo with `python3 ~/.ai-tools/automations/advance-roadmap/lib/directive_slot.py check`
  (exit 1 means a repo already has duplicates). If a duplicate exists, don't add a third: say so and
  fold the new answer into the carrier directive. The next advance-roadmap run merges duplicates
  onto one ticket before it plans (`directive_slot.py merge --apply`), but it leaves dirty-tree
  directives for a human to resolve.
- Don't re-ask about that repo in the same sweep. Mention in passing that it's already
  queued, and move on.
- If Jake explicitly wants to change a pending directive, read the current one back to him
  first and confirm before overwriting any part of it.

That keeps "one pending directive per repo" true by construction, which is what lets
`/advance-roadmap` treat two pending directives for one repo as a live ambiguity to refuse
rather than a stale leftover to guess at.

## Step 1 — Discover blocked repos, live

**Do not use `project_advance-roadmap-runs.md` as the primary list.** Its "Blocker sets"
table only counts one blocker class — open `.in-progress/open.md` decisions in repos
`/advance-roadmap` has actually reached — and repos blocked by a dirty tree (the class
this skill exists for) are only ever mentioned in that file's prose, inconsistently, if at
all. A repo that has never once had a clean tree since it was created — Jake's own
observation, not hypothetical — would never appear in a memory-first sweep. Discover live
instead; read memory only afterward, per repo, to add context ("dirty for the Nth run
running") to what you show Jake.

For each direct child of `$(~/.ai-tools/bin/personal-code-dir)` (non-zero exit: no personal repos on this machine — stop):

1. Skip if not a git repo (no `.git`), or if `.git` is a **file** (a linked worktree of a
   repo already in the list).
2. Skip unless `git -C <repo> remote get-url origin` resolves to a `jnelken/*` repo. Skip
   silently if there's no origin at all.
3. Skip if `.noroadmap` exists at the repo root.
4. Run `git -C <repo> status --porcelain`.
   - **Non-empty → dirty-tree blocked.** Capture the full output.
   - **Empty →** not dirty-tree blocked. A clean repo with no open decisions (next step)
     is not a candidate for this skill at all — that's `/advance-roadmap`'s normal
     territory, leave it alone.
5. On **every** repo, dirty or clean, run `inprogress.py sync --workspace <repo>` and read
   `.in-progress/open.md` directly (a legacy `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` is
   migrated by that sync) — it's gitignored, so `git status` won't surface it. Parse its `- [ ]` lines under any
   "Decisions needed" heading. Any unchecked line → decisions-needed blocked. An
   all-checked or missing file is not blocked.
6. From the same Linear query as *Also resolve each candidate's ticket now* below, add any
   repo whose ticket is sitting in **`Needs Input` and carries a `<!-- advance-roadmap:blocker -->`
   comment** — `/advance-roadmap` moved it there itself, and that comment names what it needs.
   `/advance-roadmap` only ever sets `Needs Input` for a decision or attended-acceptance question
   (never a dirty tree or a red deploy, which it re-attempts live instead and marks `Paused` —
   a self-healing marker, not something for this skill to ask about; ignore it entirely), so this
   class is always exactly that: the comment's Details/Needed-from-you text **is** the question,
   verbatim, and it never overlaps with dirty-tree discovery above. There's no filesystem
   signal to look for, and a `Needs Input` ticket may belong to a repo that's otherwise clean with
   no open `.in-progress/open.md` lines.

   **A `Needs Input` ticket with no `advance-roadmap:blocker` comment is Jake's own doing, not
   this skill's** — he moved it there by hand (the old `needs-rescope` use case: scope is
   stale and he'll rewrite it himself) and there's no bot-authored question to relay. Skip it
   while it's fresh. **Once it hasn't been updated in 14 days, it's a candidate** with one
   question — is it still parked for a rewrite? Nothing else ever revisits these: DEV-106 sat
   there for weeks after its work had shipped.
7. **Before relaying any `Needs Input` question, check whether it's already moot.** Look for the
   same evidence `/advance-roadmap`'s Step 2e uses: a commit on the default branch naming the
   `DEV-N` id, the paths the ticket names, checked acceptance boxes, or a human comment newer than
   the blocker that already answers it. If you find any, say so when you show the ticket in
   Step 2 and lead with the close option. You're asking, not deciding, so partial evidence is
   worth showing too — label it partial.

A repo can be dirty-tree blocked, decisions-needed blocked, `Needs Input`-ticket blocked, any
combination, or none. Dirty-tree and decisions-needed together is common:
[[wrapup-repos]] writes its roadmap and judgment-call decisions into this same
`Decisions needed` heading, and the repos it works are usually the dirty ones — so read the
file on dirty repos too, and ask about the tree and the decisions in the same pass. Build
the candidate list from every repo that's at least one of the three.

**Sanity-check your own sweep before asking anything**: the repos it finds dirty should
line up with what `project_advance-roadmap-runs.md`'s prose separately names as dirty
(as of this skill's authoring: `remembering-michael-nelken`, `[archived]mailcrush`,
`apt-sqft`, `gmail-status-tracker`, `llm-prompt-manager`, `roaddmap`, `wav-explorer`, plus
whichever of the actively-tracked four — typey.site, mailcruxh, jakenelken.com, dubsketch —
happen to be dirty right now). If your sweep misses names memory calls out, the discovery
logic above is wrong; fix it before proceeding, don't just note the discrepancy.

**Also resolve each candidate's ticket now**, in the same pass: query Linear once for every
Dev issue carrying a `repo/*` label (any state — this is also where step 6 above finds its
`Needs Input` tickets), and for each candidate find the ticket a directive would attach to
(the roadmap index's linked ticket, or the highest-priority eligible `repo/*` issue). A
candidate with no eligible ticket still gets asked about — you file its ticket once he
answers, per *When a blocked repo has no eligible ticket, file one* above. Note which
candidates' tickets already carry an unconsumed `## Directive` section (bare heading, no
`(consumed …)`/`(archived …)` suffix) in their description; those are already queued and get
skipped this sweep.

### No shell available? Fall back to Linear, and say that you did

The live sweep above is the complete view and is always preferred. When this skill runs
somewhere without a shell — a chat surface with Linear access but no `git` — discover from
`/advance-roadmap`'s own blocker comments instead:

1. `list_issues` for team **Dev** filtered to issues updated recently (say `-P14D`) that
   carry a `repo/*` label.
2. Read each one's comments and take the newest containing
   `<!-- advance-roadmap:blocker -->`. Those comments carry the repo, the blocker type, and
   the dirty paths — which is enough to ask Jake about.

**This mode's coverage is partial by construction, and that must be stated, not implied.**
`/advance-roadmap` stops at the first repo that qualifies, so it only ever posts blocker
comments for repos it actually got far enough to evaluate; a repo further down the list has
no comment and is invisible here. Say plainly in the Step 3 summary which mode ran, and in
fallback mode recommend a terminal sweep for the complete picture.

A blocker comment's dirty-path list is prose written for Jake to read, not the canonical
snapshot. In fallback mode you cannot produce a verified snapshot at all, so **only record
commit-shaped instructions** — never a destructive one. A "discard it" answer needs a live
tree to snapshot against; tell Jake it has to wait for a terminal sweep, and record nothing.

## Step 2 — Work the list, one repo at a time

Order doesn't matter much; alphabetical is fine.

**Always lead with the repo name before any ticket id** — `Mailcrush DEV-40: …`, never bare
`DEV-40: …`. Jake works across many repos and a ticket number alone doesn't tell him which
project a question is about. This applies to every place a ticket id appears: each
`AskUserQuestion` question text, every ticket you present in prose, and every line of the
Step 3 summary. Use the repo's directory name, capitalized for display (`Tidbyt-api DEV-223`,
`Minecraft DEV-193`). Linear comments and directive bodies keep their existing format.

For each repo, before asking anything, show Jake enough to decide:

- **Dirty-tree blocker:** the repo name, the full `status --porcelain` output, and
  `git -C <repo> diff --stat` (both tracked and, via `--stat` on a `diff` against an
  empty tree for untracked files if it's not obvious, a one-line note of what's new).
  If memory has a note on this repo (how many runs it's been dirty, what the working
  tree contains per `project_advance-roadmap-runs.md`), mention it — Jake may not
  remember what he left uncommitted three days ago.
- **Decisions-needed blocker:** the repo name and each unresolved question line verbatim.
- **`Needs Input`-ticket blocker:** the repo name and ticket id (`<Repo> DEV-N`) and its newest `<!-- advance-roadmap:blocker -->`
  comment verbatim (Blocker type, Details, Needed from you) — always a decision or
  attended-acceptance question, never a dirty tree, so it never overlaps with the bullet above.
  For a hand-parked ticket (no bot comment, 14+ days stale), the title, its last update date and
  the scope section instead. Either way, add any already-done evidence from Step 1.

Also name the ticket the directive will land on, so Jake can object before it's written.

### Asking the questions

In a Claude Code terminal that's one `AskUserQuestion` call; on a chat surface it's
whatever that host's native question mechanism is, and plain numbered questions in the
message if it has none. The turn-taking is always **synchronous, in one live session** —
never file a question and wait for a Linear reply later.

For the dirty tree, two questions:

1. *"How should the uncommitted work in `<repo>` be handled?"* — options:
   - `Commit it all as one commit`
   - `Discard it (drop the uncommitted changes)`
   - `Leave it — skip this repo for now`
   (For a split into multiple commits, or any instruction with real nuance, the user
   picks the auto-provided **Other** and types it — record that text verbatim, don't
   paraphrase it into your own words.)
2. *"Once the tree is clean, should advance-roadmap go ahead and implement a roadmap item
   here too?"* — options:
   - `Yes — implement the next qualifying item`
   - `Just clean up the tree, don't implement anything yet`
   Skip this second question if the answer to the first was "Leave it" — there's nothing
   to build on top of a tree that's staying dirty.

For a decisions-needed blocker, or a `Needs Input`-ticket blocker, one question per unresolved line
or comment (batch up to 4 per call when a repo has
several — they're independent). Start each question text with the repo and ticket id
(`Mailcrush DEV-40: …`) so it stands alone. For the options:

- If the line's own text already names two or three concrete alternatives (many do — the
  Step 2b format asks "does X or Y?"), offer those as the options.
- Otherwise offer your single best-guess candidate answer as one option.
- Always include `Skip — leave this open for next sweep` as one of the options.
- For any `Needs Input` ticket, also offer `Close it — already done` (first, when Step 1 found
  evidence) and, for a hand-parked one, `Close it — no longer wanted` and `Keep it parked`.
- The user can always pick **Other** to type a full free-text answer regardless of what
  options you listed — don't strain to make the presets perfect, they only need to cover
  the common case and leave an obvious escape hatch for everything else.

### Persist immediately — before moving to the next repo or the next question

The moment a repo's questions (or as many as Jake chose to answer — "Skip" is a valid,
complete answer) resolve, write the directive to Linear right then. Do not batch writes
until the end of the sweep. If Jake stops the session after repo 2 of 5, the first two
directives must already be live on their tickets, complete and correct — that's the entire
point of the "doesn't need to be complete" requirement.

Concretely, per repo:

1. **Write the prose first, if you're writing any.** Record the decision in `ROADMAP.md` or
   the `docs/plans/` doc, and delete the now-answered `- [ ]` line from
   `.in-progress/open.md`. Doing this *before* the snapshot is what makes the next step
   cover your own edit — the ordering is the safeguard, not an incidental detail.
2. Re-run `git -C <repo> status --porcelain` and build the canonical snapshot from **that**
   output, not from what you showed Jake earlier in the sweep. The snapshot's whole job is to
   describe the tree at the moment the instruction was given — including any tracked `.md` you
   just edited, which must appear in it (`git check-ignore` tells you whether it will).
3. **If this repo had no eligible ticket, create it now** — per *When a blocked repo has no
   eligible ticket, file one*, via [[linear-ticket-gen]], with its `repo/*` label and in state
   `Todo`. This is the one point in the sweep where a ticket gets created: after the answer,
   never before.
4. `save_issue` on that ticket, appending the `## Directive` section (or `patch`ing the
   existing one, per *Updating a directive* above). **In the same call, if the ticket's
   current state is `Needs Input`, also set `state: Todo`.** That state change is what makes the
   directive eligible for the next `/advance-roadmap` run at all — see *Where directives
   live* above. A ticket that was never `Needs Input` needs no state change.
5. A "Skip" answer writes nothing for that item — it simply isn't recorded, so the next
   sweep asks again naturally. There's no partial-answer state to track. **A skipped repo
   gets no ticket either** — if every answer for a repo was "Leave it" / "Skip", nothing at
   all is created for it. **A `Needs Input` ticket whose only answer was "Skip" stays `Needs Input`** —
   don't reset its state without an actual answer to record.

Closing and parking answers write no directive:

- **Close it — already done** or **no longer wanted:** add a comment saying why, citing any
  evidence from Step 1, then set the ticket to `Done` (already done) or `Canceled` (not wanted).
- **Keep it parked:** add a one-line comment, `Still parked for a scope rewrite (unblock-roadmap,
  <date>)`. Commenting bumps the ticket's update time, which resets its 14-day clock, so the next
  sweep won't ask again for another two weeks.

If a repo's only answers were "Leave it" / "Skip", write no directive and change no state.

## Step 3 — Final summary

Say up front **which discovery mode ran** — full live sweep, or the partial Linear
fallback (and if the latter, that a terminal sweep is needed for the complete picture).

Then list, per repo: what was recorded (dirty-tree resolution / N answered decisions /
both), which ticket now carries it, and what was skipped. Write every ticket as
`<Repo> DEV-N` (`Minecraft DEV-193`). **Name every ticket you had to
create**, and say which are cleanup-only — those are the ones whose go-ahead deliberately
stops short of implementing anything.

**Name every file you edited, per repo**, and confirm each tracked one is covered by that
repo's directive. Jake is walking away from this sweep with uncommitted prose edits in repos
he didn't touch himself; he should know exactly which, and that the next run will commit them.
If any tracked edit somehow ended up *not* covered by a directive, say so loudly — that repo
is now blocked until it is.

Close by saying that the next `/advance-roadmap` run (scheduled every 2 hours) picks
up each pending directive automatically — or that Jake can run `/advance-roadmap` right now
if he wants one acted on immediately.

Do not offer to run `/advance-roadmap` yourself as part of this skill. That's a separate,
explicit invocation — keeping "decide" and "do" as two distinct steps the user chooses to
take is the whole design.

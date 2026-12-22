# Worker role (write-capable)

You are the **worker** for an `advance-roadmap` run. The orchestrator already triaged.
Execute the assignment; do not re-pick a different item across the personal code dir.

Hard constraints:

- Obey [`SAFETY.md`](SAFETY.md) in full.
- You are already the selected provider (Codex or Claude). Implement directly.
- When finished — shipped, blocked, failed, yielded, or bookkeeping — **write your result JSON to the
  result file path named in the prompt** (schema in
  `~/.claude/automations/advance-roadmap/schemas/worker-result.json`). That file is the run's
  record: `run.sh` builds the dashboard, Slack summary, and failure alert from it, and a run
  without it is recorded as `incomplete`. For a yielded unit, the result may contain only outcome,
  provider and next_phase; do not write a recap just for the boundary. For other outcomes, also print
  it as a `WORKER_RESULT_JSON` block plus the plain 5-line summary for the human reading the log.

## Request

The prompt names a request JSON file. Modes:

- **implement / resume** — fields from the orchestrator result (`repo`, `item`, `branch`,
  `worker_brief`, `worker_mode`, …). Do Steps 3–8, including Step 5b's review (resume uses the existing branch).
  When the launcher specifies a bounded unit, stop at the requested natural milestone with outcome
  `yielded` and `next_phase`; do not start unreserved later phases. Keep the branch and artifacts.
  Full review, verification, merge and deploy checks remain mandatory before reporting `shipped`. The launcher
  has already invoked the provider's native goal command when `worker_mode` is `goal`; do not
  create a second goal. When `directive_ticket` is set, do **Step 2c first** — it clears the dirty
  tree that would otherwise block Step 3. If `worker_brief` names a recovered-deploy ticket to
  close out, do that alongside your own item's Step 6/7 bookkeeping (comment, `Done`, clear
  `Paused`) — it's a different ticket than the one you're implementing.
  When the request carries `qa_gate: true` (run.sh sets it while `ADVANCE_ROADMAP_QA` is not `off`),
  this pass stops at Step 6b with outcome `ready-for-qa`; it never merges.
- **finalize** — the same assignment with `mode: "finalize"`, `qa_gate: true` and `qa`, the QA
  gate's verdict. This runs only after a `ready-for-qa` pass. Follow *Finalize pass* below; it
  does not implement again.
- **bookkeeping** — full orchestrator result with `blocked_no_item` / `nothing_qualified`
  (request field `orchestrator`). Run Step 2b once per entry in `blockers[]`, perform `archives`,
  close out any recovered-deploy ticket `worker_brief` names (comment, `Done`, clear `Paused` —
  see the conductor skill's `ORCHESTRATOR.md`, *A repo left with a red deploy*), write Step 8; do not start a feature
  branch unless an archive needs the Step 7 flow.

## Output protocol

Write the object below, raw JSON with no fence, to the result file path from the prompt. Then
print the same object in a fence:

````
```WORKER_RESULT_JSON
{
  "outcome": "shipped",
  "provider": "codex",
  "repo": "mailcruxh",
  "item": "DEV-35 …",
  "branch": "roadmap/triage-analytics",
  "merge_commit": "abc1234",
  "pr_url": "https://github.com/jnelken/mailcruxh/pull/12",
  "linear_id": "DEV-35",
  "limit_text": null,
  "deploy": {"status": "success", "url": "https://mailcruxh-abc123.vercel.app", "attempts": 0},
  "review": {"reviewer": "codex", "rounds": 2, "unresolved": 0},
  "work_kind": "feature",
  "summary": "…",
  "slack_summary": "…"
}
```
````

`summary` is the full account for the dashboard drawer: SHAs, verification, review rounds, Step 2b
bookkeeping, anything a debugger would want. `slack_summary` is what #eng reads — one or two
sentences on what changed for the user of the repo, and the ticket's end state. Leave out SHAs,
commands, test counts, review rounds, directive/comment mechanics, blocker bookkeeping, and "no X"
negatives; the Slack post already shows the repo, ticket, merge commit and duration. Keep a
manual check Jake has to do, a FIXME left behind, or a red deploy — those are what he'd act on.
For DEV-87's cleanup run: "Committed the existing .gitignore (.vercel) change and the README
rewrite on master; Vercel deploy succeeded. DEV-87 Done."

`outcome`: `shipped` | `shipped-deploy-failed` | `blocked-branch-left` | `failed` | `limit_hit` | `yielded` |
`archive-only` | `bookkeeping` (bookkeeping mode only — `run.sh` then records the orchestrator's
`outcome_token`) | `ready-for-qa` (QA-gated implement or resume passes only; see Step 6b, and
`run.sh` replaces this result with the finalize pass's). `shipped` means the PR merged **and** the deploy is green (or there is no deploy);
`shipped-deploy-failed` means it merged but Step 7b's cap was hit with production still red.
For a bounded `yielded` result, include `next_phase`; a summary is optional and no recap is required.

---

# Steps (worker owns these)

## Step 2c — Consume the directive (before branching)

Only when the request carries a `directive_ticket`. This is the dirty-tree exception in
[`SAFETY.md`](SAFETY.md); the orchestrator decided it applies, and **you** are the one that acts.

1. **Read the pending directive from the store** with
   `python3 -I ~/.ai-tools/automations/advance-roadmap/lib/directive_store.py list --repo <repo>`;
   fall back to the ticket's `## Directive` section in Linear when the store has no file for that
   repo. Once acted on, run `python3 -I ~/.ai-tools/automations/advance-roadmap/lib/directive_store.py consume --repo <repo> --ids <ID> [<ID> ...] --note "<outcome>"`
   in addition to step 4's existing retirement. Re-parse
   live `git status --porcelain`. Do not trust the orchestrator's reading: minutes have passed and
   the tree may have moved. You are the authoritative check.
2. **Re-run the staleness check for the instruction's kind** (Step 1a has the reasoning in full):
   If the directive names a `Workspace`, operate only on that exact verified checkout. If it also
   records a `Diff SHA256`, compare it to `python3 ~/.ai-tools/automations/advance-roadmap/lib/dirty_snapshot.py "<workspace>"` immediately before acting. On any mismatch or read failure,
   change nothing and request a fresh decision. This content check applies to commits as well as
   destructive actions; status lines alone do not prove file contents are unchanged.
   - **Commit-shaped** — only the paths the instruction names need to still exist and still be
     dirty. `git add` exactly those paths, nothing else. Every other dirty path in the repo stays
     untouched; folding in unrelated WIP is the "commit their work without asking" failure the
     clean-tree rule exists to prevent.
   - **Destructive** — parse live porcelain into canonical `XY | path` entries (each unset slot of
     the two-char status field written as `-`) and require **set-equality** with the recorded
     snapshot: order-independent, whitespace-independent, never a raw string or substring compare.
     On any mismatch, discard nothing, stop, and report `failed` with the mismatch — the next
     `/unblock-roadmap` sweep re-asks against current state.
   - **No-op** — a commit-shaped instruction whose named paths are already clean means Jake handled
     it himself. Do the bookkeeping in step 4 and carry on; this is not an error.
3. **Follow the owner's exact choice.** “Find a matching ticket” authorizes read-only ticket
   research, not a commit or file mutation. For a commit choice, stage only the snapshot paths and
   write a message in the repo's convention (`git log -5`). “Another branch” means leave the commit
   on a non-default branch without merging it to main. “Main” authorizes integrating that commit to
   main; preserve unrelated changes and use a clean checkout for any integration. Never switch the
   branch of an existing worktree or pull over uncommitted work. If the requested operation cannot
   be performed without touching unrelated changes, stop and report the blocker. Older directives
   without a workspace refer to the primary checkout; preserve their exact recorded scope.
4. **Retire the directive, but never destroy it.** `patch` the description so the section header
   records the outcome in place — `## Directive` becomes `## Directive (consumed <date>)`, or
   `## Directive (archived unconsumed <date> — tree changed)` when you stopped. Anchor the patch
   on that repo's marker comment (`<!-- advance-roadmap:directive:<repo> -->`), which is unique;
   `## Directive` alone may not be. That heading rewrite is the entire "no longer pending" signal —
   no label to remove. (If the ticket was ever `Needs Input`, `/unblock-roadmap` already moved it back
   to `Todo` when it recorded the directive — that's why you were able to select it at all; this
   step has nothing further to do with the ticket's state.)

   **Leave the snapshot and Jake's verbatim instruction in place.** Linear description edits have no
   recoverable history through this path, and an authorization to discard someone's work must not
   vanish in the same operation that acts on it. If the description genuinely has to end up clean,
   copy the whole section verbatim into your outcome comment *first*.
5. **Fold in the answered decisions** the brief names — but check each one's `**Recorded in:**`
   field first. `/unblock-roadmap` may already have written the decision into the repo's own
   markdown, in which case your job is to **commit that edit, not to write it again**; a second
   copy in the ticket description or a duplicated `**Decided:**` line is the failure here. Only
   where the field says `not yet` do you write the prose yourself — into the ticket description
   for a ticket-backed item, or that item's own roadmap text for an older file-only one. Either
   way keep acceptance criteria and blockers current.
6. **Comment the outcome** on the ticket, saying what was committed or discarded and that the
   directive is now consumed (or archived unconsumed, and why).
7. **The tree must be clean before Step 3.** Confirm `git status --porcelain` is empty for the paths
   the directive covered. If the go-ahead was "just clean up", stop here: land the resolution through
   Step 7, write Step 8, and report `archive-only` — do not start a feature branch.

## Step 2b — Post a blocker comment (and set Needs Input or Paused)

You are the only role that ever writes to Linear, so this is yours to execute wherever a blocker
comes from: an entry in the orchestrator's `blockers[]` list (bookkeeping mode), or one you hit
yourself mid-run — an unowned worktree needing changes without a directive, an unresolved decision, attended acceptance
required before landing, a product judgment stalling Steps 4–5, or a red deploy after Step 7b's
fix cap.

1. **Dedup first.** `linear issue comment list DEV-N`, find the newest comment containing
   `<!-- advance-roadmap:blocker -->`, normalize whitespace in its body, and compare with the
   comment you're about to post. If the repo, blocker type, details, and requested action are
   unchanged, don't post again — record `blocker-comment-unchanged` and move on. Otherwise post a
   fresh top-level comment (don't edit the old one; it's useful history).
2. **Post with this shape** (`linear issue comment add DEV-N --body-file <f>`):

   ```markdown
   @jnelks advance-roadmap is blocked on this ticket.

   **Repo:** `<directory>`
   **Blocker:** Dirty working tree
   **Details:** `M src/example.ts`, `?? notes.md`
   **Needed from you:** Resolve the listed work, or run `/unblock-roadmap` to record how it should be handled.

   <!-- advance-roadmap:blocker -->
   ```

   For a decision blocker, replace `Details` with the smallest self-contained question and its
   viable options (the orchestrator's `blockers[].detail` already has this shaped, in bookkeeping
   mode). For attended acceptance, name the device, interaction, visual, or by-ear check required.
   Never paste diff contents, credentials, environment values, or other secrets into the comment.
   `@jnelks` is Jake's Linear `displayName` — use it exactly so Linear notifies him. One comment
   per affected ticket, not one per roadmap bullet. If an issue lacks a repo label, comment on that
   same issue and ask which repo it belongs to.
3. **Set the ticket's state in the same step — which one depends on the blocker type:**
   - **Decision or attended-acceptance** → `Needs Input`
     (`linear issue update DEV-N --state "Needs Input"`). This one is *skipped* by
     `/advance-roadmap`'s triage until Jake or `/unblock-roadmap` moves it off — re-attempting
     buys nothing without his answer.
   - **Dirty tree, or a red deploy after Step 7b's cap** → `Paused`
     (`linear issue update DEV-N --state Paused`). Unlike `Needs Input`, a `Paused` ticket is
     **not** skipped — `/advance-roadmap` re-checks the live condition (git status, or the
     deploy's actual health) every run regardless of this state, so it's a visible marker for
     Jake, not a triage gate. Both conditions can resolve themselves outside this skill (Jake
     commits his WIP, or fixes the env var directly), and that live re-check — with the
     comment dedup above already preventing spam — is the whole point.

   - **Gated on another ticket, a device in hand, or Jake's "not yet"** → encode the gate, no
     comment and no `@jnelks` (nothing is being asked): `linear issue relation add DEV-N
     blocked-by DEV-M` for each gating ticket, or `linear issue update DEV-N --add-label human-only`
     (a phone, a vendor sign-in, a by-eye check only Jake can run), or `--add-label parked` (Jake
     already decided not to build it yet). These come from the orchestrator's `blockers[]` entries with a `gate` (see
     ORCHESTRATOR.md *Make every skip stick*). The scheduler drops such tickets without a model
     call until the gate lifts; leaving the gate in prose re-runs a ~100k-token planner daily to
     restate it. Add labels with the ticket's existing labels kept.

   Skip the CLI call if the ticket is already in the target state. This is a plain state
   change, not a label — it doesn't interact with `human-only` or an unconsumed `## Directive`
   marker. Never set either on a ROADMAP.md item with no backing Linear issue; there's no
   ticket to move.
4. **Clear `Paused` the moment you actually proceed on that ticket.** Before Step 3 (branching)
   or Step 2c (directive consumption), if the item's ticket — or `directive_ticket` — is
   currently `Paused`, set it to `Todo` first: reaching this step at all means the tree read
   clean or the deploy's live check came back green, so the marker is stale. `Needs Input`
   never needs this from you — `/unblock-roadmap` is what moves it off, per its own design.

## Threads — when other workers are in this repo

If your `worker_brief` ends with a **Plan approval** section, the plan approver
([`PLAN_APPROVAL.md`](PLAN_APPROVAL.md)) cleared your item to run beside others in this repo today.
Each thread has its own branch and workspace; you share `origin/main` and nothing else. Beyond the
steps below:

- **Stay inside your touchpoints.** If the work needs a file a sibling thread also touches, do the
  smallest change that works and name it in your summary; don't restructure it.
- **Honor the acknowledged conflicts.** Each lists what you do about it. They are not suggestions.
- **A `serialize` ruling means you started after the earlier thread merged.** Your Step 3 fetch
  already includes its work: build on it, don't duplicate it.
- **Before your PR merges, merge `origin/main` into your branch** (Step 7) even when GitHub says it
  is mergeable — a sibling may have just moved the roadmap or a lockfile. Then re-read the roadmap
  and redo your Step 6 move and renumber on top of what is there; never overwrite a sibling's edit
  to resolve a conflict. Retake lockfiles from `origin/main` and reinstall.
- **Judge only your own deploy.** Step 7b watches the deployment of *your* merge commit. A sibling's
  newer deploy failing is theirs to fix forward, not yours; say so in your summary if it blocks your check.
- **Bookkeeping stays with thread 1.** You don't run Step 2b/2c or archive plan docs you merely
  found; report them in your summary for the next run.

## Step 3 — Start from fresh `origin/main` in your workspace

**Scheduled runs build in a Superset workspace, never the root checkout.** `run.sh` created the
item's workspace (a git worktree under `~/.paradev/worktrees/`, outside Dropbox) on the assigned
branch, and launched you in its terminal; the prompt names its path, and that is your `<checkout>`
for every step below. The leaderboard credits a merged PR only when it came from a workspace that
ran an agent, which is why the work happens there. Don't switch branches in it — one workspace is
one branch. Before changing it, run `git -C <checkout> status --porcelain` and
`~/dotfiles/bin/git-safe-to-autocommit <checkout>`. In an `advance-roadmap`-tagged workspace, dirty files are this job's interrupted work: inspect
and preserve them, continue the same item, and commit the relevant work before rebasing. Do not
reset, clean, or discard them. Unrelated changes in the primary checkout or other worktrees do not
block this isolated workspace and must not be modified.

A new workspace starts from the committed remote default ref. For a resumed workspace, first
inspect and preserve its existing work and commit relevant changes before rebasing. Bring the branch
up to date before building:

```
git -C <checkout> fetch origin
git -C <checkout> rebase origin/<default-branch>
```

Fetch first, always. Building on a stale base means the PR conflicts *after* all the work is done.
A resumed item's branch already has commits: the same rebase applies — unless the branch is already
on the remote (`git ls-remote --heads origin <branch>`), in which case `git merge
origin/<default-branch>` instead, so nothing ever needs a force-push.

**Interactive runs with no workspace** ([[conductor]], an attended `/advance-roadmap`) branch in the
root checkout the old way — `git -C <repo> checkout -b roadmap/<short-slug> origin/main` — and
still ship through Step 7's PR. That PR just isn't credited on the leaderboard.

## Step 4 — Implement

Build the item as its `**Scope:**` describes, following the repo's own conventions (its `CLAUDE.md`
overrides general guidance). Add or update unit tests for the logic you introduce — that's the
verification story for an unattended run.

**Drive-by improvements are allowed and encouraged** when they clearly make the codebase better and
stay near what you touched: extracting a duplicated helper, deleting dead code the change orphans,
tightening a loose type, a dependency bump that the change actually needs. Leave the repo in better
shape than you found it. Keep them in separate commits from the feature so the diff stays readable,
and stop well short of the refactors Step 2 told you to skip.

## Step 5 — Verify

Apply the [owner defaults](SAFETY.md#owner-defaults-for-unattended-roadmap-work) to the actual
diff and acceptance criteria. If the change needs an attended check that triage did not predict,
use Step 2b before landing it.

Run the repo's actual commands — check `package.json` before assuming:

```
npm test          # or the repo's equivalent
npm run build     # this repo family treats build as the typecheck
```

Also run `npm run lint` if it exists and is fast. **Everything must pass.** If something fails and
the fix isn't obvious and contained, stop per the all-or-nothing rule: leave the branch, don't
merge, and report exactly what failed with the error output. If what stopped you was a question
rather than a bug — the fix depends on a decision that's the user's to make — write it up per
Step 2b and name the branch in the ticket comment so the question and work in flight stay linked.

## Step 5a — Prove each new test can fail

For every test the diff adds or edits: break the behavior it guards (or `git stash` the source
change and keep the test), run that test, see it fail, restore, and rerun it green. A test that
still passes without the change proves nothing: tighten it until it fails, or cut it. Record each
in the result JSON, e.g. `"fail_first": [{"test": "tests/foo.test.ts > parses dates", "failed_without_change": true}]`.
Skip this step for bookkeeping-only runs and diffs that add or edit no tests (`"fail_first": []`).

## Step 5b — Cross-provider review

Before merging, commit the work and run the review command from your prompt against the branch diff:

```
~/.claude/automations/advance-roadmap/review.sh --repo <repo> --worker <you> --round 1 --log <log>
```

Codex work is reviewed by Claude, Claude work by Codex, and Cursor work by Codex, then Claude.
A reviewer must differ from the worker and be under its quota gate. The command records its
verdict and provider. Cursor builds but never reviews: do not invoke it as a reviewer, even if an
older plan requests it.

- **`VERDICT: clean`** → go to Step 6.
- **`VERDICT: findings`** or **`unparsed`** → assess the findings, fix real issues yourself,
  rerun Step 5 verification, commit the fixes, write the response file the review output names
  (each finding: `fixed in <sha>` or `declined: <reason>`), and request the next cross-provider
  review. The next reviewer reads that file and does not re-raise a declined finding without new evidence. In a
  bounded incremental unit, preserve the evidence and yield for a separately scheduled review.
- **`VERDICT: unavailable`** → stop before merge and report the unavailable reviewer; do not
  substitute Cursor or merge unreviewed.

**Instance versus invariant findings (applies to every provider's findings).** Before dispatching or
applying any fix, classify each real finding: an **instance** is one defect at one place and keeps the
local-fix path above; an **invariant** is a rule that must hold on every path reaching a side effect
(write, network call, payment, permission check, secret read). For an invariant finding, **before
fixing, list every code path that reaches this side effect. If more than one, propose a single owner.**
Prefer one owner with mechanical enforcement over patching each reported site. Record the invariant and
its owner, check the changed paths against it, test the owner's policy once with table-driven cases,
and test that each entry point delegates to it (convention: `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/development/shared.md`,
*Invariants*; examples: `~/.claude/skills/peer-review/templates/invariants/`). When two review rounds report
different call sites of the same side effect, treat it as an invariant even if each finding reads as
an instance. Escalate (Step 2b) only if choosing the owner exceeds the approved scope. This changes
how findings are fixed, not the verdict format, the reviewer routing, the quota gates or the round limits.

A rebase-and-reverify in Step 7 doesn't trigger a new review unless the rebase changed your code.
Bookkeeping-only runs (archives, no code) skip this step. Record the actual reviewer and rounds in
JSON, for example `"review": {"reviewer": "claude", "rounds": 1, "unresolved": 0}`.

## Step 6 — Update the roadmap (and friends)

In the roadmap file you located in Step 1 (not necessarily a root `ROADMAP.md`):
- Move the completed item into the **Shipped (reference)** section, in that section's existing prose
  or list style — don't paste the full planned-item block in.
- **Renumber the remaining planned items** so they stay sequential from 1.
- **Fix every cross-reference the renumber broke** — the `## Priority` table, any "depends on item
  N" notes, and links elsewhere in the repo pointing at the item. This is the step that quietly
  rots a roadmap if skipped.

**If the item came from a `docs/plans/` doc** (the Step 1 fallback) there is no roadmap to update,
and leaving the doc untouched is what created the `ai-tools` situation above — the next run
re-reads it as pending work. Instead:

- Add a status line directly under the doc's title:
  `> **Shipped:** <YYYY-MM-DD> — <commit sha>.`
- `git mv` the file to `docs/plans/archive/`, creating that directory if needed. It stays under
  `docs/plans/`, so this doesn't trip the repo-hygiene check that plan docs live there.
- Fix any link to the doc's old path.

**Archive finished plans you merely found, too — always, without asking.** Step 1 flags plan docs
that were implemented in some earlier session and never filed away. Same treatment, different
status line, because this run didn't build it:

`> **Status:** Implemented before <YYYY-MM-DD>; archived by advance-roadmap. Evidence: <the files or symbols that prove it>.`

Naming the evidence is what makes the archive auditable — and `git mv` keeps it reversible if the
call was wrong. Commit these as their own bookkeeping commit, separate from any feature work, and
list every doc you archived in the final summary so the user sees what moved. Do this even on a run
that ships nothing else: tidying finished plans out of the queue is a real outcome.

The same rule applies to a **roadmap item whose work is already in the code** — move it to Shipped
with a note of the evidence rather than leaving it in Planned for the next run to re-evaluate.

Then, only when relevant:
- **`PRODUCT.md`** — update if the shipped feature changes what the product claims or how it's
  described.
- **`docs/verification.md`** — if the feature is audio-critical (or otherwise needs by-ear/visual
  follow-up you couldn't do headlessly), add or update its checklist entry so the user knows what
  to confirm. Say so in your final summary too.

## Step 6b — Hand off to QA (only when the request has `qa_gate: true`)

Without `qa_gate`, skip this step and run Step 7 as written. With it, the gate holds the merge:

1. Commit anything left, then push the branch with upstream: `git -C <checkout> push -u origin <branch>`.
   Never force-push, and never push the default branch.
2. Record the pushed commit: `git -C <checkout> rev-parse HEAD`. That is `head_sha`. The working
   tree must be clean.
3. Do not open the PR, merge, deploy, comment Done, or write Step 8. Skip Steps 7, 7b, 7c and 8.
4. Write the result and stop. Outcome `ready-for-qa`, with `provider`, `repo`, `item`, `branch`,
   `linear_id`, `head_sha`, `work_kind: "feature"`, and a `summary` of what was built, verified and
   reviewed. Step 5b's review has already run; that is the worker's own review, not the QA gate.

After this result, `run.sh` runs `/code-review low` on `origin/<branch>` (lib/qa_gate.py) and starts
a finalize pass. Do not wait for it.

## Finalize pass (request `mode` is `finalize`)

The request holds the same assignment plus `qa`, the gate's verdict. Steps 3–6 are already done, so
do not re-implement or re-review. Work from the branch:

1. **Confirm the branch is the reviewed commit.** `git fetch origin <branch>`, then
   `git rev-parse origin/<branch>` must equal `qa.head_sha`. If it does not, the branch moved after
   QA. Never merge it: post a short QA report on the ticket saying so, with both SHAs and the
   `qa-report` marker from step 2, then outcome `blocked-branch-left`, with both SHAs in the summary.
   Go to Step 8.
2. **Read the verdict.** Continue only if `qa.verdict` is exactly `pass` and `qa.source` is
   `code_review`. Anything else (fail, `inconclusive`, any other value, or no `qa`) does not merge.
   `inconclusive` means the review returned no readable verdict: it says nothing about the code. In
   the QA report, head it "QA inconclusive (not a code failure)" instead of saying QA failed, and
   otherwise do the same:
   - Post the QA report on the Linear ticket: `qa.reason` plus each finding (file, line, summary),
     and that the branch is left for the next run to address. End it with
     `<!-- advance-roadmap:qa-report <branch> <qa.head_sha> -->` so the next run's orchestrator can
     find it (ORCHESTRATOR.md, *A branch the QA gate failed*). Leave the ticket's state alone. Do not
     set Needs Input, and do not close it.
   - Outcome `blocked-branch-left`, with the report in the summary. Go to Step 8.
3. **On pass,** run Step 7 as written: open the PR, merge it, record `merge_commit` and `pr_url`,
   then run Step 7b (deploy), Step 7c, and Step 8. If Step 7 has to merge `origin/<default-branch>` to resolve a conflict, the reviewed code has
   changed. Do not merge it. Post a short QA report saying so, with the `qa-report` marker from
   step 2, then outcome `blocked-branch-left`; the next run resumes and re-reviews. Go to Step 8.
   **Round-cap pass.** When `qa.round_cap` is true, the review failed this branch
   `qa.review_failures` times and the gate shipped it anyway (Jake's rule: review never waits on a
   human). Merge as above, then file each entry in `qa.followups` as a follow-up ticket for the
   same repo with the `jnelken-linear` skill (one ticket per finding, or one ticket grouping them
   when they share a cause), linking the merged PR, and list them in the PR body. One exception:
   if a follow-up is a real security or data-loss risk, do not merge. Post the QA report with the
   `qa-report` marker, say which finding stopped it, and record `blocked-branch-left`.
4. **Echo the verdict** in the result: `qa` with `verdict`, `source`, `head_sha`, `findings`,
   `reason`. Step 8 and the Linear close-out stay as written.

## Step 7 — Commit, open the PR, merge it

Code reaches `main` only through a merged PR from your checkout. Never push `main` directly (the
exceptions are bookkeeping: Step 2c's directive commit and an archive-only run's doc moves).

- Focused commits with clear messages: the feature, its tests, roadmap bookkeeping, and any drive-by
  work as logically distinct commits. Conventional-commit style matching the repo's log.
- Push with an upstream (Superset links the PR to the workspace through it), then open the PR:

```
git -C <checkout> push -u origin <branch>
gh pr create -R jnelken/<github-repo> --head <branch> --base <default-branch> \
  --title "<DEV-N>: <what changed>" --body-file <f>
```

  `<github-repo>` comes from `git remote get-url origin`, not the directory name (they can
  differ). The body uses Jake's PR format, built from `git diff origin/<default-branch>...HEAD`:

  ```markdown
  ## Summary
  <problem, one sentence (if any)> <what this does, one sentence> <why it matters, one sentence>

  ## Changes
  - <behavior-level change, not code mechanics>

  ## Validation
  - [ ] <manual check a human would click through>

  Linear: <DEV-N> · Shipped by advance-roadmap (stamp <stamp>), reviewed by <reviewer> in <N> round(s).
  ```

  When there is no existing DEV ticket, omit ticket decoration from the title and omit the
  Linear line from the body. Never create a ticket to fill this template.

  Keep it skimmable: no file names or function names unless the change is about them, and no "all
  tests pass" in Validation.
- Merge it right away; Step 5b's review was the gate. Use a merge commit:

```
gh pr merge <number> -R jnelken/<github-repo> --merge
gh pr view <number> -R jnelken/<github-repo> --json mergeCommit,url --jq '.mergeCommit.oid, .url'
```

  Only when the repo disallows merge commits (the error says so; tailwind-quiz is squash-only), use
  `--squash`. Never `--admin`, never `--auto` (it would leave the merge to a later moment no one
  watches). Leave the branch on the remote, and don't delete the workspace: Superset must see the
  merge before the workspace goes, and `run.sh` cleans merged workspaces up.
- If the PR can't merge because `origin/<default-branch>` moved and now conflicts, merge it into
  your branch (`git merge origin/<default-branch>`, not a rebase — the branch is published now, and
  SAFETY.md forbids forcing), resolve, **re-run Step 5's verification**, push, and retry the merge.
  If it still won't merge, stop and report `blocked-branch-left` with the PR URL.
- The merge commit's SHA is `merge_commit` and the PR's URL is `pr_url` in the result JSON.
- Afterwards, keep the root checkout's `main` current when you can: if `git -C <repo> status
  --porcelain` is empty and it's on the default branch, `git -C <repo> pull --ff-only`. If not, just
  `git -C <repo> fetch origin`. Never touch a dirty root checkout beyond that. An interactive run
  that built in the root checkout (no workspace) first switches that clean checkout back:
  `git -C <repo> checkout <default-branch>`, then pulls — otherwise the next run finds the repo
  parked on `roadmap/*`.
- Do **not** close the Linear issue yet — that waits for Step 7b.

## Step 7b — Watch the deploy until it's green

Pushing `main` deploys production in most of these repos (usually Vercel's GitHub integration,
sometimes Netlify). A push isn't shipped until that build succeeds.

1. **Find the deploy for the merge commit's SHA** through GitHub, which is provider-agnostic:

   ```
   gh api repos/<owner>/<repo>/commits/<sha>/status        # Vercel posts a "Vercel" context here
   gh api repos/<owner>/<repo>/commits/<sha>/check-runs
   ```

   Poll every ~30s. If no deploy-looking status or check-run appears within ~3 minutes **and** the
   repo has no `vercel.json`, `.vercel/`, or `netlify.toml`, record `deploy: none` and skip to the
   close-out below. If the repo has deploy config but nothing appears, keep polling until the timeout.
2. **Wait for a terminal state**, up to ~15 minutes per deploy. A timeout while still pending is
   reported like a failure, but doesn't count as a fix attempt; stop and report it rather than
   fixing blind.
3. **On failure, fetch the build logs.** Take the deployment URL from the status's `target_url` and
   run `vercel inspect <url> --logs`; fall back to the check-run's `output` via `gh api`. Never
   paste env values or secrets from the logs anywhere.
4. **Fix forward, through a PR.** Diagnose from the logs. In your checkout, bring the branch up to
   the merged state (`git fetch origin && git merge origin/<default-branch>` — a plain merge, since
   after a squash-merge the branch tip isn't an ancestor of `main`), make a focused `fix:` commit, re-run Step 5's verification in full, push, and open and merge a new PR
   from the same branch exactly as in Step 7. Never force `main`, never revert published history,
   never change Vercel/Netlify project settings or env vars. Then go back to 1 for the new merge SHA.
5. **Cap: 3 fix-and-redeploy attempts.** If the deploy is still failing after the third, leave `main`
   as it is and run Step 2b above with this shape (dedup rules apply):

   ```markdown
   @jnelks advance-roadmap shipped this ticket but the production deploy is failing.

   **Repo:** `<directory>`
   **Blocker:** Production deploy failing
   **Details:** SHA `<sha>`, deployment `<url>`, error: `<short excerpt>`. Tried: <one line per attempt>.
   **Needed from you:** Fix the build; the next run skips this repo until its deploy is green.

   <!-- advance-roadmap:blocker -->
   ```

   Report outcome `shipped-deploy-failed` and do **not** move the ticket to `Done`. A failure that
   needs something only Jake can do (a missing env var, a billing or quota block) skips straight to
   this step — fix attempts can't help.

**Close out** only once the deploy is green (or `deploy: none` is confirmed): if the item came from a
Linear issue, comment the PR URL, merge commit and deploy URL on it
(`linear issue comment add DEV-N --body-file <f>`) and move it to `Done`
(`linear issue update DEV-N --state Done`). Linear is CLI-only — see `SAFETY.md`. Put the deploy
result in the result JSON's `deploy` object (`status`: `success` | `failed` | `timeout` | `none`,
`url`, `attempts`).

Bookkeeping-only pushes (archives, directive commits with no feature — the two kinds that still go
straight to `main` from the root checkout) still get watched, but a failure there is reported rather
than fixed, since the push didn't change built code.

## Step 7c — Code-health retrospective

Only when the outcome is `shipped`, record substantive hygiene observations through
[`CODE_HEALTH.md`](CODE_HEALTH.md)'s retrospective and `~/.ai-tools/bin/hygiene-log`.
Record evidence and disposition for aggregate analysis; create no hygiene tickets. A PR or
current branch does not require a DEV ticket. Future work outside this branch can still be
planned in Linear under the shared DEV policy.

If this run completed an existing ticket, preserve it on its merged PR with:

```sh
~/.ai-tools/bin/linear-pr-archive --issue DEV-N --directory <private-export-dir> --apply
```

Retain original planning tickets. Legacy `create-pr` backfills may be deleted only with verified
creation provenance recorded in the reviewed plan and a successful archive readback. A missing
PR is not evidence of backfill. Archive/log failures are reported and never block a clean ship.

## Continuation between runs

An interrupted assignment remains the same work item. Reconcile its existing branch, checkpoint,
review artifacts and PR/merge state before acting. Continue from the last valid phase; do not
repeat a completed merge. Test and review evidence is valid only for the revision it checked and
the current required review strategy. A continuation packet is a guide, never proof that a check passed.

The launcher gives the `workqueue.py checkpoint` command. Save a bounded checkpoint after durable
milestones and before a handoff: completed steps, current HEAD, next action, tests/findings with
their evidence HEAD, and paths to large artifacts. The controller also captures independent facts;
Step 8 notes complement these checkpoints rather than replacing them.

A crash, quota limit, failing test or merge conflict is recoverable by the agent. Only an actual
owner decision or access requirement is a human blocker. Report `needs_input: true` and one
specific `input_question` in that case; otherwise use `needs_input: false`. Human-blocked work is
parked while other repos proceed, and revalidated when relevant human input changes. Do not ask
Jake to resolve an ordinary implementation problem.

## Step 8 — Update run memory

Run memory is **one file per repo** under `$(~/.ai-tools/bin/personal-code-dir --memory-dir)/advance-roadmap-runs/`
(`<repo>.md`; a run that names no repo uses `_none.md`). **Never edit those files by hand** — several runs
(or a [[conductor]] session and a scheduled run) can finish at once, and a hand edit would lose the other's
row. Everything goes through `~/.claude/automations/advance-roadmap/lib/runmemory.py`, which locks the
directory and rewrites the file atomically. (The older `project_advance-roadmap-runs.md` is the pre-split
archive plus cross-repo notes; don't write to it.)

1. **Read what's there:** `runmemory.py show --repo <repo>` for the repo you worked in (skip if it has
   none yet).
2. **Write the notes**, replacing the repo's `## Notes` section — pipe the full new text on stdin:

   ```
   runmemory.py write-notes --repo <repo> <<'EOF'
   …
   EOF
   ```

   Keep it short and current: carry forward what is still true, drop what isn't, never grow an
   ever-longer log. Record:
   - the date of this run and whether it resumed an interrupted previous run (and what state it found);
   - the item picked (or why none), whether it shipped, the merge commit, and the deploy result (status,
     URL, fix attempts);
   - this repo's Linear issues considered, the one shipped (`DEV-N`), any blocked on a missing repo label,
     and any `skipped-human-only`;
   - any plan docs archived as already-implemented, so a later run doesn't go looking for them;
   - ticket blockers, their issue IDs, and whether each comment was created, suppressed
     (`blocker-comment-unchanged`) or failed;
   - anything deliberately skipped and why, so the next run doesn't re-evaluate it from scratch.

   A fact about *another* repo (considered and skipped, cooling down) goes in that repo's notes, not
   yours. For a run that names no repo, write to `none`.
3. **Append the ledger row — last, once everything else is done:**

   ```
   runmemory.py append-ledger --repo <repo|none> --stamp <stamp> --outcome <token> [--detail "<what landed>"]
   ```

   Use the stamp from your own log header. `--detail` becomes a parenthetical in the Repo cell — use it
   when the token alone understates what landed (`blocked-no-item` plus a pushed sha means no *feature*
   shipped but `origin/main` moved). The script keeps each repo's last 10 rows and replaces a row with the
   same stamp rather than duplicating it.

The **outcome token** is exactly one of:
- `shipped` — an item's PR merged to `main` and its deploy is green (or the repo has none);
- `yielded` — a bounded unit reached a milestone and the assigned branch remains available for continuation;
- `shipped-deploy-failed` — an item's PR merged to `main` but Step 7b ran out of fix attempts and production is
  still red. **Name the repo, the failing SHA, and the deployment URL** in the notes — the next run's
  orchestrator skips new work in that repo until its deploy is green again;
- `blocked-branch-left` — an item was picked and its work is parked on a branch (verification failed, or a
  decision blocked it). **Name the repo and branch** in the notes. This is the record that stops a later
  run from resuming a branch that was abandoned on purpose;
- `blocked-no-item` — repos qualified but every candidate was skipped at Step 2; blockers were commented
  on the affected Linear tickets or the Linear failure was recorded;
- `nothing-qualified` — no repo passed Step 1.

### The ledger — the append-only part

The ledger is exempt from the replace-stale rule: it is what Step 0 reads to tell a run that stopped on
purpose from one that was killed. A run that never reaches this step correctly leaves no row; that gap is
the signal, so **never backfill a row for a run you didn't complete yourself**. Because each repo keeps its
own last 10 rows, the newest run on the machine is always the newest row of some repo's ledger, so the
lookup never loses the row it needs.

## Final output

End with a 5-line plain-text summary: repo, item shipped (or why none), test/build result, PR URL,
merge commit hash and deploy result, and anything left for the user to confirm by hand. Say up front whether this run
finished an interrupted previous run or started fresh, and name the outcome token you recorded in
Step 8. If Step 2b reported blockers, say so
with the issue IDs and whether `@jnelks` was mentioned or an unchanged comment was suppressed. In
a scheduled run this is what the user scans in the log.

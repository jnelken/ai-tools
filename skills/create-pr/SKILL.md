---
name: create-pr
description: >-
  Generate a simple PR title and body from the net diff vs base, backfill a required CON ticket, and
  open the PR as a draft (`draft=false` opens it ready) or update an existing one. In Concentro repos
  a new PR stacks onto Jake's open unapproved PR for the same ticket before opening into main. Use for "create a PR", "open a PR for this", "push this and make a PR". Preserves a non-empty
  PR body; to force-rewrite one see [[refresh-pr]].
---

# Create PR


**Personal DEV PRs do not need a ticket.** Reuse an existing ticket when present; otherwise
continue without one. `DEVX` is a work team (internal-tools), not the personal `DEV` team. Work (CON/DEVX) PRs retain the mandatory backfill procedure below.

## Overview

Push the current branch, generate (or preserve) a minimal PR description, backfill a required CON ticket in the work environment, and open the PR **as a draft** (override with `draft=false`). New PRs start as drafts by default, on purpose — the Post-PR Workflow (in the user's global CLAUDE.md) marks them ready and badges the description once the PR has actually been shared to Slack. Don't undraft or badge here; that's a different step's job.

## Invocation

```
/create-pr                        # PR into the repo's default branch
/create-pr base=feature/<slug>    # sub-PR into a trunk branch (stacked PR)
/create-pr draft=false            # open ready-for-review instead of as a draft
```

`draft=<true|false>` (default `true`) sets the state the PR is created in. Honor `draft=false` only when explicitly passed; otherwise always draft. Options combine (`base=… draft=false`).

`base=<branch>` sets the PR's base for both the net diff and `gh pr create --base`. Without it, the base is the default branch unless step 2's auto-detection finds a trunk the branch was cut from, or, in a Concentro repo, step 4 stacks the PR onto the open PR of the same ticket.

**Trunks.** When cutting a new `feature/<slug>` trunk for closely-knit work (see the Post-PR Workflow section of the work profile, `instructions/development/work.md`), open the trunk's own PR into the default branch right away as a draft — run this skill from the trunk branch with no `base=`. That PR is what eventually gets announced, and it is the only way the sub-work gets a Netlify deploy preview, since previews only build for PRs based on main.

## Gather context first

Before anything else, collect:
- `git status`
- `git branch --show-current`
- `git diff HEAD` (staged and unstaged changes)
- `git log --oneline -10`

## Steps

1. Check if a PR already exists for this branch using `gh pr view --json number,title,body 2>&1`. Steps 2-4 decide the base only for a **new** PR; an existing PR keeps the base it has.
2. Get the base branch:
   - If `base=<branch>` was passed, use it. Verify it exists on origin (`git ls-remote --heads origin <branch>`) and stop if it doesn't.
   - Otherwise start from the default branch, `git symbolic-ref refs/remotes/origin/HEAD | sed 's@^refs/remotes/origin/@@'`, then check whether the branch was cut from a `feature/*` trunk rather than from the default branch:

     ```bash
     DEFAULT=$(git symbolic-ref refs/remotes/origin/HEAD | sed 's@^refs/remotes/origin/@@')
     MB_DEFAULT=$(git merge-base "origin/$DEFAULT" HEAD)
     for t in $(git for-each-ref --format='%(refname:short)' refs/remotes/origin/feature/); do
       MB_T=$(git merge-base "$t" HEAD)
       [ "$MB_T" != "$MB_DEFAULT" ] && git merge-base --is-ancestor "$MB_DEFAULT" "$MB_T" && echo "candidate trunk: $t"
     done
     ```

     A candidate means the branch forked from that trunk after the trunk left the default branch. Propose it as the base and confirm once with the user — this is the only base-related question; don't ask when nothing matches.
3. Resolve the ticket now, before the base is final: run **Detect existing ticket** and its use/new question from [Linear ticket routing](#linear-ticket-routing) below. If no ticket is found, the routing stays as it is (a trunk's ticket for a sub-PR, otherwise a new issue), and a new issue is still created after step 7 because it reuses the PR title. A brand-new ticket has no other PRs, so step 4 never needs it.
4. **Same-work stacking** (Concentro `#pr-review` repos only): when the PR is new, the base is still the default branch, and step 3 kept an existing `CON-N` (not one the user chose to replace with a new ticket), run [Same-work stacking](#same-work-stacking-concentro) below. It may change the base to another open PR's head branch, and it sets the `Base:` line and any skip note for step 12.
5. Get the **net diff vs base** using `git diff <base-branch>...HEAD` — the description must reflect this final state, not per-commit history.
6. Get the commit log using `git log <base-branch>..HEAD --oneline` (only as a hint; never describe intermediate or reverted work).
7. **If a PR already exists with a non-empty body**: skip description generation entirely — only update the title (for Linear ticket normalization). Jump to step 8. Otherwise generate the PR title and body:
   - **Title**: clear, concise, imperative; no "PR:" prefix; Linear ticket appended in parentheses (handled by the backfill section below).
   - **Body**: follow `~/.ai-tools/instructions/reference/pr-descriptions.md` exactly — that doc is the single source of truth for section shape, skimmability rules, and what to omit. Don't duplicate that guidance here; read it fresh each time in case it's changed.
   - No `🤖 Generated with` footer.
   - **Preview** (repos with deploy previews, today woodrow): its URL carries the PR number, so prefer the repo's `pnpm run pr:create -- … --preview "<label>: <path>"`, which adds the section after opening the PR. Management portal screens (`apps/management/` changes) go in `--management-preview "<label>: <path>"`; a PR that changes both apps passes both. Opening with `gh pr create` instead, add `## Preview` with `gh pr edit` once the number exists. A PR whose base is not the default branch (a trunk sub-PR or a stacked PR) gets no deploy preview: pass `--base <base-branch>` to `pr:create` and no preview flags.
   - **Stacked PR** (step 4 chose to stack): start the body with `Stacked on #N (same CON-N); merges into it after review.`, or with the `base_line` reason for a related or project stack, e.g. `Stacked on #N (related: parent CON-X); merges into it after review.`
8. Push the branch to origin if not already pushed (`git push -u origin <branch>`). **Before pushing**, if the current branch equals the base branch (e.g. you're on `main`/`master` itself), STOP and confirm with the user — running a PR workflow from the base branch is almost certainly a mistake, and pushing could ship unintended work to production.
9. If a PR exists with a non-empty body, only update the title: `gh pr edit --title "..."`. If a PR exists with an empty body, edit title and body. Otherwise create a new PR — **as a draft** unless `draft=false` was passed (then omit `--draft`) — passing `--base <base-branch>` whenever the base resolved in steps 2-4 is not the default branch. `gh` rejects `--draft` combined with `--web` (`the --draft flag is not supported with --web`), so create it headless and open the browser as a separate step: `gh pr create --draft [--base <base-branch>] --title "..." --body "..."` then `gh pr view --web`. Use a HEREDOC for the body to preserve formatting:

   ```bash
   gh pr create --draft [--base <base-branch>] --title "Imperative title (CON-1234)" --body "$(cat <<'EOF'
   ...body per reference/pr-descriptions.md...
   EOF
   )"
   gh pr view --web
   ```

10. **Verify the draft state matches the request** — `gh pr view --json isDraft -q .isDraft` should be `true` unless `draft=false` was passed. A repo wrapper (e.g. a `pr:create` script) that opens PRs itself may ignore `--draft`; if the state is wrong, fix it (`gh pr ready --undo` to draft, `gh pr ready` to undraft) and say so. This applies to an existing PR too: don't silently leave a PR in a state the caller didn't ask for.
11. **Stacked PR only:** record it in the parent PR's body (step 4 of [Same-work stacking](#same-work-stacking-concentro)).
12. Output the PR URL (printed by `gh pr create`, or `gh pr view --json url -q .url`), followed by the `Base:` line when step 4 set one, and the `note` line (`Related-ticket and project stacking skipped: …`) when `decide` returned one.

## Same-work stacking (Concentro)

Follow-ups on one ticket stack into that ticket's open PR instead of reaching `#pr-review` as PRs of their own. A reviewer sees one PR that grows. **Only the same ticket counts.** A related-ticket or same-project PR is a different piece of work, and `/post-pr` merges a stacked PR into its parent without announcing it, so stacking onto one buries the work (CON-4661: a showcase PR was merged into an unrelated draft guard PR). Related and project stacking exist but are off: pass `--tiers ticket,related,project` to `decide` only when the brief or Jake names that parent, or just pass `base=<branch>`. This applies only to `Concentro-Inc/woodrow`, `Concentro-Inc/api` and `Concentro-Inc/folio-platform`. Personal `jnelken/*` repos and `internal-tools` don't go through `#pr-review`, so they skip it. Stacking happens without asking: it is Jake's standing choice.

1. **Decide.** From the branch's worktree:

   ```bash
   python3 ~/.claude/skills/create-pr/scripts/same_ticket.py decide \
     --repo "$(gh repo view --json nameWithOwner -q .nameWithOwner)" \
     --default "$DEFAULT" --ticket CON-N --branch "$(git branch --show-current)"
   ```

   It lists Jake's open PRs into the default branch (`gh pr list --author @me`), skips the current branch's own PR, and never stacks onto a teammate's PR. With the default `--tiers ticket` only the first tier below runs. The other two run only when `--tiers` adds them, and the first tier with any match settles the decision, even when that match is approved:
   - **Same ticket.** Titles carrying the exact `(CON-N)`, so `CON-44` never matches `CON-441`. Needs no Linear call.
   - **Related ticket.** Another PR's `(CON-M)` shares the new ticket's parent issue, is its parent or sub-issue, or blocks or is blocked by it. Plain "Related to" links (and duplicate/similar) never count.
   - **Same Linear project.** A ticket with no project never project-stacks. Neither does a project whose Linear status is **Maintenance** (Jake's evergreen projects), nor one listed in the optional manual override `projectDenylist` in `~/.claude/state/create-pr-stack.json` (names, case-insensitive, or ids; a missing file means none).

   The related and project tiers share one batched Linear query (the `linear` CLI's `linear api --workspace concentro`, or `LINEAR_API_KEY` over HTTPS when the CLI is missing or fails) for the new ticket and every other PR's tickets: parent, `blocks` relations both ways, and project with its status. It prints JSON with `decision`, `base`, `pr`, `match` (`ticket`, `related` or `project`), `base_line` and `note`:
   - `none`: no parent. Keep the default branch and print no `Base:` line.
   - `main`: every match in the settling tier is `APPROVED` (`Base: main (#N already approved)`, `Base: main (#N related: parent CON-X, already approved)` or `Base: main (#N same project "<name>", already approved)`), or the branch can't stack cleanly (`Base: main (could not stack onto #N: <reason>)`). Keep the default branch. An approval must never silently cover code nobody reviewed.
   - `stack`: the lowest-numbered match in the tier that isn't approved, and the branch forked from a commit that PR's head already contains. So merging it adds no default-branch commits the parent lacks. `base_line` is one of `Base: stacked onto #N (same CON-N, not yet approved)`, `Base: stacked onto #N (related: <parent CON-X | blocks CON-Y | blocked by CON-Y>, not yet approved)` or `Base: stacked onto #N (same project "<name>", not yet approved)`. Continue with step 2.
   - `note` is set when the Linear lookup failed (not authenticated, network, a ticket Linear didn't return): the decision falls back to same-ticket only, and step 12 prints the note. Never block PR creation on it.
2. **Merge the parent's head into the branch,** so the sub-PR's diff holds only the new work. Commit or set aside pending changes first: the merge needs a clean tree. Trial the merge before committing it:

   ```bash
   git merge --no-ff --no-commit "origin/<base>" || { git merge --abort; echo conflict; }
   git rev-parse -q --verify MERGE_HEAD >/dev/null && git commit --no-edit
   git diff --quiet "origin/<base>" HEAD && echo "nothing new"
   ```

   On a conflict, fall back to the default branch: `Base: main (could not stack onto #N: conflicts with <base>)`. If nothing new is left, the work is already in #N: stop and say so rather than opening an empty PR.
3. **Open the sub-PR** with `--base <base>` (steps 5-10). Its title keeps its own `(CON-N)`, which is the parent's ticket for a same-ticket stack. `/post-pr` reviews it, runs CI and merges it into the parent's branch with a merge commit without announcing it (its steps 3.5-3.6), exactly as for a trunk sub-PR.
4. **Tell the parent's reviewers it grew.** Read and write the parent's body through a file, never a shell string:

   ```bash
   gh pr view <N> --json body -q .body > "$TMPDIR/parent-body.md"
   python3 ~/.claude/skills/create-pr/scripts/same_ticket.py note \
     --body-file "$TMPDIR/parent-body.md" --pr <sub-PR number> --title "<sub-PR title>"
   gh pr edit <N> --body-file "$TMPDIR/parent-body.md"
   ```

   `note` adds a `## Stacked follow-ups` section after `## Changes` (before the Slack badge when there is no Changes section), or appends to an existing one. It changes nothing else, and running it twice for one sub-PR leaves the body as it was. Skip the `gh pr edit` when it prints `unchanged`.

## Linear ticket routing

**Personal DEV PRs:** Reuse an existing ticket in the branch/title if one exists. Otherwise open
the PR without a ticket. Do not create a ticket for work already underway, and do not call
`backfill-linear-ticket` automatically. Jake may explicitly request a ticket separately.

For personal DEV PRs, skip the remaining backfill subsections and continue with pushing/creating
the PR.

**Work (CON/DEVX) PRs:** A ticket is required; run the backfill procedure below. This exception is
specific to the work environment and does not apply to personal DEV issues.


Run **Detect existing ticket** and its use/new question in step 3, before the base is final. Create a new issue, when one is needed, after the title exists (step 7) and before pushing/creating the PR:

### Detect existing ticket
Check for a Linear ticket ID (pattern: `[A-Za-z]+-\d+`) in:
1. The branch name (from `git branch --show-current`)
2. The existing PR's title (step 1), or a ticket the user named for this work
3. The proposed PR title, once step 7 has one (a fallback only: step 4 has already run by then)

Normalize any found ticket to uppercase (e.g. `con-123` → `CON-123`).

Strip any existing ticket decoration from the title before re-applying:
- Leading prefix: `[CON-123] PR title` → `PR title`
- Trailing suffix: `PR title (CON-123)` → `PR title`

### Ticket found — ask whether to use it or create a new one
If a ticket is found, **ask the user**:
> "Found Linear ticket TICKET-ID in branch/title. Use it, or create a new one? (use/new)"

If the user says **use**: keep the ticket, continue with step 4 (same-work stacking), and format the final title as `PR title (CON-123)` once step 7 writes it.

If the user says **new**: create a new Linear issue using the steps below.

### No ticket found — sub-PR into a trunk: reuse the trunk's ticket
If no ticket is found and the base (step 2) is a `feature/*` trunk, look up the trunk's own PR (`gh pr list --head <trunk> --state open --json title`) and reuse the ticket in its title without asking. Sub-PRs share their trunk's ticket by default — ticket count no longer dictates PR count. Fall through to creating one only if the trunk PR carries no ticket either.

### Work (CON/DEVX) only: no ticket found — create one automatically
Otherwise, proceed directly to creating a Linear issue without asking.

### Creating a Linear issue
Create the issue through [[linear-ticket-gen]] (the `linear` CLI is the normal path: Linear connectors are off in code projects). Find the team first:
- Pick the team by repo: `DEVX` for `Concentro-Inc/internal-tools`, `CON` (name `Engineering`) for api, woodrow and folio-platform; select it without asking. If `DEVX` isn't visible, use `CON` and tell the user.
- Otherwise show the list and ask the user which team to use.

Create the issue with:
- `team`: resolved team name or ID
- `title`: the cleaned PR title (no ticket decoration)
- `description`: 2-3 sentence summary + `\nBranch: <branch>\nPR: <url>` (omit PR line if creating before the PR exists)

Extract `identifier` (e.g. `CON-42`) and `url` from the response. If creation fails, report the error and ask whether to proceed without a ticket.

Format the final PR title as: `PR title (IDENTIFIER)` and print:
> `Created Linear issue IDENTIFIER: <url>`

Prepend `Linear issue: <url>` to the very top of the PR body (replacing any existing `Linear issue:` line).

## Important

- Body shape comes from `~/.ai-tools/instructions/reference/pr-descriptions.md` — do not hardcode or duplicate a format here.
- DO NOT use EnterPlanMode or ExitPlanMode tools.
- DO NOT ask for user approval on the PR itself — just analyze and create.
- The ticket backfill procedure applies only to work (CON/DEVX) PRs. Personal DEV PRs reuse an existing ticket or proceed without one.
- Return the PR URL so the user can view it.

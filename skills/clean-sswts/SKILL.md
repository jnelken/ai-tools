---
name: clean-sswts
description: Survey and clean up Superset workspaces (sswts) across all projects on this machine — classify each by PR state, dirtiness and liveness, then delete the finished ones (workspace, worktree, local branch and tabs) via self-destruct's shared reap script. Use when the user says "clean up my worktrees", "clean sswts", "tidy superset workspaces", "which workspaces can I delete", "my worktrees are piling up", "remove merged worktrees", or after a batch of PRs merge. The worktree-scoped counterpart to cleanup-local-branches.
---

# Clean sswts

Superset workspaces (sswts) accumulate one per PR and never leave on their own. This is the phased, conservative sweep: survey everything, classify by evidence, delete only what is provably finished, and surface the rest for a human decision.

Related: the `reap-sswts` automation already reaps sswts whose sessions signed off ⛏️ an hour ago, one at a time; this skill is the full sweep. For leftovers from **advance-roadmap** worker runs (finished-banner signal, not PR state), use [[reap-adv-roadmap-sswts]] instead. [[cleanup-local-branches]] cleans *branches* repo-by-repo. This skill cleans *workspaces* across all projects and then cleans up after the CLI. Run this one first — it removes worktrees, which are the thing that blocks branch deletion in that skill.

## Scope and preconditions

**Default scope is the current repo only.** Resolve "current repo" from `git -C "$(pwd)" rev-parse --show-toplevel`, match it against `superset projects list` by path, and survey only workspaces whose `projectId` belongs to that one project. Only survey every project across the machine (the original behavior of this skill) when the user explicitly asks for that — "all projects", "every workspace", "across all repos", or the like. A bare `/clean-sswts` with no such qualifier means: just this repo.

**Refuse to run from inside a worktree.** Before doing anything else, compare `pwd` (or its git toplevel) against the resolved project's root path from `superset projects list`. If they don't match, the session is running inside a worktree, not the root checkout — stop and tell the user to re-run from the project's root checkout instead (name the path). Do not fall back to surveying "all projects" as a workaround, and do not survey the worktree's own project either — a session cwd'd into a worktree has no reliable way to know it's not also the workspace it should be evaluating for deletion (the cwd trap in Phase 2 exists for exactly this reason).

## The one thing that makes this skill necessary

`superset workspaces archive <id> --local` (formerly `delete`) removes the worktree **directory** and its **git worktree registration** — but **leaves the local branch behind.** Verified empirically; the CLI's help now says so too. Without `--local` it targets cloud workspaces when the account has any.

Use the shared reaper for the workspace and local branch together. It pins the branch
tip, keeps a recovery ref, and verifies the archive and branch removal.

## Safety model

Because the branch survives the delete, **committed work is recoverable** — the commits stay reachable on the branch, and in reflog for ~90 days. The only thing a delete destroys irrecoverably is an **uncommitted working tree**.

That gives one hard line:

| Signal | Meaning |
|---|---|
| `dirty > 0` | **Never auto-delete.** This is the only irreversible case. |
| clean, committed | Recoverable — the branch outlives the workspace. |

Everything else is judgment, not risk.

## Phase 1 — Survey

Fetch once per repo first. Worktrees share the root checkout's object store (`git rev-parse --git-common-dir` points back at it), so **one fetch per repo covers all of its worktrees** — do not fetch per worktree.

```bash
# Derive the repo list from the CLI; never hardcode project names.
superset projects list --json \
  | jq -r '.[].path' \
  | while read -r r; do
      [ -d "$r/.git" ] && git -C "$r" fetch origin --prune -q
    done
```

Then gather, per workspace:

```bash
superset workspaces list          # id, name, branch, projectName, worktreePath, worktreeExists, archivedAt
superset projects list            # projectName -> repo URL AND -> root checkout path
```

For each workspace resolve:

- **root?** — see Phase 2
- **PR state** — bulk per repo, never per branch:
  `gh pr list --repo <owner/repo> --state all --limit 500 --json number,state,headRefName,isDraft`
  then join **on `headRefName == workspace.branch`**
- **dirty** — `git -C <path> status --short | grep -vc '^##'`
- **held** — is a live process cwd'd inside it (see Phase 2)

## Phase 2 — Three traps that produce wrong answers

### Trap 1: the workspace name lies about the PR

The naming convention embeds the PR number (`#412 PROJ-99 some-slug`), but a branch can be re-PR'd — the original PR is closed and a new one opened from the same branch. Seen in practice: a workspace whose name said `#412` had a branch that resolved to a **different, still-open PR**. Deleting on the name's stale number would have destroyed live work.

**Always join on `branch`, never parse the PR number out of the name.** The name is a human label; the branch is the identity.

### Trap 2: squash-merge makes ancestry and commit counts useless

These repos squash-merge, so a merged branch's tip is **not** an ancestor of `origin/main`. Consequences:

- `git merge-base --is-ancestor <branch> origin/main` → false for merged work.
- `git rev-list --count origin/main..HEAD` → large for merged work.

Seen in practice: a worktree whose HEAD commit subject ended in `(#NNN)` — the unmistakable shape of a merged PR — reported **121 commits ahead** and was not an ancestor of `origin/main`. That commit was the pre-squash branch tip, not the squashed commit that actually landed.

**PR state is the only reliable "is this finished" signal.** Never gate a delete on ancestry or `ahead` count. For branches with no PR at all, do not guess — surface them (Phase 4).

### Trap 3: root checkouts look deletable

Every project has a permanent root checkout registered as a workspace (typically named `main`, `local`, or `main2`). Deleting one destroys the primary clone.

Do **not** identify them by name. Identify structurally:

```
root  ⇔  workspace.worktreePath == the project's path from `superset projects list`
```

Why the name heuristic fails: one root checkout was sitting on a merged feature branch, so it presented as `MERGED + clean` — a textbook delete candidate by every other signal. Only the path check saved it.

Also note a project name is not a repo. A setup can register two projects (e.g. `myrepo` and `myrepo (alt)`) that are separate clones of the *same* GitHub repo at different paths. Map project → repo *and* project → path via `superset projects list`, and key branch deletion off the **owning clone's path**, not the repo name.

### Also: liveness and the cwd trap

- **Held** — a running agent or terminal cwd'd inside the worktree. Check before removing:
  `lsof -a -d cwd -c node -c claude -Fn | grep '^n/' | sed 's/^n//'`
  Skip any workspace whose path is (or is a parent of) a live cwd.
- **Dormant tabs are live** — after a GUI restart Paradev reattaches only some tabs. The rest keep their pane but have no process, so `lsof`, `snapshot` and `terminals list` all miss them, until Jake visits the pane and Paradev runs the agent's `--resume`. host.db (`~/.paradev/host/*/host.db`, table `terminal_sessions`, `status='active'`) still lists them. A workspace with no running tabs is not finished on that evidence; the shared reap gate judges each dormant tab by its transcript sign-off, like a live one.
- **cwd trap** — never delete the workspace the current session is running in. Check `pwd` against each candidate and hand the user a manual command for afterwards instead.

## Phase 3 — Classify and delete

| Bucket | Condition | Action |
|---|---|---|
| **Root** | path == project path | **Never touch** |
| **Held** | live process cwd inside | **Skip**, report |
| **Dirty** | `dirty > 0` | **Skip**, report — the only irreversible case |
| **Finished** | PR `MERGED`, clean, not held | **Delete** |
| **Empty** | no PR, clean, no content vs main | **Delete** — nothing to lose |
| **Abandoned** | PR `CLOSED`, clean | Delete after confirming |
| **Active** | PR `OPEN` (incl. draft) | **Keep** |
| **No PR, has work** | no PR, clean, real commits | **Surface** (Phase 4) |

For a merged workspace, use the shared gate that self-destruct and the sweep use. Pass
the exact HEAD from the survey. Report the returned status or blocker.

```bash
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/reap.py" \
  --workspace <id> --expected-head <sha>
```

For an empty workspace or an abandoned workspace already confirmed for removal, use
the same reaper with the explicit state gate. Use `empty` for a branch already in the
remote default branch with no PR history. Use `closed` for the published tip of a
closed PR after confirmation.

```bash
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/reap.py" \
  --workspace <id> --expected-head <sha> --manual-pr-state <empty-or-closed>
```

Report the JSON verdict and any blocker. The recovery ref and last recorded teardown
stage are in `~/.claude/state/reap-recovery.jsonl`.

## Phase 3.5 — Rename workspaces whose names have drifted

Deleting finished workspaces is half the tidy-up; the survivors accumulate wrong names. Same survey data, no extra queries.

The naming convention is `#<pr> <TICKET-ID> <short-slug>`, with two documented fallbacks:

| Situation | Name |
|---|---|
| PR open, ticket exists | `#412 PROJ-99 short-slug` |
| Ticket exists, no PR yet | `PROJ-99 short-slug` |
| PR open, **no ticket** | `#412 short-slug` |

**Derive all three fields from evidence, never from the existing name** — the name is what you are correcting:

- **PR number** — from the branch, via the bulk `gh pr list` join (Phase 1).
- **Ticket** — from the PR title, then the PR body, then the branch name. If none of the three has one, **use the slug-only form**. Never invent a ticket ID or attach a plausible-looking neighbouring one.
- **Slug** — from the branch name, not the old label.

Renaming is a **metadata-only** operation: it does not touch the worktree. It is therefore safe on workspaces that are `held` or `dirty`, which are exactly the ones you must not delete. Rename them anyway.

```bash
superset workspaces update <id> --name "#<pr> <TICKET-ID> <slug>"
```

**Why this matters more than tidiness.** Workspaces get recycled: someone reuses a checkout for the next task, and only the branch changes. Seen in practice: a workspace still labelled with its original PR number, ticket and slug whose branch had moved on to an entirely different PR *and* a different ticket — every field stale at once. Any tooling (or human) keying off the name would have acted on the wrong PR. Correcting names is what keeps the Phase 2 Trap 1 hazard from recurring.

## Phase 4 — Surface what you didn't delete

For each skipped workspace give the user one line of evidence, not just a name — what is in it and why it survived:

- **Dirty** → which files are modified (`git status --short`), so they can judge whether it matters.
- **No PR but real commits** → the branch's own contribution, diffed **from the merge-base**, never against `origin/main` directly:
  ```bash
  mb=$(git -C <path> merge-base HEAD origin/main)
  git -C <path> log --oneline "$mb..HEAD"
  git -C <path> diff --shortstat "$mb..HEAD"
  ```
  Diffing against `origin/main` directly reports main's own advances as if they were the branch's changes — wildly misleading on an old branch.
- **Held** → which process holds it, so they can decide whether to stop it.

Then ask what to do with them. Do not loop back and delete on your own initiative.

## Report

```
Workspaces: 27 surveyed -> 6 deleted, 2 renamed, 9 kept (open PRs), 9 root, 3 surfaced

Deleted (workspace + branch):
  <project>   #401 MERGED   some-finished-branch
  <project>   #405 MERGED   another-finished-branch
  ...

Renamed (name had drifted from the branch's actual PR/ticket):
  <project>   #380 PROJ-12 old-slug  ->  #412 PROJ-99 current-slug

Surfaced - needs your call:
  <project>   saved-groupings    no PR, 2 commits, 547 insertions
  <project>   input-padding-fix  3 files uncommitted
```

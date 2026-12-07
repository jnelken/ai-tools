---
name: self-destruct
description: >-
  The session deletes its own Superset workspace (worktree, local branch, workspace registration,
  and this terminal tab) once its branch is confirmed merged, then signs off ⛏️. Without Superset
  IDs, in a project's root checkout, or with a missing tool, it destroys nothing: it runs /close-out,
  reaps merged workspaces this session spawned when IDs are available, and prints artwork instead
  of closing the terminal. Checks IN_PROGRESS.md, unpushed commits and sibling terminals first and
  puts any loss in front of the user like a delete-confirmation dialog, which can run /close-out
  or /pick-up first. Use when the user types /self-destruct, asks this session to clean up or close,
  or sends a standalone "done?" with no open questions or unfinished tasks. Trigger phrases include
  "self-destruct", "close this terminal", "we're done, close it", "delete your own worktree",
  "reap this session", "reap this workspace", "close this workspace", "this PR merged, clean up
  this workspace", "tear down this superset workspace", and "am I safe to close this workspace".
  Formerly named close-sswt.
disable-model-invocation: true
---

# self-destruct

A session removes the workspace it is running in, then signs off. Everything is shaped by
one fact: **the worktree, the branch and this terminal all disappear under the running
session**, so the teardown cannot be a normal series of tool calls. The checks run now; the
destructive part runs from a detached script (`scripts/teardown.sh`) that outlives the
session.

This skill is `/reap` for the session itself. After a ⛏️ sign-off, a bare "reap" reply
already authorizes the same teardown; `/self-destruct` is the explicit, guarded form of it.
Jake's standalone `done?` is also an explicit request to run this skill **only if** this
conversation has no open questions or unfinished tasks. Otherwise, report what remains
open and do not run the workflow. All teardown guardrails and confirmations still apply.

This is the single command for ending a session; the former `/done` (close only the tab) is
the close-out path below. It shares one ecosystem with [[close-out]] and [[pick-up]]:
`IN_PROGRESS.md` is written by close-out, read and verified here (never edited here), and
resumed by pick-up. The confirmation dialog in step 3 can run either one first.

Siblings: [[clean-sswts]] sweeps many workspaces
from the root checkout (it refuses to run from inside one, which is the gap this fills).
[[cleanup-local-branches]] owns the `~/.claude/local-branch-archive.md` recovery-log
convention. [[pick-up]] is the method for verifying `IN_PROGRESS.md` items, borrowed here for
the opposite question: not "what next" but "is it safe to throw this away".

**Destructive: a git worktree, a local branch, a Superset workspace, and every terminal in
it, including this one.** That's why model invocation is off. A branch *becomes* merged at
exactly the moment an agent loop finishes, which is exactly when this must not fire on its
own. Unattended reaping exists separately: the `reap-sswts` automation runs this skill's
`teardown.sh` on sswts whose sessions sat at ⛏️ for an hour, gated by the same merged/clean
checks in code (`automations/reap-sswts/reap.py`).

## Handoff marker path

When [[handoff]] calls self-destruct **after confirming a successor is running**, use this
path instead of the destructive or close-out paths. Handoff already ran close-out. The
successor can share this workspace, so do not run teardown, reap any workspace, or close
any terminal here. Run
`python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/scripts/random-art.py"`
and include its output in a `text` code block after the handoff details in the final
message. End with exactly:

`⛏️ Handoff complete — this tab is reapable`

This marks only the old tab; it is not a claim that the workspace is safe to remove. For
Claude tabs the reaper recognizes this specific sign-off as tab-only; Codex tabs retain
their existing reaper coverage. If the successor was not confirmed, do not use this path
or print the reapable sign-off.

## Guardrails: check before anything else

The destructive path (section 1 onward: teardown and reaping) runs only when all of these
hold. If any fails, take the close-out path below instead and say plainly which check failed.

1. `$SUPERSET_WORKSPACE_ID` and `$SUPERSET_TERMINAL_ID` are both set and non-empty. The CLI
   reports success for IDs that don't exist, so empty or wrong IDs would silently do nothing.
2. `superset`, `jq` and `gh` are all on `PATH`.
3. This session is in a worktree, not a root checkout (the test is below).

### Close-out path: destroy nothing

Use this path when any guardrail above fails, or when this is a project's root checkout, not
a disposable worktree:

- The workspace `type` is not `worktree` (root checkouts report `local` or `main`):
  ```bash
  superset workspaces get --local --json | jq -r '.type'
  ```
- The current branch is `main`/`master` (`git branch --show-current`). Belt and braces over
  the type check.

Deleting a root checkout would remove the primary clone, and without IDs nothing can be torn
down safely, so **never archive this session's workspace, delete its branch or run
`teardown.sh` on this path.** Run these steps in order:

1. Run `/close-out` for this session. It sweeps uncommitted and unpushed work,
   `IN_PROGRESS.md`, sibling terminals, background tasks and Monitors, then files follow-ups
   and records human-only decisions. Dirty files that other sessions own (a root checkout is
   worked by several at once) are one FYI line, not a blocker. The loss picture in section 2
   is not needed on this path, and the "merged" check in section 1 does not apply.
2. **Reap the sswts this session spawned.** A root-checkout session usually ships work by
   creating a workspace, dispatching an agent into it and watching the PR (the `superset`
   skill's flow). Those workspaces are this session's loose ends: leaving them behind is the
   gap this step closes. Only when the Superset IDs and tools are set; without them, skip
   reaping and name the spawned workspaces that were left. The "never archive" rule above
   covers only the root workspace itself. See
   [Reaping spawned workspaces](#reaping-spawned-workspaces) below.
3. Write the final message: what close-out left open, which spawned workspaces were reaped
   (or left, and why), and that the workspace and terminal are kept (the artwork stands in
   for closing the terminal). Sign-off follows close-out's result: `⛏️` only when nothing is
   left open and no spawned workspace remains; `✅` when the work is finished but something is
   recorded; `⏳` while waiting on a decision or a PR; `🛑` when something blocks the close.
4. Run `python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/scripts/random-art.py"`
   and copy its output into a `text` code block at the end of the message, then put the
   status line last. Do not run `scripts/close-tab.sh` or any other terminal- or
   pane-closing command on this path; the tab stays open for the user to close by hand.

On this path, skip section 1 onward (the destructive path below) entirely.

**Known quirk: the dead tab** (only relevant if `close-tab.sh` is run by hand; the close-out path above no longer runs it). The close itself works (the host disposes the terminal and
ends the session within a second). What lingers is the *tab* in a desktop app that views
this host from another machine: it keeps a dead tab and `superset panes` can't reach it.
`close-tab.sh` uses `panes close` whenever a desktop is attached to this host, which removes
the tab outright. Otherwise it hangs up the tab's tty (found through the Claude process,
`$PPID`), so Claude and the login shell exit as if the tab were closed by hand, and uses
`terminals close` only if the terminal is still listed after that. A remote app keeps the tab
either way. After a hangup it starts a fresh shell in the same tab within seconds and disposes
the exited terminal (QA'd on 2026-11-09). After a dispose it keeps a dead tab instead. So on a
remote viewer, the tab has to be closed by hand; don't retry the CLI from a new session. Each
run logs to `~/.claude/state/self-destruct.log`.

### Reaping spawned workspaces

Used by the root-checkout path (step 2 above). A session in a worktree may also have spawned
workspaces; run this section for those before step 4, the same way.

**Which workspaces count: only ones this session created.** Take the ids from this
conversation's own `superset workspaces create` output (or the branch and PR it dispatched).
Never discover them by listing every workspace and filtering by merged state: that is
[[clean-sswts]]'s job, and the rest belong to other sessions. If the ids are gone (the
session was compacted or resumed), match the PRs this session opened (`gh pr list --author
@me`) against `superset workspaces list --local --json` branches, name the matches in the
step 3 dialog, and skip any that are ambiguous. No spawned workspaces: say so in one line and
move on.

**Each spawned workspace is reapable only if all of these hold**, checked the way steps 1 and
2 check the session's own:

1. Its PR is `MERGED`, and the worktree's `HEAD` is the merged PR's head or carried by the PR
   (step 2a's `pulls/<N>/commits` check; squash merges never show as ancestors).
2. Its tree is clean and nothing is unpushed: `git -C "$WT" status --porcelain` is empty.
3. Its agents are done. List the terminals
   (`superset terminals list --workspace <id> --local --json`) and look at any bound to a
   Claude or Codex session. A session that finished (at rest on its last message, ⛏️ or ✅) is
   fine, since reaping closes it; one still mid-turn means the agent is still working, so the
   workspace is not reapable.

A workspace that fails any check is **left alone and named in the final message** with the
reason (PR still open, agent still running); it never blocks closing this terminal. It is a
loose end of this session, though: a Monitor or watcher waiting on it goes through the step 3
dialog like any other.

**Reap each reapable workspace inline**, one at a time (each touches the owning clone's git
state), before writing the final message. Inline, not detached: unlike the session's own
workspace, these are not under the running shell. Use the shared script with no terminal id,
so every tab in the workspace closes, the dispatched agent's included:

```bash
CHILD=<workspace id>
read -r WT BRANCH < <(superset workspaces list --local --json |
  jq -r --arg id "$CHILD" '.[] | select(.id == $id) | [.worktreePath, .branch] | @tsv')
ROOT=$(git -C "$WT" rev-parse --path-format=absolute --git-common-dir | sed 's#/\.git$##')  # the child's own project, which may differ from this session's
SHA=$(git -C "$WT" rev-parse HEAD)
sh ~/.claude/skills/self-destruct/scripts/reap-workspace.sh "$CHILD" "$ROOT" "$WT" "$BRANCH" "" "$SHA"
```

Confirm it worked: the workspace is gone from `superset workspaces list --local`, the branch
is gone from `git -C "$ROOT" branch --list "$BRANCH"`, and the folder at `$WT` no longer
exists. Report each as branch, PR number and recovery command
(`git -C "$ROOT" branch <branch> <sha>`), never the workspace id. If the script prints
`FAILED`, report it and stop reaping further workspaces. The log is
`~/.claude/state/self-destruct.log`.

## 1. Confirm the branch is merged

Everything after this is destructive, so detection has to be real.

```bash
BRANCH=$(git branch --show-current)
gh pr list --head "$BRANCH" --state all --json number,state,mergedAt,url --limit 5
```

- A `MERGED` PR → proceed.
- A PR exists but its latest state is `OPEN` or `CLOSED` (never merged) → not merged. Report
  the state and stop.
- No PR at all → fall back to ancestry (`git fetch origin main -q`, then
  `git merge-base --is-ancestor "$BRANCH" origin/main`). Merged only on a clean "ancestor".
  Say the detection was ancestry, not a PR record. A miss proves nothing (squash merges
  never show as ancestors), so with no PR and no ancestry, say detection failed and stop.

Never gate on `git rev-list origin/main..HEAD`: these repos squash-merge, so a merged
branch always looks many commits ahead.

## 2. Build the loss picture

**a. Git state.**
```bash
git status --porcelain | cut -c1-2 | sort | uniq -c    # summarize by status code, don't list
git fetch origin "$BRANCH" -q 2>/dev/null
git rev-list --count "origin/$BRANCH..HEAD"              # unpushed: vs the branch's own remote, never main
```
A merged PR usually deletes the remote branch, so the fetch fails and `origin/$BRANCH` is a
stale tracking ref that proves nothing. When the fetch fails, instead confirm `HEAD` is one of
the merged PR's commits:
```bash
gh api repos/<owner>/<repo>/pulls/<N>/commits --paginate --jq '.[].sha' | grep -c "$(git rev-parse HEAD)"   # 1 = carried by the PR
```
A `0` there means local commits the PR never carried: treat them as outstanding.
Uncommitted changes or unpushed commits are work the PR never carried. A tree that is
nothing but ` D` entries (a half-removed worktree, thousands of lines) is not real work, but
still say so before treating it as clean: it is uncommitted state that archiving will
discard.

**b. `IN_PROGRESS.md`.** It lives only in the primary (root) checkout, never in a worktree: look in
the root checkout's `.claude/IN_PROGRESS.md`, else its root `IN_PROGRESS.md`; absent means nothing
to lose. A copy inside the worktree being reaped is stale state, not a handoff, so it is not
reviewed for loss. Verify each item the way [[pick-up]] step 3 does and classify it **still
open**, **already done** or **stale**, with the evidence. Never edit the file; that stays
[[close-out]]'s job. The one exception is step 4's release of this session's own `- Lease:` lines.

**c. Sibling terminals and this session's own loose ends.**
```bash
superset terminals list --workspace "$SUPERSET_WORKSPACE_ID" --local --json | jq -c '.sessions[] | {terminalId, exited, title}'
```
Note any terminal other than `$SUPERSET_TERMINAL_ID` that is busy or bound to a Claude
session (the output is `{"sessions":[…]}`, not a bare array). Also count this session's own background tasks, Monitors, scheduled wakeups and
open questions to Jake; each dies with the session.

## 3. Decide: clean close vs. confirm

- **All clear** (2a empty, 2b nothing still open, 2c no busy siblings, no loose ends of
  this session's own): print a one-line "nothing at stake, self-destructing" summary and go
  to step 4. Silent destruction is never appropriate, even with nothing to lose.
- **Anything outstanding**: `AskUserQuestion`, styled like a delete-confirmation dialog,
  succinct, naming exactly what is at risk. Options: **Run /close-out first** (the first
  option, and the recommended one when the loose ends are conversation-level: unfiled
  findings, unanswered questions, deferred promises), **Run /pick-up first** (when
  `IN_PROGRESS.md` items may already be done), **Close anyway (discard)**, **Cancel**.
  After either "first" option finishes, redo step 2 and come back to this decision; never
  proceed straight to step 4 on the stale picture. close-out writes `IN_PROGRESS.md`, so a
  decision it captures there no longer counts as at stake on the re-check.

## 4. Self-destruct

Resolve the inputs while the worktree still exists:

```bash
WT=$(git rev-parse --show-toplevel)
ROOT=$SUPERSET_ROOT_PATH                               # the project's root checkout
[ -d "$ROOT/.git" ] || ROOT=$(git rev-parse --path-format=absolute --git-common-dir | sed 's#/\.git$##')
SHA=$(git rev-parse HEAD)
```

Bookkeeping, still before the point of no return:

1. Remove this PR's entry from `~/.claude/state/pr-review-posted.jsonl` (match on `pr` and
   `repo`), per the global CLAUDE.md.
2. Release this session's `IN_PROGRESS.md` leases (a no-op when it holds none), so a closed tab
   doesn't keep an item looking held: `python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py release --workspace "$ROOT" --session "$CLAUDE_CODE_SESSION_ID"`.
3. Nothing else needs archiving: the script logs the recovery command to
   `~/.claude/state/self-destruct.log`.

Then, in this order:

1. **Write the final message now**, because nothing after the teardown call can be seen:
   what was removed, what was at stake (or "nothing"), the recovery command
   (`git -C "$ROOT" branch <branch> <sha>`), and the status line `⛏️ <label>` (emoji form,
   U+26CF U+FE0F). Name the branch and PR in the message; never print the workspace UUID.
2. **As the last tool call of the turn**, launch the detached teardown and write nothing
   after it:
   ```bash
   nohup sh ~/.claude/skills/self-destruct/scripts/teardown.sh \
     "$SUPERSET_WORKSPACE_ID" "$SUPERSET_TERMINAL_ID" "$ROOT" "$WT" "$BRANCH" "$SHA" \
     >/dev/null 2>&1 &
   ```
   Reading or executing the script *through* the symlink is fine; never `rm`, `ln` or write
   to a path inside `~/.claude/skills/self-destruct/` (it resolves into the ai-tools repo).

The script waits a few seconds, then hands off to `scripts/reap-workspace.sh`, the removal
step it shares with [[clean-sswts]]. That script archives the workspace with `--local` (removes the worktree
folder, keeps the branch), removes the folder itself if it somehow survived, prunes worktree
registrations, deletes the local branch with `git branch -D` from the root checkout, and
closes this terminal's pane (archiving alone can leave a dead, unresponsive tab). Every
step is logged to `~/.claude/state/self-destruct.log`; if the tab is still there afterwards,
read that file.

## Notes

- **Why detached.** Run inline, the teardown kills the very shell executing it midway
  (worktree gone → `cd` fails; terminal gone → no further steps; archive alone leaves a
  frozen tab). A `nohup`'d script started from `/` has no worktree to lose and keeps going.
- **`archive`, not `delete`.** Superset CLI 2.x renamed `workspaces delete` to `archive`
  (`delete` still works as a hidden alias). Always pass `--local`; without it the CLI
  targets cloud workspaces.
- **Single workspace only.** For sweeping many merged workspaces, [[clean-sswts]], which calls
  the same `reap-workspace.sh` once per workspace (inline, with no terminal ID, so it closes
  every tab in each). Fix removal bugs there once and both skills get them.
- **History.** This skill replaces `close-sswt` (same single-workspace teardown), updated
  for CLI 2.x, squash-merge-safe unpushed detection and the detached teardown.
- **Testing the script.** `SELF_DESTRUCT_DRY_RUN=1 SELF_DESTRUCT_DELAY=0
  SELF_DESTRUCT_LOG=/tmp/x.log sh scripts/teardown.sh …` prints the commands instead of
  running them.

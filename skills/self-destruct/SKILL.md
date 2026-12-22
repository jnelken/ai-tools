---
name: self-destruct
description: Immediately schedule safe cleanup of this session's merged Paradev worktree and terminal. Use on explicit self-destruct or reap requests, on a clear standalone "done?", or for the tab-only marker after a verified handoff.
disable-model-invocation: true
---

# Self-destruct

An explicit invocation for a merged, finished worktree authorizes an immediate reap. The
owning host checks the exact workspace, Git HEAD, merge, pending work and sibling terminals
before archiving it. A detached job survives the terminal it closes. The daily sweep is a
fallback for merges without a cleanup job.

Use `$close-out` for loose ends and `$pick-up` to verify existing `.in-progress/open.md` items.
A standalone `done?` invokes this workflow only when the conversation has no open questions
or unfinished work. Report open items if any remain.

## Artwork

Every path below that prints the artwork means: run this script, then paste its output
verbatim in a fenced block in the final reply. Tool output is hidden in focus mode, so the
art reaches Jake only when the reply itself carries it. Running the script alone is not
printing the artwork.

When close-out ran in this turn and came back clean, the artwork replaces close-out's
`SESSION WRAPPED — SAFE TO CLOSE` box: print close-out's recap lines without the box, then the
artwork last. Never print both.

```sh
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/scripts/random-art.py"
```

To review all named designs, run `python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/scripts/art-gallery.py"`.
Use `$ascii-fix` to visually audit or repair designs, and `$ascii-replace` to replace
one. Reviewing or editing artwork does not invoke the cleanup workflow.

## Handoff marker

When handoff calls this skill after verifying that a successor is running, use the tab-only
marker. The successor may share this workspace. Print the artwork, then end the reply with
the exact marker below. The sweep can close the old tab after its idle grace.

`⛏️ Handoff complete — this tab is reapable`

## Reap the current worktree

1. Verify the conversation and handoff are complete. Check the primary checkout's
   `.in-progress/open.md` for pending work on this branch. A pending decision or follow-up goes
   through close-out or pick-up before retrying. Delete each claimed item whose work this session finished
   (`lease.py finish --workspace <primary checkout> --session <exact session id> --match '<item text>'`),
   then release the rest (`lease.py release --workspace <primary checkout> --session <exact session id>`),
   which returns them to `open.md`.
2. Require both `SUPERSET_WORKSPACE_ID` and `SUPERSET_TERMINAL_ID`, a matching Paradev
   worktree, and `superset`, `git`, `gh` and `python3`. The root checkout, main/master, and
   any session missing these checks use the close-out path below.
3. Before sending the final reply, run:

   ```sh
   python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/jobs.py" submit \
     --current --close-current
   ```

   This preflights and submits the job. The current terminal is the only terminal
   authorized by `--close-current`. A rejected submission leaves the workspace in place.
   Report the returned reason and resolve loose ends before retrying. Preserve unmerged
   commits, dirty trees, this worktree's stashes and unknown terminal state. Stashes from
   other worktrees, or older than this worktree, are shared repo state and never block a
   reap. Unlabeled ones such as lint-staged backups block only when their base commit is
   one this worktree's HEAD visited.
4. Once the job is accepted, give the branch, PR if available, and job ID. Say **reap
   scheduled** and finish the turn promptly. The job records the verified outcome on the
   owning host. A job ID is a receipt. Query it with:

   ```sh
   python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/jobs.py" status JOB_ID
   ```

   A completed reap includes the recovery record in
   `~/.claude/state/reap-recovery.jsonl`. Report a definitive `reaped` state when it has
   been verified.

## Root checkout or missing current-session IDs

Run close-out. Keep the current root checkout and its terminal. An exact child workspace
this session created or was explicitly asked to reap has its own identity. Resolve its
owning host, workspace UUID, verified local HEAD and merged PR from the dispatch and
handoff evidence. Submit only an unambiguous target. Set HOST to `local` on its owning
machine or the Paradev host ID for a remote one.

```sh
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/jobs.py" submit \
  --host "$HOST" --workspace "$WORKSPACE_ID" --expected-head "$HEAD_SHA" \
  --repo "$REPO" --pr "$PR"
```

Report the child branch and PR with its job status or exact blocker. Before submitting,
make sure the child's agent has ended on a `⛏️` line: the reaper refuses a tab whose last
line is anything else, and a compacted or idle agent often has none. Send it
`superset terminals send --host "$HOST" --workspace "$WORKSPACE_ID" --terminal "$TERMINAL_ID" --text "Reply with exactly one line and nothing else: ⛏️ PR merged, nothing left in this session" --wait`.
A forwarded job is polled for the owning host's own verdict, which `jobs.py status` then
shows; it is not a removal: query it until it reports `reaped` or `gone` (the workspace is no longer listed), and confirm the
workspace is gone from `superset workspaces list --host "$HOST"`. Only then keep the
current terminal open and print the artwork (see Artwork). With no child to reap, print it
once close-out is clean. While a child is still blocked, report the blocker instead of
printing the artwork.

If a close was submitted but cannot be confirmed, report that once and add no `.in-progress/`
reminder to check it later: a submitted close needs no follow-up (Jake, 2026-12-22).

# Complete a PR workflow

## Required before reporting completion

1. Resolve the target repo's profile and confirm whether its work is finished, pushed, and has a PR. A WIP push, parked PR, unresolved gate, or a trunk the user has not marked complete follows the relevant hold in [post-pr](SKILL.md).
2. When finishing or resuming a named PR, check live sessions for an existing owner and recent history for an already-running or queued `/post-pr`. Route to the active owner or report the existing queue state. Otherwise start `/post-pr` in the same turn when the work profile authorizes it. A qualified run is never a Next item or a Decision.
3. Report the verified state and link each PR. Name the exact gate when a step remains outstanding. On a subsequent `merged?` or completion check, verify the PR state and follow the cleanup below if it has merged.

## After a verified merge

- **Remote.** A cleanup observer checks the primary checkout's `.in-progress/`, the current PR and open-PR queue (including merge/stack markers and follow-up records), and live sessions for queued or active work depending on the exact branch. A missing or failed lookup leaves the ref in place. When these sources establish that no follow-up or live session depends on it, run:

  ```sh
  python3 ~/.ai-tools/skills/post-pr/scripts/reap-remote-head.py OWNER/REPO PR --apply --follow-ups-clear
  ```

  The helper verifies the merge, same-repo head and base, unchanged SHA, protections and complete open-PR lookups. It uses an exact-SHA lease for deletion. It can be run without the flags to check GitHub and Git gates without deleting. Report its result before a local reap closes the session. Preserve the remote head at merge time and run this check separately afterwards. This applies only to the exact merged PR under review, never to a bulk sweep of remote branches.

- **Workspace.** After checking the remote ref, submit the exact merged workspace using
  the [shared reap job](SKILL.md#37-reap-the-sub-prs-sswt). Resolve its owning host, workspace
  UUID and verified local HEAD. Report the job ID or the exact blocker. For a plain Git
  worktree, apply the work profile's local cleanup checks instead.

## When a merge is queued

If the finished PR has a verified worktree workspace, register its exact PR and workspace
before ending the session. This applies both to GitHub auto-merge and to the internal-tools
rollup queue.

```sh
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/automations/reap-sswts/jobs.py" submit \
  --host "$HOST" --workspace "$WORKSPACE_ID" --expected-head "$HEAD_SHA" \
  --repo "$REPO" --pr "$PR" --watch
```

Use `--current` in place of `--host`, `--workspace` and `--expected-head` when running in the
exact worktree's Paradev terminal. A watch checks GitHub and retries transient gates on
the owning host. A `--current` watch also speaks for the tab that registered it: once the
PR merges, that tab is reaped on its finished turn even though it signed off 🟢, ⏳ or 🏁
before the merge, unless something was typed into it after the watch was registered. A
🙏, 🤷, ⚠️ or 🟡 sign-off, a `❖ Decisions` block or a worker block still holds it.
Sign off honestly (🟢 while the merge is pending); a later prompt puts the tab back under
the normal sign-off rule. The daily sweep covers workspaces without a job. Preserve explicit QA
and follow-up holds and report an ambiguous workspace as a gate.

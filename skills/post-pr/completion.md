# Complete a PR workflow

## Required before reporting completion

1. Resolve the target repo's profile and confirm whether its work is finished, pushed, and has a PR. A WIP push, parked PR, unresolved gate, or a trunk the user has not marked complete follows the relevant hold in [post-pr](SKILL.md).
2. When finishing or resuming a named PR, check live sessions for an existing owner and recent history for an already-running or queued `/post-pr`. Route to the active owner or report the existing queue state. Otherwise start `/post-pr` in the same turn when the work profile authorizes it. A qualified run is never a Next item or a Decision.
3. Report the verified state and link each PR. Name the exact gate when a step remains outstanding. On a subsequent `merged?` or completion check, verify the PR state and follow the cleanup below if it has merged.

## After a verified merge

- **Local.** Apply the work profile's cleanup checks and reuse [the existing reap path](SKILL.md#37-reap-the-sub-prs-sswt). When the merge is queued, let the existing merge-driven `reap-sswts` sweep check the local workspace after merge. It only covers eligible local workspaces on hosts where it runs. A session that observes a merge handles eligible leftovers, including paths outside that sweep, and reports the actual blocker if it cannot remove them.
- **Remote.** A cleanup observer checks the primary checkout's `IN_PROGRESS.md`, the current PR and open-PR queue (including merge/stack markers and follow-up records), and live sessions for queued or active work depending on the exact branch. A missing or failed lookup leaves the ref in place. When these sources establish that no follow-up or live session depends on it, run:

  ```sh
  python3 ~/.ai-tools/skills/post-pr/scripts/reap-remote-head.py OWNER/REPO PR --apply --follow-ups-clear
  ```

  The helper verifies the merge, same-repo head and base, unchanged SHA, protections and complete open-PR lookups. It uses an exact-SHA lease for deletion. It can be run without the flags to check GitHub and Git gates without deleting. Report its result before a local reap closes the session. Preserve the remote head at merge time and run this check separately afterwards. This applies only to the exact merged PR under review, never to a bulk sweep of remote branches.

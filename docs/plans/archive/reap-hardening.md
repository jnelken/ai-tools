# Harden Paradev workspace reaping

> **Status:** Implemented before 2026-12-25; archived by advance-roadmap. Evidence: `automations/reap-sswts/reap.py` is the single eligibility gate (recovery refs under `refs/reap-recovery/`); `skills/self-destruct/scripts/reap-workspace.sh` delegates to it; `automations/reap-sswts/com.jake.reap-jobs.plist` retries every 300s; every open thread is checked.

> **Suggested execution:** Sonnet with high reasoning — destructive cleanup needs careful verification across scheduling, terminal state, and Git. Step up to Opus for a competing ownership policy, or step down to Haiku for read-only status checks.

## Status

The implementation uses one safety gate. Explicit self-destruct durably submits before
sign-off. Tracked merges and transient blockers are checked every five minutes and the
10 a.m. sweep covers untracked workspaces.

## Decisions

The owning host checks and removes one exact workspace. A remote submission receives
an acknowledgment before its originating job is marked forwarded. Local environment
files, this worktree's stashes, and unresolved ownership remain blockers. Stashes from
other worktrees or older than this worktree do not block.
Successful removal keeps a Git recovery ref.

## Findings

- Local Paradev archives a registered workspace after Git removes a clean worktree.
  Its terminal endpoint then returns an explicit missing-workspace error. The active
  workspace list independently verifies archive.
- Git can delete ignored environment files even during non-force worktree removal.
  The gate checks environment-file names without opening their contents.
- Codex's idle placeholder and zsh's right-aligned clock are included in the empty
  prompt fixtures. Draft input and unknown prompt layouts still block.
- A live disposable workspace passed the reaper and independent checks for absent
  registration, branch and path. Its recovery ref resolved.
- A disposable command terminal on jake2 returned the transport receipt before exit.

## Open threads

- [x] Unify eligibility and strengthen the remover.
- [x] Submit immediate jobs and track queued PR merges.
- [x] Exercise failure, retry and host routing with fixtures.
- [x] Record the two-host rollout checks.

## Approach

The board, sweep and detached jobs use the same per-workspace reaper. The release
installs a host-local retry LaunchAgent alongside the existing daily sweep.
The rollout checks the deployed Git revision and both launchd registrations on each
owning host.

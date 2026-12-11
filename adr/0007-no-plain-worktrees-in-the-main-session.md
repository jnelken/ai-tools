# ADR 0007: The main session creates Paradev workspaces, not plain worktrees

- **Status:** Accepted
- **Decision date:** 2026-12-11

## Context

Repos like api and woodrow install their git hooks through workspace setup. `just install` runs `pnpm install`, whose `prepare` script generates husky's `.husky/_`. Git config points `core.hooksPath` at that relative path. A worktree made with a plain `git worktree add` skips setup. Its `.husky/_` doesn't exist, so commits and pushes from it run no hooks.

On 2026-12-10 the main session created api worktrees by hand. It had fallen back that way once when Paradev showed jake1 offline, then kept doing it. api#1898 was pushed docs-only from one of them, past api's pre-push hook that forbids docs-only PRs. Plain worktrees also escape Paradev's tracking and post-merge cleanup, which left cleanup as a manual note.

A `/subtask` fork made the woodrow worktree for #2134 the same way. Forks and other subagents fan work out, and Jake wants them to keep that ability.

## Decision

`hooks/plain-worktree-guard.sh` is a PreToolUse hook on Bash. It blocks `git worktree add` in the main session. The main session creates a Paradev workspace, and if Paradev is unavailable it asks Jake. It never falls back to a plain worktree.

Calls from subagents are allowed. Their hook input carries `agent_id`, which covers Agent-tool subagents and `/subtask` forks. Their missing hooks are installed by `/post-pr` step 1 before anything pushes: it checks that `core.hooksPath` exists and runs the repo's install when it doesn't.

A throwaway worktree that never commits or pushes can bypass the guard with `# plain-worktree-ok`. archived-flag-cleanup's `/tmp` merge check is the only such case today.

## Alternatives considered

- **Install hooks after every plain `git worktree add`.** That leaves the worktree untracked by Paradev and depends on every skill remembering the step. Jake preferred banning the main-session case outright.
- **A guard on `git push` that checks hooks exist.** It would cover every path, but resolving which worktree a compound command pushes from is fragile.
- **Banning subagents too.** That would break `/subtask` and other fan-out work, which Jake asked to keep.

## Consequences

- Main-session worktrees get workspace setup, hooks, tracking and cleanup.
- Subagent worktrees still skip setup until `/post-pr` runs. A subagent that pushes outside `/post-pr` can still skip hooks.
- Worktrees Claude Code creates itself (`isolation: "worktree"`, `--worktree`) never go through Bash, so this guard doesn't see them.

## References

- `hooks/plain-worktree-guard.sh` and `hooks/tests/plain-worktree-guard.test.sh`
- `skills/post-pr/SKILL.md` step 1
- Claude Code hooks reference: the `agent_id` common input field

#!/usr/bin/env bash
# Claude Code PreToolUse hook on Bash: the main session may not create plain
# git worktrees (`git worktree add`). It creates a Paradev workspace instead.
#
# Why: a plain worktree skips the repo's workspace setup (`just install`), so
# husky's generated `.husky/_` is missing and the relative
# `core.hooksPath=.husky/_` points at nothing. Pushes then skip the repo's
# hooks: api#1898 (2026-12-10) went out docs-only, which api's pre-push hook
# forbids, from a plain worktree. Paradev workspaces run the setup, and they
# are also tracked, cleaned up after merge, and visible to Jake. See
# adr/0007-no-plain-worktrees-in-the-main-session.md.
#
# Subagents (hook input carries `agent_id`: Agent-tool subagents and the
# background forks /subtask starts) may still create plain worktrees. Their
# hooks get installed before any push by /post-pr step 1. Worktrees that
# Claude Code creates itself (`isolation: "worktree"`, --worktree) never go
# through Bash, so this hook does not see them.
#
# Blocks (exit 2, reason on stderr). Quoted text is ignored. Append
# `# plain-worktree-ok` to bypass, only for a throwaway worktree that never
# commits or pushes (for example archived-flag-cleanup's /tmp merge check).
#
# Tests: bash hooks/tests/plain-worktree-guard.test.sh

set -uo pipefail

input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null) || exit 0
[[ -n "$cmd" ]] || exit 0
[[ "$cmd" == *"# plain-worktree-ok"* ]] && exit 0
[[ "$cmd" == *worktree* ]] || exit 0

# Subagents are allowed (see above).
agent_id=$(printf '%s' "$input" | jq -r '.agent_id // empty' 2>/dev/null) || agent_id=""
[[ -n "$agent_id" ]] && exit 0

# Drop quoted spans so prose (commit messages, --prompt text) cannot match,
# then split the command into simple commands on ; & | and newlines.
bare=$(printf '%s\n' "$cmd" | perl -0777 -pe 's/(\\.)|\x27[^\x27]*\x27|"(?:[^"\\]|\\.)*"/defined $1 ? $1 : ""/gse')

blocked=0
while IFS= read -r seg; do
  # `git [global options] worktree add ...`, e.g. `git -C <repo> worktree add`.
  printf '%s' "$seg" | grep -Eq '(^|[[:space:]])git([[:space:]]+[^[:space:]]+)*[[:space:]]+worktree[[:space:]]+add([[:space:]]|$)' || continue
  blocked=1
done < <(printf '%s\n' "$bare" | tr ';&|' '\n\n\n')

((blocked == 0)) && exit 0

{
  echo "Blocked by plain-worktree-guard: the main session doesn't create plain git worktrees."
  echo "  Create a Paradev workspace instead (MCP workspaces_create, or"
  echo "  'superset workspaces create --host <id> --project <id> --branch <branch>')."
  echo "  Its setup installs the repo's git hooks; a plain worktree skips them."
  echo "  If Paradev is unavailable, ask Jake rather than falling back to a plain worktree."
  echo "  Subagents may still create plain worktrees."
  echo "Append '# plain-worktree-ok' only for a throwaway worktree that never commits or pushes."
} >&2
exit 2

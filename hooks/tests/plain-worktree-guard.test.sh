#!/usr/bin/env bash
# Behaviour matrix for plain-worktree-guard.sh. Run: bash hooks/tests/plain-worktree-guard.test.sh
HOOK="${1:-$(cd "$(dirname "$0")/.." && pwd -P)/plain-worktree-guard.sh}"
pass=0; fail=0

run() { # run <command> [agent_id] → BLOCK | PASS | ERROR(status)
  jq -n --arg c "$1" --arg a "${2:-}" \
    'if $a == "" then {tool_input:{command:$c}} else {tool_input:{command:$c}, agent_id:$a, agent_type:"fork"} end' \
    | bash "$HOOK" >/dev/null 2>&1
  case $? in 0) echo PASS;; 2) echo BLOCK;; *) echo "ERROR($?)";; esac
}
expect() { # expect <want> <label> <command> [agent_id]
  local got; got=$(run "$3" "${4:-}")
  if [[ "$got" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want $1, got $got"; fi
}

# Main session creating a plain worktree (block)
expect BLOCK "plain worktree add"        'git worktree add -b jake/x ../x origin/main'
expect BLOCK "git -C repo worktree add"  'git -C ~/code/api worktree add -q -b jake/x "$wt" origin/main'
expect BLOCK "after cd &&"               'cd ~/code/api && git worktree add ../x'
expect BLOCK "second command in a chain" 'git fetch -q origin main; git worktree add ../x origin/main'
expect BLOCK "multi-line command"        $'wt=/tmp/x\ngit worktree add "$wt"'
expect BLOCK "with -f and /tmp path"     'git worktree add -f -b _integration_check /tmp/integ origin/main'

# Subagents (pass)
expect PASS  "subagent worktree add"     'git worktree add -b jake/x ../x origin/main' 'agent-abc123'
expect PASS  "fork worktree add"         'git -C ~/code/woodrow worktree add -q -b jake/y "$wt" origin/main' 'aaa2b531b510e6083'

# Not a worktree add (pass)
expect PASS  "worktree list"             'git worktree list'
expect PASS  "worktree remove"           'git worktree remove /Users/jake/.paradev/worktrees/api/jake/x'
expect PASS  "worktree prune"            'git worktree prune'
expect PASS  "unrelated command"         'git status'
expect PASS  "prose mentions it"         'git commit -m "docs: never run git worktree add by hand"'
expect PASS  "echo of the command"       "echo 'git worktree add ../x'"
expect PASS  "grep for it"               'grep -rn "worktree add" skills'
expect PASS  "bypass comment"            'git worktree add -f /tmp/integ origin/main # plain-worktree-ok'
expect PASS  "empty command"             ''

echo "plain-worktree-guard: $pass passed, $fail failed"
((fail == 0))

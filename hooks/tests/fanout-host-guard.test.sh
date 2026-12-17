#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
printf '#!/bin/sh\necho jake1\n' > "$scratch/hostname"
chmod +x "$scratch/hostname"

expect() {
  local expected="$1" used="$2" label="$3" payload="$4" rc=0
  printf '%s\n' "$payload" |
    env PATH="$scratch:$PATH" AGENT_MACHINE="${MACHINE:-work-mac}" HOST_MEM_FAKE_USED="$used" \
      python3 "$ROOT/hooks/fanout-host-guard.py" >"$scratch/out" 2>"$scratch/err" || rc=$?
  if [[ "$rc" != "$expected" ]]; then
    echo "FAIL $label expected $expected, got $rc"
    cat "$scratch/out" "$scratch/err"
    exit 1
  fi
}

heavy='{"tool_name":"Agent","tool_input":{"prompt":"Run pnpm install then pnpm run typecheck."}}'
expect 2 50 'Claude heavy brief' "$heavy"
grep -q 'host-mem check --host jake2' "$scratch/err"
expect 2 50 'Workflow script' '{"tool_name":"Workflow","tool_input":{"script":"await agent({prompt: \"start a dev server\"})"}}'
expect 2 50 'Heavy role' '{"tool_name":"Agent","tool_input":{"subagent_type":"implementer","prompt":"Check feature"}}'
expect 2 50 'Codex plaintext' '{"tool_name":"spawn_agent","tool_input":{"agent_type":"worker","message":"Create a worktree via git worktree add and run tests"}}'
expect 2 50 'Codex encrypted' '{"tool_name":"collaborationspawn_agent","tool_input":{"message":"gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="}}'
expect 0 50 'Codex researcher allowed' '{"tool_name":"collaborationspawn_agent","tool_input":{"agent_type":"researcher","message":"gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="}}'
expect 0 50 'Claude Explore allowed' '{"tool_name":"Agent","tool_input":{"subagent_type":"Explore","prompt":"Identify where we run tests"}}'
expect 2 91 'Hot laptop holds Explore' '{"tool_name":"Agent","tool_input":{"subagent_type":"Explore","prompt":"Search for imports"}}'
expect 0 50 'Local placement override' '{"tool_name":"Agent","tool_input":{"prompt":"fanout-local-ok: jake2 offline\nInstall dependencies"}}'
expect 2 91 'Override requires local headroom' '{"tool_name":"Agent","tool_input":{"prompt":"fanout-local-ok: jake2 offline\nInstall dependencies"}}'
MACHINE=personal-mac expect 0 91 'Personal profile skips check' "$heavy"
expect 0 50 'Malformed hook payload passes' 'bad-json'
echo 'fanout-host-guard: 12 passed'

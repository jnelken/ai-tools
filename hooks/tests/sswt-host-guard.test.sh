#!/usr/bin/env bash
# Behaviour matrix for sswt-host-guard.sh. Run: bash hooks/tests/sswt-host-guard.test.sh
HOOK="${1:-$(cd "$(dirname "$0")/.." && pwd -P)/sswt-host-guard.sh}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
export HOME="$fixture"
export HOST_MEM_FAKE_USED=50
pass=0; fail=0

run() { # run <command> → BLOCK | PASS | ERROR(status); machine check bypassed
  jq -n --arg c "$1" '{tool_input:{command:$c}}' | SSWT_GUARD_FORCE=1 bash "$HOOK" >/dev/null 2>&1
  case $? in 0) echo PASS;; 2) echo BLOCK;; *) echo "ERROR($?)";; esac
}
expect() { # expect <want> <label> <command>
  local got; got=$(run "$3")
  if [[ "$got" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want $1, got $got"; fi
}

# No --host (block)
expect BLOCK "workspaces create, no host"  'superset workspaces create --project p --branch b --agent claude --prompt "x"'
expect BLOCK "ws create, no host"          'superset ws create --project p --branch b'
expect BLOCK "--local is not a host"       'superset ws create --local --project p --branch b'
expect BLOCK "global flag before ws"       'superset --json ws create --project p --branch b'
expect BLOCK "after cd &&"                 'cd ~/x && superset ws create --project p --branch b'
expect BLOCK "second command in a chain"   'superset hosts list; superset ws create --project p --branch b'
expect BLOCK "multi-line command"          $'echo hi\nsuperset workspaces create --project p --branch b'
expect BLOCK "host only in other command"  'superset hosts list --host abc && superset ws create --project p --branch b'

remote='superset ws create --host 5f5aff3dec6113da62545abf567f8d10 --project p --branch b'
local_agent='superset ws create --host 896a8c9f35f5ec59973774b4262feb71 --project p --branch b --agent codex'
expect BLOCK "jake2 without cache" "$remote"
HOST_MEM_FAKE_USED=93 "$ROOT/bin/host-mem" check --host jake2 >/dev/null
expect BLOCK "jake2 held" "$remote"
HOST_MEM_FAKE_USED=80 "$ROOT/bin/host-mem" check --host jake2 >/dev/null
expect BLOCK "jake2 hold at 80" "$remote"
HOST_MEM_FAKE_USED=79 "$ROOT/bin/host-mem" check --host jake2 >/dev/null
expect PASS "jake2 resumes below 80" "$remote"
cache="$HOME/.claude/state/host-mem/jake2.json"
jq '.ts -= 121' "$cache" > "$cache.tmp" && mv "$cache.tmp" "$cache"
expect BLOCK "jake2 stale cache" "$remote"
HOST_MEM_FAKE_USED=bad "$ROOT/bin/host-mem" check --host jake2 >/dev/null
expect PASS "jake2 unknown cache passes" "$remote"
jq -n --arg c "$remote" '{tool_input:{command:$c}}' |
  SSWT_GUARD_FORCE=1 bash "$HOOK" | jq -e '.systemMessage | contains("memory is unknown")' >/dev/null || exit 1
"$ROOT/bin/host-mem" check --host jake2 >/dev/null
expect PASS "quoted host is checked" 'superset ws create --host="5f5aff3dec6113da62545abf567f8d10"'
HOST_MEM_FAKE_USED=91 expect BLOCK "jake1 hot with agent" "$local_agent"
HOST_MEM_FAKE_USED=91 expect PASS "explicit bypass" "$local_agent # sswt-host-ok"
expect PASS "jake1 has headroom" "$local_agent"
expect BLOCK "host argument inside prompt doesn't count" 'superset ws create --prompt "--host jake2"'
expect PASS "agent argument inside prompt doesn't count" 'superset ws create --host jake1 --prompt "--agent codex"'

expect BLOCK "quoted bypass marker is ordinary prompt text" 'superset ws create --prompt "# sswt-host-ok"'
expect BLOCK "create after an earlier comment" $'git status # first command\nsuperset ws create'
expect BLOCK "line-continuation create" $'superset ws \\\ncreate'
# Deliberate host (pass)
expect PASS  "--host jake2"                'superset workspaces create --host 5f5aff3dec6113da62545abf567f8d10 --project p --branch b'
expect PASS  "--host jake1"                'superset ws create --host 896a8c9f35f5ec59973774b4262feb71 --project p --branch b'
expect PASS  "--host=id form"              'superset ws create --host=abc --project p --branch b'
expect PASS  "--host after other flags"    'superset ws create --project p --branch b --agent claude --host abc'
expect PASS  "--host id from variable"     'superset ws create --host "$H" --project p --branch b'
expect PASS  "bypass comment"              'superset ws create --local --project p --branch b # sswt-host-ok'

# Not a create (pass)
expect PASS  "workspaces list"             'superset workspaces list --local --json'
expect PASS  "terminals create"            'superset terminals create --local --workspace w'
expect PASS  "workspaces delete"           'superset workspaces delete w'
expect PASS  "unrelated command"           'git status'
expect PASS  "prose mentions create"       'git commit -m "docs: superset ws create needs --host"'
expect PASS  "prompt text mentions it"     'superset ws create --host abc --project p --branch b --prompt "run superset ws create --local later"'
expect PASS  "echo of the command"         "echo 'superset ws create --project p'"

# Machine gating (no SSWT_GUARD_FORCE): a non-jake1 hostname or non-work-mac profile never blocks.
gate() { # gate <hostname> <machine> → exit status
  local cfg; cfg=$(mktemp)
  jq -n --arg m "$2" '{machine:$m}' > "$cfg"
  local bin; bin=$(mktemp -d)
  printf '#!/bin/sh\necho %s\n' "$1" > "$bin/hostname"; chmod +x "$bin/hostname"
  jq -n '{tool_input:{command:"superset ws create --project p --branch b"}}' \
    | env -u AGENT_MACHINE PATH="$bin:$PATH" AGENT_PROFILES_CONFIG="$cfg" bash "$HOOK" >/dev/null 2>&1
  local rc=$?; rm -rf "$cfg" "$bin"; echo $rc
}
check() { # check <want-rc> <label> <hostname> <machine>
  local got; got=$(gate "$3" "$4")
  if [[ "$got" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want rc $1, got $got"; fi
}
check 2 "jake1 + work-mac blocks"          jake1 work-mac
check 0 "jake2 + work-mac allows"          jake2 work-mac
check 0 "jake1 + personal-mac allows"      jake1 personal-mac
check 0 "other host allows"                JXIV  personal-mac

echo "sswt-host-guard: $pass passed, $fail failed"
[[ $fail -eq 0 ]]

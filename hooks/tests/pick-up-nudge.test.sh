#!/usr/bin/env bash
# Behaviour matrix for pick-up-nudge.sh. Run: bash tests/pick-up-nudge.test.sh
HOOK="${1:-$(cd "$(dirname "$0")/.." && pwd -P)/pick-up-nudge.sh}"
pass=0; fail=0
TMP=$(mktemp -d "${TMPDIR:-/tmp}/pick-up-nudge-test-$$-XXXXXX")
trap 'rm -rf "$TMP"' EXIT
git -C "$TMP" init -q
mkdir -p "$TMP/.claude"
F="$TMP/.claude/IN_PROGRESS.md"
TODAY=2026-10-07 # a Wednesday, ISO week 2026-41

# run <file contents or "-" for no file> — prints SILENT, OFFER, SWEEP or RESET
run() {
  if [[ "$1" == "-" ]]; then rm -f "$F"; else printf '%s' "$1" > "$F"; fi
  local out; out=$(cd "$TMP" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK")
  local ctx; ctx=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null)
  if [[ -z "$out" ]]; then echo SILENT
  elif [[ "$ctx" == *"pick-up\` skill with args \`sweep\`"* ]]; then echo SWEEP
  elif [[ "$ctx" == *"offer to run \`/pick-up\`"* ]]; then echo OFFER
  elif [[ "$ctx" == Reset* ]]; then echo RESET
  else echo "UNKNOWN: $out"; fi
}

expect() { # expect <want> <label> <got>
  if [[ "$3" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want $1, got $3"; fi
}

EMPTY=$'# In Progress\n\n_Nothing outstanding._\n'
open_file() { printf '# In Progress\n\n_Last updated: %s (close-out)_\n\n## Blocked (untracked)\n- [ ] thing\n\n## Close-out sessions\n- %s — abc\n' "$1" "$1"; }

expect SILENT "no file"                       "$(run -)"
expect OFFER  "open, reconciled this week"    "$(run "$(open_file 2026-10-05)")"
expect SWEEP  "open, reconciled last week"    "$(run "$(open_file 2026-10-04)")"
expect SWEEP  "open, reconciled long ago"     "$(run "$(open_file 2026-09-24)")"
expect SWEEP  "open, no date"                 "$(run $'# In Progress\n\n- [ ] thing\n')"
expect RESET  "nothing open resets"           "$(run $'# In Progress\n\n_Last updated: 2026-09-24_\n\n## Close-out sessions\n- 2026-09-24 — abc\n')"
expect "$EMPTY" "reset writes the empty template" "$(cat "$F")"$'\n'
expect SILENT "already empty template"        "$(run "$EMPTY")"
URGENT=$'# In Progress\n\n_Last updated: 2026-09-24_\n\n## Urgent, tracked elsewhere\n- CON-1234 — prod writes failing\n\n## Close-out sessions\n- 2026-09-24 — abc\n'
expect SILENT "only urgent pointers"          "$(run "$URGENT")"
expect "$URGENT" "urgent-only file untouched" "$(cat "$F")"$'\n'

# Deferred items: "[not before YYYY-MM-DD]" later than today is open but not due.
def_file() { printf '# In Progress\n\n_Last updated: %s (close-out)_\n\n- [ ] [not before %s] later thing\n- [ ] [not before %s] other later thing\n' "$1" "$2" "$3"; }
expect SILENT "only deferred, reconciled this week" "$(run "$(def_file 2026-10-05 2026-10-08 2026-11-01)")"
expect SILENT "only deferred, reconciled long ago"  "$(run "$(def_file 2026-09-24 2026-10-08 2026-11-01)")"
expect "$(def_file 2026-09-24 2026-10-08 2026-11-01)" "deferred-only file untouched" "$(cat "$F")"
expect OFFER  "deferred item due today counts"      "$(run "$(def_file 2026-10-05 2026-10-07 2026-11-01)")"
expect OFFER  "deferred item past due counts"       "$(run "$(def_file 2026-10-05 2026-10-01 2026-11-01)")"
MIXED=$'# In Progress\n\n_Last updated: 2026-10-05 (close-out)_\n\n- [ ] active thing\n- [ ] [not before 2026-11-01] later thing\n'
expect OFFER  "active plus deferred offers"         "$(run "$MIXED")"
ctx=$(cd "$TMP" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK" | jq -r '.hookSpecificOutput.additionalContext')
[[ "$ctx" == *"(1 open item, plus 1 deferred (not due yet))"* ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: mixed message count text — got $ctx"; }
expect SWEEP  "active plus deferred, stale week"    "$(run "${MIXED/2026-10-05/2026-09-24}")"
expect OFFER  "malformed date is an ordinary item"  "$(run $'# In Progress\n\n_Last updated: 2026-10-05 (close-out)_\n\n- [ ] [not before soon] thing\n')"

# A linked worktree has no copy of the gitignored file: the hook reads the primary checkout's.
git -C "$TMP" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
WT="$TMP-wt"; git -C "$TMP" worktree add -q "$WT" -b wt-branch
trap 'rm -rf "$TMP" "$WT"' EXIT
run_wt() { printf '%s' "$1" > "$F"; local out ctx; out=$(cd "$WT" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK")
  ctx=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null)
  if [[ -z "$out" ]]; then echo SILENT; elif [[ "$ctx" == *"args \`sweep\`"* ]]; then echo SWEEP
  elif [[ "$ctx" == *"offer to run \`/pick-up\`"* ]]; then echo OFFER; else echo "UNKNOWN: $out"; fi; }
expect OFFER  "worktree: reads primary checkout's file"  "$(run_wt "$(open_file 2026-10-05)")"
expect SWEEP  "worktree: stale file sweeps"              "$(run_wt "$(open_file 2026-09-24)")"
expect SILENT "worktree: nothing open stays silent"      "$(run_wt "$EMPTY")"
printf '%s' "$(open_file 2026-09-24)" > "$F"
ctx=$(cd "$WT" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK" | jq -r '.hookSpecificOutput.additionalContext')
[[ "$ctx" == *"for $(cd "$TMP" && pwd -P),"* ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: worktree sweep names the primary checkout — got $ctx"; }

echo "pick-up-nudge: $pass passed, $fail failed"
(( fail == 0 ))

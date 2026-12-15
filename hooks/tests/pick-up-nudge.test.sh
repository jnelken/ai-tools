#!/usr/bin/env bash
# Behaviour matrix for pick-up-nudge.sh. Run: bash tests/pick-up-nudge.test.sh
HOOK="${1:-$(cd "$(dirname "$0")/.." && pwd -P)/pick-up-nudge.sh}"
pass=0; fail=0
TMP=$(mktemp -d "${TMPDIR:-/tmp}/pick-up-nudge-test-$$-XXXXXX")
SESS=$(mktemp -d "${TMPDIR:-/tmp}/pick-up-nudge-sessions-$$-XXXXXX") # fake ~/.claude/sessions
trap 'rm -rf "$TMP" "$SESS"' EXIT
export IN_PROGRESS_SESSIONS_DIR="$SESS"
git -C "$TMP" init -q
D="$TMP/.in-progress"
F="$D/open.md"
TODAY=2026-10-07 # a Wednesday, ISO week 2026-41

# run <file contents or "-" for no file> — prints SILENT, SWEEP or RESET
run() {
  rm -rf "$D"; [[ "$1" == "-" ]] || { mkdir -p "$D"; printf '%s' "$1" > "$F"; }
  local out; out=$(cd "$TMP" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK")
  local ctx; ctx=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null)
  if [[ -z "$out" ]]; then echo SILENT
  elif [[ "$ctx" == *"pick-up\` skill with args \`sweep\`"* ]]; then echo SWEEP
  elif [[ "$ctx" == Reset* ]]; then echo RESET
  elif [[ "$ctx" == Leased* ]]; then echo LEASED
  else echo "UNKNOWN: $out"; fi
}

expect() { # expect <want> <label> <got>
  if [[ "$3" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want $1, got $3"; fi
}

EMPTY=$'# In Progress\n\n_Nothing outstanding._\n'
open_file() { printf '# In Progress\n\n_Last updated: %s (close-out)_\n\n## Blocked (untracked)\n- [ ] thing\n\n## Close-out sessions\n- %s — abc\n' "$1" "$1"; }

expect SILENT "no file"                       "$(run -)"
expect SILENT "open, reconciled this week: no offer"    "$(run "$(open_file 2026-10-05)")"
expect SWEEP  "open, reconciled last week"    "$(run "$(open_file 2026-10-04)")"
expect SWEEP  "open, reconciled long ago"     "$(run "$(open_file 2026-09-24)")"
expect SWEEP  "open, no date"                 "$(run $'# In Progress\n\n- [ ] thing\n')"
expect RESET  "nothing open resets"           "$(run $'# In Progress\n\n_Last updated: 2026-09-24_\n\n## Close-out sessions\n- 2026-09-24 — abc\n')"
expect "$EMPTY" "reset writes the empty template" "$(cat "$F")"$'\n'
expect SILENT "already empty template"        "$(run "$EMPTY")"
URGENT=$'# In Progress\n\n_Last updated: 2026-09-24_\n\n## Urgent, tracked elsewhere\n- CON-1234 — prod writes failing\n\n## Close-out sessions\n- 2026-09-24 — abc\n'
expect SILENT "only urgent pointers"          "$(run "$URGENT")"
expect "$URGENT" "urgent-only file untouched" "$(cat "$F")"$'\n'

# Scheduled items: "[not before …]" later than now moves to scheduled.md and doesn't count.
def_file() { printf '# In Progress\n\n_Last updated: %s (close-out)_\n\n- [ ] [not before %s] later thing\n- [ ] [not before %s] other later thing\n' "$1" "$2" "$3"; }
expect SILENT "only scheduled, reconciled this week" "$(run "$(def_file 2026-10-05 2026-10-08 2026-11-01)")"
expect SILENT "only scheduled, reconciled long ago"  "$(run "$(def_file 2026-09-24 2026-10-08 2026-11-01T09:00Z)")"
[[ "$(grep -c 'later thing' "$D/scheduled.md")" == 2 && "$(grep -c 'later thing' "$F")" == 0 ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: scheduled items move to scheduled.md"; }
expect SILENT "scheduled item due today counts"      "$(run "$(def_file 2026-10-05 2026-10-07 2026-11-01)")"
expect SILENT "scheduled item past due counts"       "$(run "$(def_file 2026-10-05 2026-10-06T23:00Z 2026-11-01)")"
expect SILENT "scheduled time later today waits"     "$(run "$(def_file 2026-10-05 2026-10-07T23:59Z 2026-11-01)")"
MIXED=$'# In Progress\n\n_Last updated: 2026-10-05 (close-out)_\n\n- [ ] active thing\n- [ ] [not before 2026-11-01] later thing\n'
expect SILENT "active plus scheduled offers"        "$(run "$MIXED")"
expect SWEEP  "active plus scheduled, stale week"    "$(run "${MIXED/2026-10-05/2026-09-24}")"
expect SILENT "malformed date is an ordinary item"  "$(run $'# In Progress\n\n_Last updated: 2026-10-05 (close-out)_\n\n- [ ] [not before soon] thing\n')"

# Claimed items and punch-in ownership records never count.
expect SILENT "only a leased item" "$(run $'# In Progress\n\n_Last updated: 2026-09-24_\n\n- [ ] held\n  - Lease: s1 | codex | elsewhere | expected 2026-10-07T19:00Z\n')"
[[ -f "$D/claimed.md" ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: leased item moves to claimed.md"; }
expect RESET  "only a punch-in: no offer, open.md emptied" "$(run $'# In Progress\n\n_Last updated: 2026-09-24_\n\n<!-- agent-work:c1 -->\n- [ ] Ticket: none | Session: c1 | Provider: codex | Model: m\n<!-- /agent-work:c1 -->\n')"
grep -q 'agent-work:c1' "$D/owners.md" && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: punch-in kept in owners.md"; }

# An item whose Owner anchor names a live session is leased to it before counting, so no sweep.
OWNER_ID=11111111-2222-3333-4444-555555555555
printf '{"sessionId":"%s","pid":%s,"name":"layout"}' "$OWNER_ID" "$$" > "$SESS/$$.json"
OWNED=$'# In Progress\n\n_Last updated: 2026-09-24_\n\n## Layout\nOwner session '"$OWNER_ID"$'.\n- [ ] S2 sidebar\n'
expect LEASED "live owner: item leased, no sweep"  "$(run "$OWNED")"
grep -q "Lease: $OWNER_ID" "$D/claimed.md" 2>/dev/null && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: owned item moves to claimed.md"; }
rm -f "$SESS/$$.json"
expect SWEEP  "dead owner: stale week still sweeps" "$(run "$OWNED")"

# A legacy single file is migrated into the folder, and the note says so.
rm -rf "$D"; mkdir -p "$TMP/.claude"; printf '%s' "$(open_file 2026-10-05)" > "$TMP/.claude/IN_PROGRESS.md"
ctx=$(cd "$TMP" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK" | jq -r '.hookSpecificOutput.additionalContext')
[[ "$ctx" == Moved* && "$ctx" != *"/pick-up"* && ! -e "$TMP/.claude/IN_PROGRESS.md" && -f "$F" ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: legacy migration — got $ctx"; }

# A linked worktree has no copy of the gitignored file: the hook reads the primary checkout's.
git -C "$TMP" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
WT="$TMP-wt"; git -C "$TMP" worktree add -q "$WT" -b wt-branch
trap 'rm -rf "$TMP" "$WT" "$SESS"' EXIT
run_wt() { rm -rf "$D"; mkdir -p "$D"; printf '%s' "$1" > "$F"; local out ctx; out=$(cd "$WT" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK")
  ctx=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null)
  if [[ -z "$out" ]]; then echo SILENT; elif [[ "$ctx" == *"args \`sweep\`"* ]]; then echo SWEEP
  else echo "UNKNOWN: $out"; fi; }
expect SILENT "worktree: reads primary checkout's file"  "$(run_wt "$(open_file 2026-10-05)")"
expect SWEEP  "worktree: stale file sweeps"              "$(run_wt "$(open_file 2026-09-24)")"
expect SILENT "worktree: nothing open stays silent"      "$(run_wt "$EMPTY")"
rm -rf "$D"; mkdir -p "$D"; printf '%s' "$(open_file 2026-09-24)" > "$F"
ctx=$(cd "$WT" && PICK_UP_NUDGE_TODAY=$TODAY bash "$HOOK" | jq -r '.hookSpecificOutput.additionalContext')
[[ "$ctx" == *"for $(cd "$TMP" && pwd -P),"* ]] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: worktree sweep names the primary checkout — got $ctx"; }

echo "pick-up-nudge: $pass passed, $fail failed"
(( fail == 0 ))

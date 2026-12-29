#!/usr/bin/env bash
# Stop hook: speak the session's sign-off status line through Voicebox, e.g.
# "dubsketch. Blocked. Needs Vercel token." (ADR 0013, DEV-221).
#
# Off unless ~/.claude/voice/enabled exists. Prints nothing and always exits 0:
# a speech problem must never touch the turn. The lookup and the request run in
# a detached subshell, so the turn never waits on them.
#
# Test seam: VOICE_LOCK_WAIT_SECONDS overrides the 30s lock wait.

set -u # NOT -e: every failure is a silent no-op

voice_dir="${HOME:-}/.claude/voice"
[ -f "$voice_dir/enabled" ] || exit 0
command -v jq >/dev/null 2>&1 || exit 0
command -v curl >/dev/null 2>&1 || exit 0
command -v perl >/dev/null 2>&1 || exit 0

# jq reads stdin itself: a shell variable would silently drop NUL bytes and
# "repair" malformed input. Exactly one JSON object gets through.
input=$(jq -cs 'select(length == 1) | .[0] | objects' 2>/dev/null) || exit 0

# Last non-blank line of the final message. Empty on malformed input, a missing
# message, or a turn another Stop hook already continued.
line=$(printf '%s' "$input" | jq -r '
  select(.stop_hook_active != true)
  | .last_assistant_message | strings
  | split("\n") | map(select(test("\\S"))) | last // empty
  | gsub("^\\s+|\\s+$"; "")' 2>/dev/null) || exit 0

# Current sign-offs (instructions/providers/claude-development.md), then the
# retired ones DEV-221 names. 🟡 🟢 ⏳ (still running) and 💬 are never spoken.
case "$line" in
  "🙏"*) glyph="🙏" word="Hands-on" ;;
  "🤷"*) glyph="🤷" word="Blocked" ;;
  "⚠"*) glyph="⚠" word="Stopped short" ;;
  "⬜"*) glyph="⬜" word="Checkpoint" ;;
  "🏁"*) glyph="🏁" word="Done" ;;
  "⛏"*) glyph="⛏" word="Reapable" ;;
  "🛑"*) glyph="🛑" word="Blocked" ;;
  "💡"*) glyph="💡" word="Done with follow-ups" ;;
  "✅"*) glyph="✅" word="Done" ;;
  *) exit 0 ;;
esac
status=${line#"$glyph"}
status=${status#$'\xef\xb8\x8f'} # emoji variation selector on ⚠️ ⛏️
case "$status" in "" | [[:space:]]*) ;; *) exit 0 ;; esac
status=${status#"${status%%[![:space:]]*}"}

cwd=$(printf '%s' "$input" | jq -r '.cwd | strings' 2>/dev/null || true)
[ -n "$cwd" ] || cwd=$PWD

workspace_name() {
  local id cli
  id=${SUPERSET_WORKSPACE_ID:-${PARADEV_WORKSPACE_ID:-}}
  [ -n "$id" ] || return 0
  cli=$(command -v superset) || cli="${SUPERSET_HOME_DIR:-$HOME/.superset}/bin/superset"
  [ -x "$cli" ] || return 0
  # macOS has no timeout(1); perl's alarm survives exec and bounds the CLI.
  perl -e 'alarm shift; exec @ARGV' 5 "$cli" workspaces list --local --json 2>/dev/null |
    jq -r --arg id "$id" 'first(.[] | select(.id == $id) | .name | strings)' 2>/dev/null
}

# The repository's name, not the worktree directory's (usually a branch slug).
repo_name() {
  local common
  # An inherited GIT_DIR would override -C.
  common=$(env -u GIT_DIR -u GIT_COMMON_DIR git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  case "$common" in
    */.git) basename "${common%/.git}" ;;
    *) basename "$cwd" ;;
  esac
}

speak() {
  local label speech payload
  label=$(workspace_name)
  [ -n "$label" ] || label=$(repo_name)
  speech="$label. $word."
  [ -z "$status" ] || speech="$speech $status"
  payload=$(jq -cn --arg text "$speech" '{text: $text}') || return 0

  # One request at a time, so sessions finishing together don't overlap. This is
  # the only path to Voicebox. curl inherits the kernel lock, which is dropped
  # when it exits or is killed, so no stale lock is ever left to reclaim.
  # -q must stay first: a curlrc could add a second URL and leak the status.
  # shellcheck disable=SC2016 # the program is Perl, not shell
  perl -MFcntl=:flock -e '
    $^F = 255; # keep the lock descriptor open across exec
    my ($path, $wait, $flag) = splice @ARGV, 0, 3;
    open my $lock, ">>", $path or exit;
    my $deadline = time + $wait;
    until (flock $lock, LOCK_EX | LOCK_NB) {
      exit if time >= $deadline;
      select undef, undef, undef, 0.2;
    }
    exit unless -f $flag; # voice may be off again after the wait
    exec @ARGV;
  ' "$voice_dir/speak.lock" "${VOICE_LOCK_WAIT_SECONDS:-30}" "$voice_dir/enabled" \
    curl -q -s --max-time 5 --noproxy '*' -X POST \
    -H 'Content-Type: application/json' \
    -H 'X-Voicebox-Client-Id: claude-code' \
    --data-binary "$payload" \
    http://127.0.0.1:17493/speak
}

# Every standard stream is detached, or the harness would wait on the request.
(
  trap '' HUP
  speak
) </dev/null >/dev/null 2>&1 &

exit 0

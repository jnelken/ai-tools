#!/usr/bin/env bash
# Tests for hooks/voice-announce.sh: isolated HOME, stubbed curl and superset.
# No audio and no network.
#
#   bash hooks/tests/voice-announce.test.sh

set -u

HOOK="$(cd "$(dirname "$0")/.." && pwd)/voice-announce.sh"
# An empty ROOT would resolve to the current directory, which the trap deletes.
tmp=$(mktemp -d "${TMPDIR:-/tmp}/voice-announce.XXXXXX") && [ -n "$tmp" ] || exit 1
ROOT=$(cd "$tmp" && pwd -P) && [ -n "$ROOT" ] || exit 1
trap 'rm -rf "$ROOT"' EXIT

# This suite may itself run inside a Superset workspace.
for v in $(env | sed -n -E 's/^((SUPERSET|PARADEV)_[A-Za-z0-9_]*)=.*/\1/p'); do unset "$v"; done

# An inherited GIT_DIR overrides git -C: fixtures would land in the caller's repo.
# shellcheck disable=SC2046 # a list of variable names
unset $(git rev-parse --local-env-vars)

export HOME="$ROOT/home"
export STUB_LOG="$ROOT/curl.log"
export PATH="$ROOT/bin:$PATH"
FLAG="$HOME/.claude/voice/enabled"
LOCK="$HOME/.claude/voice/speak.lock"
mkdir -p "$HOME/.claude/voice" "$ROOT/bin" "$ROOT/plain-dir"

cat >"$ROOT/bin/curl" <<'EOF' || exit 1
#!/usr/bin/env bash
echo start >>"$STUB_LOG.order"
printf '%s\n' "$@" >>"$STUB_LOG"
sleep "${STUB_CURL_SLEEP:-0}"
echo "curl noise"
echo "curl noise" >&2
echo end >>"$STUB_LOG.order"
exit "${STUB_CURL_EXIT:-0}"
EOF
cat >"$ROOT/bin/superset" <<'EOF' || exit 1
#!/usr/bin/env bash
echo called >>"$STUB_LOG.cli"
[ "$*" = "workspaces list --local --json" ] || exit 2
[ -z "${STUB_SUPERSET_FAIL:-}" ] || exit 1
echo '[{"id":"other","name":"wrong one"},{"id":"ws-1","name":"dubsketch"}]'
EOF
chmod +x "$ROOT/bin/curl" "$ROOT/bin/superset" || exit 1
# Falling through to the real programs would speak test lines out loud.
for stub in curl superset; do
  [ "$(command -v "$stub")" = "$ROOT/bin/$stub" ] || {
    echo "stub $stub is not first on PATH" >&2
    exit 1
  }
done

git init -q "$ROOT/myrepo"
git -C "$ROOT/myrepo" -c user.email=t@example.com -c user.name=t commit -q --allow-empty -m init
git -C "$ROOT/myrepo" worktree add -q "$ROOT/branch-slug" -b branch-slug

fails=0
pass() { echo "ok   - $1"; }
fail() {
  echo "FAIL - $1"
  fails=$((fails + 1))
}
check() { # check <name> <expected> <actual>
  if [ "$2" = "$3" ]; then pass "$1"; else
    fail "$1"
    printf '     expected: %s\n     actual:   %s\n' "$2" "$3"
  fi
}

reset() {
  rm -f "$STUB_LOG" "$STUB_LOG.order" "$STUB_LOG.cli" "$LOCK"
  : >"$FLAG"
}

input() { # input <message> [cwd] [stop_hook_active]
  jq -cn --arg m "$1" --arg c "${2:-$ROOT/plain-dir}" --argjson a "${3:-false}" \
    '{last_assistant_message: $m, cwd: $c, stop_hook_active: $a}'
}

# Run the hook and wait for its background work: the detached subshell redirects
# fds 0-2 but inherits fd 9, so the pipe stays open until it exits.
run() { # run <raw stdin>; sets STATUS and OUTPUT
  {
    printf '%s' "$1" | bash "$HOOK" >"$ROOT/out" 2>&1
    echo $? >"$ROOT/status"
  } 9>&1 | cat >/dev/null
  STATUS=$(cat "$ROOT/status")
  OUTPUT=$(cat "$ROOT/out")
}

lock_free() {
  perl -MFcntl=:flock -e 'open my $l, ">>", shift or exit 1; exit !flock($l, LOCK_EX | LOCK_NB)' "$LOCK"
}

hold_lock() { # hold the lock in another process until killed; sets HOLDER
  rm -f "$ROOT/held"
  perl -MFcntl=:flock -e '
    open my $l, ">>", $ARGV[0] or die; flock $l, LOCK_EX or die;
    open my $m, ">", $ARGV[1] or die; close $m; sleep 30' "$LOCK" "$ROOT/held" &
  HOLDER=$!
  for _ in $(seq 50); do
    [ -f "$ROOT/held" ] && return 0
    sleep 0.1
  done
}

drop_lock() {
  kill -9 "$HOLDER"
  wait "$HOLDER" 2>/dev/null
}

spoken() { # the text of the last request, empty if none
  [ -f "$STUB_LOG" ] || return 0
  grep '^{' "$STUB_LOG" | tail -1 | jq -r .text
}

expect_spoken() { # expect_spoken <name> <text> <raw stdin>
  reset
  run "$3"
  check "$1" "0||$2" "$STATUS|$OUTPUT|$(spoken)"
}

expect_silent() { # expect_silent <name> <raw stdin>
  reset
  run "$2"
  local called=no
  [ ! -f "$STUB_LOG" ] || called=yes
  check "$1" "0||no" "$STATUS|$OUTPUT|$called"
}

# --- glyphs -------------------------------------------------------------------
while IFS='|' read -r glyph word; do
  expect_spoken "speaks $glyph as $word" "plain-dir. $word. Needs Vercel token." \
    "$(input "$glyph Needs Vercel token.")"
done <<'EOF'
🙏|Hands-on
🤷|Blocked
⚠️|Stopped short
⚠|Stopped short
⬜|Checkpoint
🏁|Done
⛏️|Reapable
⛏|Reapable
🛑|Blocked
💡|Done with follow-ups
✅|Done
EOF

for glyph in 🟡 🟢 ⏳ 💬 🎉; do
  expect_silent "skips $glyph" "$(input "$glyph watching CI")"
done

expect_spoken "bare glyph speaks label and word" "plain-dir. Done." "$(input "🏁")"
expect_spoken "reads only the last non-blank line" "plain-dir. Done. shipped" \
  "$(input $'🛑 earlier line\nbody\n  🏁 shipped  \r\n\n   \n')"
expect_silent "status line not last" "$(input $'🏁 done\nmore text')"
expect_silent "no status glyph" "$(input "All done.")"
expect_silent "glyph mid-line" "$(input "Status: 🏁 done")"
expect_silent "glyph glued to text" "$(input "✅done")"

nasty='say "hi" \ $(touch '"$ROOT"'/pwned) `id` @/etc/hosts'
expect_spoken "status text survives as JSON data" "plain-dir. Done. $nasty" "$(input "🏁 $nasty")"
check "status text is never executed" "no" "$([ -e "$ROOT/pwned" ] && echo yes || echo no)"

# --- exact request ------------------------------------------------------------
reset
run "$(input "🏁 shipped")"
check "exact curl arguments" \
  "$(printf '%s\n' -q -s --max-time 5 --noproxy '*' -X POST \
    -H 'Content-Type: application/json' -H 'X-Voicebox-Client-Id: claude-code' \
    --data-binary '{"text":"plain-dir. Done. shipped"}' http://127.0.0.1:17493/speak)" \
  "$(cat "$STUB_LOG" 2>/dev/null)"

# --- labels -------------------------------------------------------------------
SUPERSET_WORKSPACE_ID=ws-1 expect_spoken "Superset workspace name" "dubsketch. Done. ok" \
  "$(input "🏁 ok" "$ROOT/branch-slug")"
PARADEV_WORKSPACE_ID=ws-1 expect_spoken "Paradev workspace id" "dubsketch. Done. ok" \
  "$(input "🏁 ok")"
expect_spoken "repo name from a worktree" "myrepo. Done. ok" "$(input "🏁 ok" "$ROOT/branch-slug")"
expect_spoken "repo name from the main checkout" "myrepo. Done. ok" "$(input "🏁 ok" "$ROOT/myrepo")"
git init -q "$ROOT/elsewhere"
GIT_DIR="$ROOT/elsewhere/.git" expect_spoken "inherited GIT_DIR does not rename the repo" \
  "myrepo. Done. ok" "$(input "🏁 ok" "$ROOT/myrepo")"
STUB_SUPERSET_FAIL=1 SUPERSET_WORKSPACE_ID=ws-1 expect_spoken "CLI failure falls back to repo" \
  "myrepo. Done. ok" "$(input "🏁 ok" "$ROOT/branch-slug")"
SUPERSET_WORKSPACE_ID=gone expect_spoken "unknown workspace falls back to repo" \
  "myrepo. Done. ok" "$(input "🏁 ok" "$ROOT/branch-slug")"

# --- fail open ----------------------------------------------------------------
expect_silent "stop_hook_active" "$(input "🏁 ok" "$ROOT/plain-dir" true)"
expect_silent "malformed JSON" 'not json {'
expect_silent "truncated JSON" '{"last_assistant_message":"🏁 ok"'
expect_silent "non-object JSON" '["🏁 ok"]'
expect_silent "empty input" ''
expect_silent "two concatenated events" "$(input "🏁 one")$(input "🏁 two")"
expect_silent "missing message" '{"cwd":"/tmp"}'
expect_silent "non-string message" '{"last_assistant_message":42}'
expect_silent "empty message" "$(input "")"

# A raw NUL can't travel in an argument, so pipe it straight into the hook.
reset
printf '{"last_assistant_message":"\xf0\x9f\x8f\x81 o\0k"}' | bash "$HOOK" 9>&1 >/dev/null 2>&1 | cat >/dev/null
check "raw NUL byte is malformed" "no" "$([ -f "$STUB_LOG" ] && echo yes || echo no)"

reset
rm "$FLAG"
SUPERSET_WORKSPACE_ID=ws-1 run "$(input "🏁 ok")"
check "disabled flag does no lookup and no request" "0||no|no" \
  "$STATUS|$OUTPUT|$([ -f "$STUB_LOG.cli" ] && echo yes || echo no)|$([ -f "$STUB_LOG" ] && echo yes || echo no)"

reset
STUB_CURL_EXIT=7 run "$(input "🏁 ok")"
check "request reaches an unreachable Voicebox" "plain-dir. Done. ok" "$(spoken)"
check "Voicebox unreachable is silent" "0|" "$STATUS|$OUTPUT"

# --- never blocks the turn ----------------------------------------------------
reset
export STUB_CURL_SLEEP=3
start=$SECONDS
# Command substitution blocks while anything holds the hook's stdout or stderr.
out=$(input "🏁 ok" | bash "$HOOK" 2>&1)
elapsed=$((SECONDS - start))
ended=$(grep -c end "$STUB_LOG.order" 2>/dev/null)
check "returns before the request finishes" "yes|0|" \
  "$([ "$elapsed" -lt 2 ] && echo yes || echo "no (${elapsed}s)")|${ended:-0}|$out"
unset STUB_CURL_SLEEP
# It must still happen: the detached request is sent and finishes afterwards.
for _ in $(seq 100); do
  grep -q end "$STUB_LOG.order" 2>/dev/null && lock_free && break
  sleep 0.1
done
check "the detached request is still sent" "plain-dir. Done. ok|start end" \
  "$(spoken)|$(tr '\n' ' ' <"$STUB_LOG.order" 2>/dev/null | sed 's/ $//')"

# --- serialization ------------------------------------------------------------
reset
export STUB_CURL_SLEEP=1
run "$(input "🏁 one")" &
run "$(input "🏁 two")" &
wait
unset STUB_CURL_SLEEP
check "concurrent requests run one at a time" "start end start end" \
  "$(tr '\n' ' ' <"$STUB_LOG.order" | sed 's/ $//')"

reset
hold_lock
VOICE_LOCK_WAIT_SECONDS=1 run "$(input "🏁 ok")"
check "gives up on a held lock" "no" "$([ -f "$STUB_LOG" ] && echo yes || echo no)"
check "leaves another holder's lock" "no" "$(lock_free && echo yes || echo no)"
drop_lock

VOICE_LOCK_WAIT_SECONDS=1 run "$(input "🏁 ok")"
check "a killed holder leaves no stale lock" "plain-dir. Done. ok" "$(spoken)"

reset
hold_lock
run "$(input "🏁 ok")" &
sleep 1
waiting=$([ -f "$STUB_LOG" ] && echo sent || echo waiting)
drop_lock
wait
check "waits for the holder, then speaks" "waiting|plain-dir. Done. ok" "$waiting|$(spoken)"

reset
hold_lock
run "$(input "🏁 ok")" &
sleep 1
rm "$FLAG"
drop_lock
wait
check "opting out while queued cancels the request" "no" "$([ -f "$STUB_LOG" ] && echo yes || echo no)"

echo
if [ "$fails" -eq 0 ]; then echo "all passed"; else
  echo "$fails failed"
  exit 1
fi

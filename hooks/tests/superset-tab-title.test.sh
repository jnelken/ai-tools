#!/usr/bin/env bash
# Behaviour matrix for superset-tab-title.py. Run: bash tests/superset-tab-title.test.sh
# Everything runs in dry-run mode (no host service): the hook prints the title
# it would set, or nothing when it would leave the tab alone.
HOOK="${1:-$(cd "$(dirname "$0")/.." && pwd -P)/superset-tab-title.py}"
pass=0; fail=0
TMP=$(mktemp -d "${TMPDIR:-/tmp}/superset-tab-title-test-$$-XXXXXX")
trap 'rm -rf "$TMP"' EXIT

export SUPERSET_TAB_TITLE_DRY_RUN=1
export SUPERSET_TAB_TITLE_STATE_DIR="$TMP/state"
export SUPERSET_TERMINAL_ID="term-1"
export SUPERSET_WORKSPACE_ID="ws-1"

run() { # run <event> <harness> <existing-title> <json>  -> stdout (title or empty), status in $?
  SUPERSET_TAB_TITLE_EXISTING="$3" python3 "$HOOK" --event "$1" --harness "$2" <<<"$4"
}
expect() { # expect <want> <label> <got>
  if [[ "$3" == "$1" ]]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $2 — want [$1], got [$3]"; fi
}
reset() { rm -rf "$SUPERSET_TAB_TITLE_STATE_DIR"; }
FE0F=$'\xef\xb8\x8f'

# ── slug from the first prompt; a prompt always clears the glyph ──
reset
expect "see-if-hook-renaming-working" "first prompt slug" \
  "$(run prompt claude "" '{"session_id":"s1","prompt":"let'"'"'s see if my hook renaming is working. what'"'"'s the name of this current tab?"}')"
expect "see-if-hook-renaming-working" "second prompt keeps slug, clears glyph" \
  "$(run prompt claude "🏁 see-if-hook-renaming-working" '{"session_id":"s1","prompt":"now do something else entirely"}')"
expect "" "same title → no write" \
  "$(run prompt claude "see-if-hook-renaming-working" '{"session_id":"s1","prompt":"again"}')"
expect "something-else-entirely" "new session in same terminal re-slugs" \
  "$(run prompt claude "🏁 see-if-hook-renaming-working" '{"session_id":"s2","prompt":"now do something else entirely"}')"
expect "something-else-entirely" "prompt strips a legacy working mark" \
  "$(run prompt claude "◐ something-else-entirely" '{"session_id":"s2","prompt":"again"}')"

# ── manual names are kept, only the glyph moves ──
reset
expect "#1234 CON-9 my-feature" "manual name kept on prompt" \
  "$(run prompt claude "🤷 #1234 CON-9 my-feature" '{"session_id":"s1","prompt":"fix the thing"}')"
expect "🏁 #1234 CON-9 my-feature" "manual name kept on stop" \
  "$(run stop claude "#1234 CON-9 my-feature" '{"session_id":"s1","last_assistant_message":"done\n\n🏁 shipped"}')"

# ── stop glyphs ──
reset
run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}' >/dev/null
stop() { run stop claude "ship-widget" "{\"last_assistant_message\":\"$1\"}"; }
expect "🙏 ship-widget" "stop: hands-on"        "$(stop 'Need a login.\n\n🙏 run gcloud auth login')"
expect "🤷 ship-widget" "stop: blocked"         "$(stop 'Pick one.\n🤷 pick A or B')"
expect "🟡 ship-widget" "stop: running, question pending" "$(stop '🟡 CI running; decide E later')"
expect "🟢 ship-widget" "stop: running"         "$(stop '🟢 watching CI on #1629, ~8m')"
expect "⬜ ship-widget" "stop: checkpoint"      "$(stop 'Phase 1 done.\n\n⬜ phase 2 on go')"
expect "🏁 ship-widget" "stop: done"            "$(stop 'Did it.\n\n🏁 shipped')"
expect "⚠${FE0F} ship-widget" "stop: caution emoji form" "$(stop "body\\n⚠${FE0F} tests red")"
expect "⛏${FE0F} ship-widget" "stop: pickaxe emoji form" "$(stop "body\\n⛏${FE0F} reapable")"
expect "⚠${FE0F} ship-widget" "stop: caution text form gains FE0F" "$(stop 'body\n⚠ tests red')"
expect "🏁 ship-widget" "stop: leading dash"    "$(stop 'body\n— 🏁 done')"
expect "" "stop: no glyph on a bare title → no write" "$(stop 'All done, nothing else.')"
expect "ship-widget" "stop: claude, no glyph clears a stale one" "$(run stop claude "🟢 ship-widget" '{"last_assistant_message":"All done, nothing else."}')"
expect "ship-widget" "stop: codex, no glyph clears a stale one" "$(run stop codex "🟢 ship-widget" '{"last_assistant_message":"All done, nothing else."}')"
expect "" "stop: nothing named yet → no-op" "$(run stop claude "" '{"last_assistant_message":"🏁 done"}')"

# ── retired sign-offs from sessions started before the change ──
expect "🤷 ship-widget" "legacy 🛑 → 🤷"   "$(stop 'Need a call.\n🛑 pick A or B')"
expect "🟢 ship-widget" "legacy ⏳ → 🟢"   "$(stop '⏳ watching CI')"
expect "🟢 ship-widget" "legacy combo keeps its primary" "$(stop '⏳💡 CI running; follow-ups noted')"
expect "🏁 ship-widget" "legacy 💡 → 🏁"   "$(stop '💡 two follow-ups below')"
expect "🏁 ship-widget" "legacy ✅ → 🏁"   "$(stop 'Did it.\n\n✅ shipped')"
expect "🏁 ship-widget" "legacy 💬 → 🏁"   "$(stop 'It is 42.\n\n💬 answered')"

# ── transcript fallback ──
tx() { printf '%s\n' "$1" > "$TMP/t.jsonl"; run stop claude "🟢 ship-widget" "{\"transcript_path\":\"$TMP/t.jsonl\"}"; }
A_OK='{"type":"assistant","message":{"content":[{"type":"text","text":"done\n🏁 ok"}]}}'
A_BAD='{"type":"assistant","message":{"content":[{"type":"text","text":"done, no glyph"}]}}'
A_ASK='{"type":"assistant","message":{"content":[{"type":"tool_use","name":"AskUserQuestion","input":{}}]}}'
A_TOOL='{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{}}]}}'
SIDE='{"type":"assistant","isSidechain":true,"message":{"content":[{"type":"text","text":"🤷 subagent"}]}}'
expect "🏁 ship-widget" "transcript: glyph"              "$(tx "$A_OK")"
expect "ship-widget" "transcript: no glyph → bare name"      "$(tx "$A_BAD")"
expect "🤷 ship-widget" "transcript: AskUserQuestion → blocked" "$(tx "$A_BAD"$'\n'"$A_ASK")"
expect "ship-widget" "transcript: ends on plain tool_use → bare name" "$(tx "$A_BAD"$'\n'"$A_TOOL")"
expect "🏁 ship-widget" "transcript: sidechain ignored"  "$(tx "$A_OK"$'\n'"$SIDE")"
expect "" "transcript: missing file (claude waits)" "$(run stop claude "🟢 ship-widget" '{"transcript_path":"/nonexistent/x.jsonl"}')"
expect "ship-widget" "stop: codex with no text at all → bare name" "$(run stop codex "🟢 ship-widget" '{"hook_event_name":"Stop"}')"

# ── no session key (Codex shape unverified): one terminal is one session ──
reset
expect "first-prompt-wins" "no session id: first prompt" "$(run prompt codex "" '{"prompt":"the first prompt wins"}')"
expect "first-prompt-wins" "no session id: second prompt keeps slug" "$(run prompt codex "🏁 first-prompt-wins" '{"prompt":"a completely different second prompt"}')"

# ── tolerant prompt parsing (Codex shapes) ──
reset
expect "widget-codex-items" "codex items[].text" "$(run prompt codex "" '{"session_id":"c1","items":[{"type":"text","text":"the widget for codex items"}]}')"
reset
expect "widget-userturn" "codex payload.UserTurn" "$(run prompt codex "" '{"session_id":"c1","payload":{"UserTurn":{"items":[{"text":"a widget userturn"}]}}}')"

# ── Codex sub-agents share the terminal: a foreign session must not rename or finish the tab ──
reset
run prompt codex "" '{"session_id":"main","transcript_path":"/x/main.jsonl","prompt":"review the branch changes"}' >/dev/null
expect "" "codex: sub-agent prompt ignored" \
  "$(run prompt codex "🏁 review-branch-changes" '{"session_id":"sub","transcript_path":null,"cwd":"/Users/x/.codex/memories","prompt":"## Memory Writing Agent: Phase 2"}')"
expect "" "codex: sub-agent stop ignored" \
  "$(run stop codex "review-branch-changes" '{"session_id":"sub","last_assistant_message":"consolidated\n🏁 done"}')"
expect "review-branch-changes" "codex: main session's next prompt keeps slug" \
  "$(run prompt codex "🏁 review-branch-changes" '{"session_id":"main","prompt":"whats the session id"}')"
expect "🏁 review-branch-changes" "codex: main session stop lands" \
  "$(run stop codex "review-branch-changes" '{"session_id":"main","last_assistant_message":"it is main\n\n🏁 answered"}')"
# Claude has no sub-agent UserPromptSubmit: a new id is a new session and re-slugs.
reset
run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}' >/dev/null
expect "" "claude: stop from an unknown session ignored" \
  "$(run stop claude "ship-widget" '{"session_id":"s9","last_assistant_message":"🏁 done"}')"
expect "resume-other-thing" "claude: new session re-slugs" \
  "$(run prompt claude "ship-widget" '{"session_id":"s2","prompt":"resume the other thing"}')"

# ── Claude's own session name is mirrored (user > auto > our slug; auto never beats a manual name) ──
export SUPERSET_TAB_TITLE_SESSIONS_DIR="$TMP/sessions"; mkdir -p "$SUPERSET_TAB_TITLE_SESSIONS_DIR"
sess() { printf '{"pid":%s,"sessionId":"%s","name":"%s","nameSource":"%s"}\n' "$1" "$2" "$3" "$4" > "$SUPERSET_TAB_TITLE_SESSIONS_DIR/$1.json"; }
reset; rm -f "${SUPERSET_TAB_TITLE_SESSIONS_DIR:?}"/*.json
expect "ship-widget" "no sessions file yet → slug" "$(run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}')"
sess 100 s1 "widget-shipping-plan" auto
expect "🏁 widget-shipping-plan" "auto name lands at stop" "$(run stop claude "ship-widget" '{"session_id":"s1","last_assistant_message":"🏁 done"}')"
expect "widget-shipping-plan" "auto name kept on next prompt" "$(run prompt claude "🏁 widget-shipping-plan" '{"session_id":"s1","prompt":"and now the tests"}')"
sess 100 s1 "my-chosen-name" user
expect "my-chosen-name" "/rename via sessions file" "$(run prompt claude "widget-shipping-plan" '{"session_id":"s1","prompt":"keep going"}')"
expect "typed-now" "/rename prompt honoured immediately" "$(run prompt claude "my-chosen-name" '{"session_id":"s1","prompt":"/rename typed-now"}')"
sess 100 s1 "typed-now" user
expect "typed-now" "user name beats a Superset-dialog name" "$(run prompt claude "○ #1234 from-dialog" '{"session_id":"s1","prompt":"next"}')"
sess 100 s1 "auto-again" auto
reset
expect "#1234 from-dialog" "auto name does not beat a Superset-dialog name (legacy ○ stripped)" "$(run prompt claude "○ #1234 from-dialog" '{"session_id":"s1","prompt":"next"}')"
sess 100 s1 "woodrow-03" derived
reset
expect "ship-widget" "derived name ignored" "$(run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}')"
expect "ship-widget" "codex never mirrors" "$(reset; run prompt codex "" '{"session_id":"s1","prompt":"ship the widget"}')"
rm -f "${SUPERSET_TAB_TITLE_SESSIONS_DIR:?}"/*.json

# ── Hook PR names are visible to remote board snapshots ──
sess 100 s1 "folio-platform#95" hook
reset
expect "folio-platform#95" "hook PR name on prompt" "$(run prompt claude "" '{"session_id":"s1","prompt":"keep going"}')"
expect "🏁 folio-platform#95" "hook PR name on stop keeps glyph" "$(run stop claude "folio-platform#95" '{"session_id":"s1","last_assistant_message":"🏁 done"}')"
reset
expect "folio-platform#95 review queue" "hook tag preserves a manual tab name" "$(run prompt claude "🏁 review queue" '{"session_id":"s1","prompt":"next"}')"
expect "🏁 folio-platform#95 review queue" "hook tag keeps manual suffix on later turns" "$(run stop claude "folio-platform#95 review queue" '{"session_id":"s1","last_assistant_message":"🏁 done"}')"
sess 100 s1 "not-a-pr-tag" hook
reset
expect "ship-widget" "non-PR hook name ignored" "$(run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}')"
rm -f "${SUPERSET_TAB_TITLE_SESSIONS_DIR:?}"/*.json

# A PR hook often lands during a turn, so Stop must mirror it too.
sess 100 s1 "temporary-name" auto
reset
run prompt claude "" '{"session_id":"s1","prompt":"ship the widget"}' >/dev/null
sess 100 s1 "api#96" hook
expect "🏁 api#96" "hook name arriving mid-turn is mirrored at Stop" "$(run stop claude "temporary-name" '{"session_id":"s1","last_assistant_message":"🏁 done"}')"
rm -f "${SUPERSET_TAB_TITLE_SESSIONS_DIR:?}"/*.json

# ── --set: direct rename keeps the glyph ──
reset
expect "🟢 from-a-skill" "--set keeps glyph" "$(SUPERSET_TAB_TITLE_EXISTING="🟢 old-name" python3 "$HOOK" --set "from-a-skill")"
expect "from-a-skill" "--set with no glyph" "$(SUPERSET_TAB_TITLE_EXISTING="" python3 "$HOOK" --set "from-a-skill")"
expect "from-a-skill" "--set name survives the next prompt" "$(run prompt claude "🟢 from-a-skill" '{"session_id":"s1","prompt":"unrelated prompt"}')"

# ── never breaks a prompt ──
reset
out=$(printf 'not json' | SUPERSET_TAB_TITLE_EXISTING="" python3 "$HOOK" --event prompt); st=$?
expect "0" "malformed input exits 0" "$st"
expect "" "malformed input is silent" "$out"
out=$(SUPERSET_TERMINAL_ID="" run prompt claude "" '{"prompt":"x"}'); expect "" "outside superset → no-op" "$out"

echo "superset-tab-title: $pass passed, $fail failed"
(( fail == 0 ))

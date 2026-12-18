#!/usr/bin/env bash
# census-stories: run style-census on Storybook stories of the repo in the
# current directory. Starts Storybook on a private port through
# storybook-server.sh if this worktree's Storybook is not already there,
# measures each story, then stops the Storybook it started.
#
#   census-stories.sh [--port 6111] [--out DIR] [--viewport WxH] <story-id>[=<scope css>] ...
#
# A story with no scope is measured inside #storybook-root. For a story that
# opens a popover or menu, pass the popover as the scope, e.g.
#   'plugins-foo-menu--open=[data-radix-popper-content-wrapper]'
# A port already used by another worktree's Storybook is refused (exit 3):
# pick another --port. Every story id is checked against this Storybook's
# index before anything is measured.
# Exit code: 0 every story measured, 2 any story could not be measured,
# 3 the port belongs to a Storybook this run does not own.

set -u
PORT=6111
OUT="${TMPDIR:-/tmp}/ui-hygiene-$$"
VIEWPORT=()
STORIES=()
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --viewport) VIEWPORT=(--viewport "$2"); shift 2 ;;
    *) STORIES+=("$1"); shift ;;
  esac
done
[ ${#STORIES[@]} -gt 0 ] || { echo "census-stories: no story ids given" >&2; exit 2; }

HERE="$(cd "$(dirname "$0")" && pwd)"
SB="$HERE/storybook-server.sh"
LOCK="${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/playwright-lock"
BASE="http://localhost:$PORT"
mkdir -p "$OUT"
STARTED=""

stop_storybook() {
  [ -n "$STARTED" ] && "$SB" stop --port "$PORT" >&2
  return 0
}
trap stop_storybook EXIT

started="$("$SB" start --port "$PORT")" || exit $?
echo "$started" >&2
case "$started" in "storybook-server: started"*) STARTED=1 ;; esac

IDS=()
for entry in "${STORIES[@]}"; do IDS+=("${entry%%=*}"); done
"$SB" stories --port "$PORT" "${IDS[@]}" >&2
STATUS=$?
[ $STATUS -eq 4 ] && STATUS=2

for entry in "${STORIES[@]}"; do
  id="${entry%%=*}"
  scope="#storybook-root"
  [ "$entry" != "$id" ] && scope="${entry#*=}"
  if ! "$SB" stories --port "$PORT" "$id" >/dev/null 2>&1; then
    echo "census-stories: NOT MEASURED $id — no such story id in this Storybook" >&2
    continue
  fi
  printf '[{"wait": %s}, {"wait": 1200}]\n' "$(printf '%s' "$scope" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" >"$OUT/$id.steps.json"
  if ! "$LOCK" run --label ui-hygiene --timeout 600 -- node "$HERE/style-census.mjs" \
      --url "$BASE/iframe.html?id=$id&viewMode=story" --steps "$OUT/$id.steps.json" \
      --scope "$scope" --out "$OUT" --label "$id" ${VIEWPORT[@]+"${VIEWPORT[@]}"}; then
    echo "census-stories: NOT MEASURED $id" >&2
    STATUS=2
  fi
done
echo "census-stories: output in $OUT" >&2
exit $STATUS

#!/usr/bin/env bash
# census-stories: run style-census on Storybook stories of the repo in the
# current directory. Starts Storybook on a private port if nothing answers
# there, measures each story, then stops the Storybook it started.
#
#   census-stories.sh [--port 6111] [--out DIR] <story-id>[=<scope css>] ...
#
# A story with no scope is measured inside #storybook-root. For a story that
# opens a popover or menu, pass the popover as the scope, e.g.
#   'plugins-foo-menu--open=[data-radix-popper-content-wrapper]'
# Exit code: 0 every story measured, 2 any story could not be measured.

set -u
PORT=6111
OUT="${TMPDIR:-/tmp}/ui-hygiene-$$"
STORIES=()
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    *) STORIES+=("$1"); shift ;;
  esac
done
[ ${#STORIES[@]} -gt 0 ] || { echo "census-stories: no story ids given" >&2; exit 2; }

HERE="$(cd "$(dirname "$0")" && pwd)"
LOCK="${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/playwright-lock"
BASE="http://localhost:$PORT"
mkdir -p "$OUT"
STARTED=""

stop_storybook() {
  [ -n "$STARTED" ] && kill "$STARTED" 2>/dev/null
  return 0
}
trap stop_storybook EXIT

if ! curl -sf "$BASE/index.json" >/dev/null 2>&1; then
  echo "census-stories: starting Storybook on port $PORT (log: $OUT/storybook.log)" >&2
  pnpm exec storybook dev -p "$PORT" --ci --no-open >"$OUT/storybook.log" 2>&1 &
  STARTED=$!
  for _ in $(seq 1 120); do
    curl -sf "$BASE/index.json" >/dev/null 2>&1 && break
    kill -0 "$STARTED" 2>/dev/null || { echo "census-stories: Storybook exited; see $OUT/storybook.log" >&2; exit 2; }
    sleep 3
  done
  curl -sf "$BASE/index.json" >/dev/null 2>&1 || { echo "census-stories: Storybook did not start in 6 minutes" >&2; exit 2; }
fi

STATUS=0
for entry in "${STORIES[@]}"; do
  id="${entry%%=*}"
  scope="#storybook-root"
  [ "$entry" != "$id" ] && scope="${entry#*=}"
  if ! curl -sf "$BASE/index.json" | grep -q "\"$id\""; then
    echo "census-stories: NOT MEASURED $id — no such story id in this Storybook" >&2
    STATUS=2
    continue
  fi
  printf '[{"wait": %s}, {"wait": 1200}]\n' "$(printf '%s' "$scope" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" >"$OUT/$id.steps.json"
  if ! "$LOCK" run --label ui-hygiene --timeout 600 -- node "$HERE/style-census.mjs" \
      --url "$BASE/iframe.html?id=$id&viewMode=story" --steps "$OUT/$id.steps.json" \
      --scope "$scope" --out "$OUT" --label "$id"; then
    echo "census-stories: NOT MEASURED $id" >&2
    STATUS=2
  fi
done
echo "census-stories: output in $OUT" >&2
exit $STATUS

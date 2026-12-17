#!/usr/bin/env bash
# check-viewport: prove the UI evidence viewport resolves from the target repo's
# own instructions (AGENTS.md, a symlinked CLAUDE.md, nested files), not from
# where the skill is installed, and that undeclared repos keep the old default.
# Needs only node and git (no Playwright):
#   ~/.ai-tools/skills/ui-hygiene/scripts/check-viewport.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
RESOLVE="$HERE/ui-evidence-viewport.mjs"
TMP="$(mktemp -d)"
fail=0
check() { # description, expected JSON fragment, dir
  local got; got="$(cd "$3" && node "$RESOLVE" 2>/dev/null)"
  if printf '%s' "$got" | grep -qF -- "$2"; then echo "ok   $1"; else echo "FAIL $1: $got"; fail=1; fi
}

mkdir -p "$TMP/declared/app/nested" "$TMP/plain" "$TMP/odd" "$TMP/mixed"
for d in declared plain odd mixed; do git -C "$TMP/$d" init -q; done

printf '# Repo\n\n- UI evidence viewport: 1270×630 at scale 1.5\n' >"$TMP/declared/AGENTS.md"
ln -s AGENTS.md "$TMP/declared/CLAUDE.md"
check 'declared size and scale (symlinked CLAUDE.md counts once)' '"width":1270,"height":630,"scale":1.5' "$TMP/declared"
check 'found from a subdirectory of the repo' '"declared":true,"width":1270' "$TMP/declared/app/nested"
check 'source names the file and line' 'AGENTS.md:3"' "$TMP/declared"

printf 'UI evidence viewport: 1440x900\n' >"$TMP/declared/app/AGENTS.md"
check 'nearest nested declaration wins; scale defaults to 1' '"width":1440,"height":900,"scale":1' "$TMP/declared/app/nested"

printf '# Repo\nNothing about screenshots.\n' >"$TMP/plain/AGENTS.md"
check 'repo without a declaration is undeclared' '{"declared":false}' "$TMP/plain"
check 'repo with no instruction files is undeclared' '{"declared":false}' "$TMP/mixed"

printf '**UI evidence viewport:** `1920x1080` @ 2x\n' >"$TMP/mixed/CLAUDE.md"
check 'CLAUDE.md alone, markdown decoration and @2x' '"width":1920,"height":1080,"scale":2' "$TMP/mixed"

printf 'UI evidence viewport: 0×630 at scale 9\n' >"$TMP/odd/AGENTS.md"
check 'unusable declaration is ignored' '{"declared":false}' "$TMP/odd"

# Independent of where the skill lives: --repo reads the target, not the cwd.
got="$(cd "$TMP/plain" && node "$RESOLVE" --repo "$TMP/declared" 2>/dev/null)"
if printf '%s' "$got" | grep -qF '"width":1270'; then echo "ok   --repo reads the named repository, not the cwd"; else echo "FAIL --repo: $got"; fail=1; fi

rm -rf "$TMP"
exit $fail

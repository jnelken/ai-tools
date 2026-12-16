#!/usr/bin/env bash
# check-fixtures: prove style-census still catches the known cases. Run from a
# repo that has Playwright installed:
#   ~/.ai-tools/skills/ui-hygiene/scripts/check-fixtures.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$(mktemp -d)"
LOCK="${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/playwright-lock"
run() { "$LOCK" run --label ui-hygiene-check -- node "$HERE/style-census.mjs" "$@" >/dev/null 2>"$OUT/err" || { echo "FAIL: census could not run: $(cat "$OUT/err")"; exit 2; }; }
fail=0
expect() { # file, pattern, description
  if grep -qE "$2" "$OUT/$1.md"; then echo "ok   $3"; else echo "FAIL $3"; fail=1; fi
}
reject() {
  if grep -qE "$2" "$OUT/$1.md"; then echo "FAIL $3"; fail=1; else echo "ok   $3"; fi
}
run --url "file://$HERE/fixtures/menu-outlier.html" --scope "#menu" --out "$OUT" --label menu
expect menu '\| Owner \|' 'sibling outlier: Owner row'
run --url "file://$HERE/fixtures/lenses.html" --scope "#surface" --steps "$HERE/fixtures/lenses.steps.json" --out "$OUT" --label lenses
expect lenses '\| Read-only value \| 2\.[0-9]+:1' 'contrast: Read-only value flagged'
reject lenses '\| Plain value \|' 'contrast: Plain value not flagged'
expect lenses 'Restricted' 'hover-only: span with title flagged'
reject lenses '\| button' 'hover-only: button with title not flagged'
expect lenses 'before → after: scope height \+[0-9]+px' 'layout shift: scope grew between snapshots'
expect lenses '\| Row one \| .*\| \+22px' 'layout shift: row grew 22px'
run --url "file://$HERE/fixtures/date-columns.html" --scope "#drift" --out "$OUT" --label dates
expect dates 'Rows measured: 3' 'alignment: includes rows in both sections'
expect dates 'Pinned drift.*right inset 50px, expected 8px' 'alignment: pinned date drift detected'
run --url "file://$HERE/fixtures/date-columns.html" --scope "#aligned" --out "$OUT" --label aligned
expect aligned 'Rows measured: 2' 'alignment: includes differently sized labels'
reject aligned 'expected [0-9]+px' 'alignment: different label widths share a right edge'
exit $fail

#!/usr/bin/env bash
# check-fixtures: prove style-census still catches the known cases. Run from a
# repo that has Playwright installed:
#   ~/.ai-tools/skills/ui-hygiene/scripts/check-fixtures.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$(mktemp -d)"
LOCK="${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/playwright-lock"
run() { "$LOCK" run --label ui-hygiene-check -- node "$HERE/style-census.mjs" --viewport 1440x900 "$@" >/dev/null 2>"$OUT/err" || { echo "FAIL: census could not run: $(cat "$OUT/err")"; exit 2; }; }
fail=0
expect() { # file, pattern, description
  if grep -qE "$2" "$OUT/$1.md"; then echo "ok   $3"; else echo "FAIL $3"; fail=1; fi
}
reject() {
  if grep -qE "$2" "$OUT/$1.md"; then echo "FAIL $3"; fail=1; else echo "ok   $3"; fi
}
# expect_exit2 <label> <stderr pattern> <description> -- <census args>: the census must refuse.
expect_exit2() {
  label="$1" pattern="$2" what="$3"; shift 4
  "$LOCK" run --label ui-hygiene-check -- node "$HERE/style-census.mjs" --viewport 1440x900 --out "$OUT" --label "$label" "$@" >/dev/null 2>"$OUT/$label.err"
  rc=$?
  if [ $rc -eq 2 ] && grep -qE "$pattern" "$OUT/$label.err" && [ ! -f "$OUT/$label.md" ]; then echo "ok   $what"; else echo "FAIL $what (exit $rc: $(tail -1 "$OUT/$label.err"))"; fail=1; fi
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
run --url "file://$HERE/fixtures/storybook.html?main" --scope "#storybook-root" --out "$OUT" --label sb-main
expect sb-main 'Sibling groups measured: [1-9]' 'storybook: rendered story measured despite hidden No Preview template'
expect_exit2 sb-nopreview 'No Preview page' 'storybook: No Preview page fails loudly' -- --url "file://$HERE/fixtures/storybook.html?nopreview" --scope "#storybook-root"
expect_exit2 sb-error "error page\): Couldn't find story" 'storybook: error page fails with its message' -- --url "file://$HERE/fixtures/storybook.html?errordisplay" --scope "#storybook-root"
expect_exit2 sb-stuck 'gave up after 3s' 'census stops at --max-seconds' -- --url "file://$HERE/fixtures/storybook.html?main" --steps "$HERE/fixtures/stuck.steps.json" --max-seconds 3
for variant in regular stack tight delay; do
  run --url "file://$HERE/fixtures/workspace.html?$variant" --viewport 1016x505 --scope main --content ol --rows li --steps "$HERE/fixtures/workspace.steps.json" --out "$OUT" --label "$variant"
done
expect regular '385px .*76%' 'working area below header'
expect regular '9 complete, 1 partial' 'clipped row counted separately'
expect stack '856px within 1016px' 'nested content loses horizontal room'
expect stack 'Page region main keeps 505px' 'outer panel measured independently'
expect stack '205px .*41%' 'stacked headers reduce usable height'
expect stack '5 complete, 1 partial' 'stacked headers reduce visible records'
reject regular 'Overlap ' 'immediate visibility swap is clean'
node - "$OUT" <<'NODE' || fail=1
const assert = require("node:assert/strict");
const read = name => require(process.argv[2] + "/" + name + ".json");
assert.ok(read("tight").space.occupiedPercent > read("regular").space.occupiedPercent);
console.log("ok   tighter rows increase content coverage");
const observations = read("delay").transitions;
assert.equal(observations.length, 2);
for (const observation of observations) {
  assert.ok(observation.signals.some(signal => signal.label.startsWith("Overlap ")));
  assert.equal(observation.frames.at(-1).boxes[1].visible, false);
  console.log("ok   collision before settling: " + observation.name);
}
NODE
"$LOCK" run --label ui-hygiene-check -- node "$HERE/check-working-space.mjs" || fail=1
exit $fail

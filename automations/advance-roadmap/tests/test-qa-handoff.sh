#!/usr/bin/env bash
# Stub test for qa-handoff.sh, the wiring run.sh calls after every worker pass (both the direct
# path and the Superset launcher). worker.sh and lib/qa_gate.py are replaced with fakes that
# record what they were given and replay canned results. run.sh itself is not driven here: it
# needs a planner, Linear and Superset. Its two call sites are checked by grep at the end.
set -eu

TEST_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/advance-roadmap-qa-handoff-test.XXXXXX")"
trap 'rm -rf "$TMP_ROOT"' EXIT INT TERM

ROOT_DIR="$TMP_ROOT/root"
mkdir -p "$ROOT_DIR/lib"
cp "$TEST_DIR/qa-handoff.sh" "$ROOT_DIR/qa-handoff.sh"
chmod +x "$ROOT_DIR/qa-handoff.sh"

# Fake worker.sh: records the request it got, and writes FAKE_FIN_RESULT (if set) as the result.
cat > "$ROOT_DIR/worker.sh" <<'SH'
#!/usr/bin/env bash
req=""; res=""
while [ $# -gt 0 ]; do
  case "$1" in
    --request-file) req="$2"; shift 2 ;;
    --result-file) res="$2"; shift 2 ;;
    *) shift ;;
  esac
done
cp "$req" "$CAPTURE_DIR/finalize-request.json"
if [ -n "${FAKE_FIN_RESULT:-}" ]; then printf '%s\n' "$FAKE_FIN_RESULT" > "$res"; fi
echo "fake worker finalize ran"
exit 0
SH
chmod +x "$ROOT_DIR/worker.sh"

# Fake gate: prints FAKE_GATE_OUT and exits FAKE_GATE_RC.
cat > "$ROOT_DIR/lib/qa_gate.py" <<'PY'
import os, sys
print(os.environ.get("FAKE_GATE_OUT", ""))
sys.exit(int(os.environ.get("FAKE_GATE_RC", "0")))
PY

PASS_VERDICT='{"verdict":"pass","source":"code_review","findings":[],"reason":"clean"}'
FAIL_VERDICT='{"verdict":"fail","source":"code_review","findings":[{"file":"calc.py","line":3,"summary":"off by one"}],"reason":"1 finding"}'
READY='{"outcome":"ready-for-qa","provider":"codex","repo":"demo","branch":"roadmap/demo","head_sha":"abc1234","linear_id":"DEV-1","summary":"built"}'
SHIPPED_FIN='{"outcome":"shipped","provider":"codex","repo":"demo","branch":"roadmap/demo","merge_commit":"def5678","summary":"merged"}'

failures=0
check() { # check NAME, expected, actual
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$2', got '$3'"; failures=$((failures + 1)); fi
}

# run_case NAME REQUEST_JSON RESULT_JSON MODE FAKE_GATE_OUT FAKE_GATE_RC FAKE_FIN_RESULT
# Sets: RUN (run dir), RES (result file), OUTPUT (handoff stdout), CAPTURE_DIR.
run_case() {
  local name="$1" request="$2" result="$3" mode="$4" gate_out="$5" gate_rc="$6" fin="$7"
  local case_dir="$TMP_ROOT/case-$name"
  mkdir -p "$case_dir/run"
  CAPTURE_DIR="$case_dir"
  export CAPTURE_DIR
  printf '%s\n' "$request" > "$case_dir/request.json"
  printf '%s\n' "$result" > "$case_dir/result.json"
  RUN="$case_dir/run"; RES="$case_dir/result.json"
  OUTPUT="$(ADVANCE_ROADMAP_QA="$mode" FAKE_GATE_OUT="$gate_out" FAKE_GATE_RC="$gate_rc" FAKE_FIN_RESULT="$fin" \
    "$ROOT_DIR/qa-handoff.sh" --stamp s1 --request-file "$case_dir/request.json" --result-file "$RES" \
    --status-file "$case_dir/status.json" --providers codex --run-dir "$RUN" --root "$case_dir" \
    --code-dir "$case_dir" 2>&1)" || true
}

GATED='{"mode":"implement","qa_gate":true,"orchestrator":{"repo":"demo","branch":"roadmap/demo","linear_id":"DEV-1"}}'
UNGATED='{"mode":"implement","orchestrator":{"repo":"demo","branch":"roadmap/demo"}}'

# 1. off: no gate, no finalize, result untouched.
run_case off "$GATED" "$READY" off "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "off leaves ready-for-qa alone" "ready-for-qa" "$(jq -r .outcome "$RES")"
check "off never calls finalize" "no" "$([ -f "$CAPTURE_DIR/finalize-request.json" ] && echo yes || echo no)"

# 1b. unset ADVANCE_ROADMAP_QA defaults to off: same as case 1 (empty counts as unset).
run_case unset "$GATED" "$READY" "" "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "unset mode leaves ready-for-qa alone" "ready-for-qa" "$(jq -r .outcome "$RES")"
check "unset mode never calls finalize" "no" "$([ -f "$CAPTURE_DIR/finalize-request.json" ] && echo yes || echo no)"

# 2. review, request not gated (bookkeeping or a qa-less request): no-op.
run_case ungated "$UNGATED" "$READY" review "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "ungated request is not handed off" "ready-for-qa" "$(jq -r .outcome "$RES")"
check "ungated request never calls finalize" "no" "$([ -f "$CAPTURE_DIR/finalize-request.json" ] && echo yes || echo no)"

# 3. gated, worker shipped before QA: the gate does not run, and the bypass is logged.
run_case bypass "$GATED" "$SHIPPED_FIN" review "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "shipped-before-QA is logged as a bypass" "yes" "$(echo "$OUTPUT" | grep -q 'WARNING: QA gate was requested' && echo yes || echo no)"
check "shipped-before-QA is not re-run" "no" "$([ -f "$CAPTURE_DIR/finalize-request.json" ] && echo yes || echo no)"

# 4. pass: finalize gets the verdict, and its result replaces ready-for-qa.
run_case pass "$GATED" "$READY" review "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "pass logs verdict" "yes" "$(echo "$OUTPUT" | grep -q '=== qa verdict=pass source=code_review ===' && echo yes || echo no)"
check "finalize request is mode finalize" "finalize" "$(jq -r .mode "$CAPTURE_DIR/finalize-request.json")"
check "finalize request carries qa_gate" "true" "$(jq -r .qa_gate "$CAPTURE_DIR/finalize-request.json")"
check "finalize request carries the pass verdict" "pass" "$(jq -r .qa.verdict "$CAPTURE_DIR/finalize-request.json")"
check "finalize result replaces ready-for-qa" "shipped" "$(jq -r .outcome "$RES")"

# 5. fail: finalize gets the fail verdict, and its blocked-branch-left result is kept.
run_case fail "$GATED" "$READY" review "$FAIL_VERDICT" 1 '{"outcome":"blocked-branch-left","provider":"codex","branch":"roadmap/demo","summary":"QA failed"}'
check "fail logs verdict" "yes" "$(echo "$OUTPUT" | grep -q '=== qa verdict=fail source=code_review ===' && echo yes || echo no)"
check "finalize request carries the fail verdict" "fail" "$(jq -r .qa.verdict "$CAPTURE_DIR/finalize-request.json")"
check "fail keeps the branch-left result" "blocked-branch-left" "$(jq -r .outcome "$RES")"

# 5b. inconclusive: stays distinct from fail through the log and the finalize request.
run_case inconclusive "$GATED" "$READY" review '{"verdict":"inconclusive","source":"none","findings":[],"reason":"no fence"}' 1 '{"outcome":"blocked-branch-left","provider":"codex","summary":"no verdict"}'
check "inconclusive logs verdict" "yes" "$(echo "$OUTPUT" | grep -q '=== qa verdict=inconclusive source=none ===' && echo yes || echo no)"
check "finalize request carries inconclusive" "inconclusive" "$(jq -r .qa.verdict "$CAPTURE_DIR/finalize-request.json")"

# 6. gate crashes and prints nothing: recorded as a fail with source none.
run_case crash "$GATED" "$READY" review "" 2 '{"outcome":"blocked-branch-left","provider":"codex","summary":"QA failed"}'
check "crashed gate is a fail with source none" "fail/none" "$(jq -r '"\(.verdict)/\(.source)"' "$RUN/qa-verdict.json")"
check "crashed gate still finalizes with a fail" "fail" "$(jq -r .qa.verdict "$CAPTURE_DIR/finalize-request.json")"

# 7. finalize writes nothing: ready-for-qa must not survive; it becomes blocked-branch-left.
run_case silent "$GATED" "$READY" review "$PASS_VERDICT" 0 ""
check "silent finalize is recorded blocked-branch-left" "blocked-branch-left" "$(jq -r .outcome "$RES")"

# 8. finalize writes ready-for-qa again: same guard.
run_case looped "$GATED" "$READY" review "$PASS_VERDICT" 0 "$READY"
check "looping finalize is recorded blocked-branch-left" "blocked-branch-left" "$(jq -r .outcome "$RES")"

# 9. review mode is the default value run.sh passes; an unknown mode runs the review gate, with a note.
run_case unknown "$GATED" "$READY" grokbot "$PASS_VERDICT" 0 "$SHIPPED_FIN"
check "unknown mode still runs the gate" "yes" "$(echo "$OUTPUT" | grep -q "qa mode 'grokbot' has no implementation" && echo yes || echo no)"

# 10. run.sh wiring: both call sites exist, and the launcher runs the gate before worker.exit.
RUN_SH="$TEST_DIR/run.sh"
check "run.sh direct path calls the handoff" "yes" "$(grep -q '"\$QA_HANDOFF" --stamp' "$RUN_SH" && echo yes || echo no)"
check "run.sh launcher calls the handoff" "yes" "$(grep -q 'qa-handoff.sh\|QA_HANDOFF} --stamp' "$RUN_SH" && echo yes || echo no)"
launcher_handoff_line="$(grep -n 'QA_HANDOFF} --stamp' "$RUN_SH" | cut -d: -f1)"
launcher_exit_line="$(grep -n 'worker.exit; rm -f' "$RUN_SH" | cut -d: -f1)"
check "launcher gate runs before worker.exit is written" "yes" "$([ "${launcher_handoff_line:-0}" -lt "${launcher_exit_line:-0}" ] && echo yes || echo no)"

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "all qa-handoff checks passed"

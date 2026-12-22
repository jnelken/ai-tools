#!/usr/bin/env bash
# qa-handoff.sh — the QA gate between a worker's ready-for-qa pass and its finalize pass.
#
# run.sh calls this after every worker pass: in the direct path, and in the Superset launcher
# just before it writes worker.exit. It does nothing unless the request carries qa_gate: true,
# ADVANCE_ROADMAP_QA is not off, and the worker's result is ready-for-qa.
#
#   qa-handoff.sh --stamp S --request-file REQ --result-file RES --status-file ST \
#                 --providers P --run-dir RUN --root ROOT --code-dir DIR
#
# Steps: run lib/qa_gate.py against the branch; write the request for a finalize pass carrying
# the verdict; run worker.sh in finalize mode. The finalize result replaces RES. If nothing
# valid replaces it, RES becomes blocked-branch-left, so ready-for-qa never reaches the ledger.
# Prints its progress; run.sh sends that to the run log. Exit status: the finalize worker's
# status, or 0 when no finalize ran.
set -u

usage() { echo "usage: qa-handoff.sh --stamp S --request-file REQ --result-file RES --status-file ST --providers P --run-dir RUN --root ROOT --code-dir DIR" >&2; exit 2; }

STAMP="" REQ="" RES="" ST="" PROVIDERS="" RUN_DIR="" ROOT="" CODE_DIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --stamp) STAMP="$2"; shift 2 ;;
    --request-file) REQ="$2"; shift 2 ;;
    --result-file) RES="$2"; shift 2 ;;
    --status-file) ST="$2"; shift 2 ;;
    --providers) PROVIDERS="$2"; shift 2 ;;
    --run-dir) RUN_DIR="$2"; shift 2 ;;
    --root) ROOT="$2"; shift 2 ;;
    --code-dir) CODE_DIR="$2"; shift 2 ;;
    *) usage ;;
  esac
done
[ -n "$REQ" ] && [ -n "$RES" ] && [ -n "$RUN_DIR" ] && [ -n "$ROOT" ] || usage

HERE="$(cd "$(dirname "$0")" && pwd)"
QA_PY="$HERE/lib/qa_gate.py"
WORKER_SH="$HERE/worker.sh"
MODE="${ADVANCE_ROADMAP_QA:-review}"

[ "$MODE" = off ] && exit 0
[ -f "$REQ" ] || exit 0
[ "$(jq -r '.qa_gate // false' "$REQ" 2>/dev/null)" = true ] || exit 0

OUTCOME="$(jq -r '.outcome // empty' "$RES" 2>/dev/null)"
if [ "$OUTCOME" != ready-for-qa ]; then
  case "$OUTCOME" in
    shipped|shipped-deploy-failed)
      echo "=== WARNING: QA gate was requested but the worker reported $OUTCOME before QA; the gate did not run ===" ;;
  esac
  exit 0
fi
[ "$MODE" = review ] || echo "=== qa mode '$MODE' has no implementation yet; running the review gate ==="

mkdir -p "$RUN_DIR"
cp "$RES" "$RUN_DIR/worker-result-ready-for-qa.json"

# 1. The gate. It always writes a verdict; a crash inside it is recorded as a fail.
REPO="$(jq -r '.repo // .orchestrator.repo // empty' "$RES" 2>/dev/null)"
REPO_DIR=""
[ -n "$REPO" ] && REPO_DIR="$CODE_DIR/$REPO"
python3 "$QA_PY" run --request-file "$REQ" --result-file "$RES" --repo-dir "$REPO_DIR" \
  --root "$ROOT" --stamp "$STAMP" > "$RUN_DIR/qa-verdict.json" 2>> "$RUN_DIR/qa-gate.log"
if ! jq -e 'type == "object"' "$RUN_DIR/qa-verdict.json" >/dev/null 2>&1; then
  # The gate printed no verdict (it crashed before writing one): record that as a fail.
  printf '%s\n' '{"verdict":"fail","source":"none","findings":[],"reason":"QA gate produced no verdict"}' > "$RUN_DIR/qa-verdict.json"
fi
VERDICT="$(jq -r '.verdict // "fail"' "$RUN_DIR/qa-verdict.json" 2>/dev/null)"
SOURCE="$(jq -r '.source // "none"' "$RUN_DIR/qa-verdict.json" 2>/dev/null)"
case "$VERDICT" in pass|inconclusive) ;; *) VERDICT=fail ;; esac
echo "=== qa verdict=$VERDICT source=$SOURCE ==="

# 2. The finalize request: the same assignment, with the verdict attached.
FIN_REQ="$RUN_DIR/worker-request-finalize.json"
jq --slurpfile qa "$RUN_DIR/qa-verdict.json" '. + {mode: "finalize", qa_gate: true, qa: $qa[0]}' "$REQ" > "$FIN_REQ.tmp" \
  && mv "$FIN_REQ.tmp" "$FIN_REQ" || { echo "=== qa handoff: could not write the finalize request ==="; exit 1; }

# 3. Finalize: the worker merges on pass, or reports and leaves the branch on fail.
rm -f "$RES"
"$WORKER_SH" --stamp "$STAMP" --request-file "$FIN_REQ" --providers "$PROVIDERS" \
  --result-file "$RES" --status-file "$ST"
FIN_RC=$?

# 4. Never let ready-for-qa survive into the ledger.
if [ ! -s "$RES" ] || [ "$(jq -r '.outcome // empty' "$RES" 2>/dev/null)" = ready-for-qa ]; then
  BRANCH="$(jq -r '.orchestrator.branch // .branch // empty' "$REQ" 2>/dev/null)"
  PROVIDER="$(jq -r '.provider // "none"' "$RUN_DIR/worker-result-ready-for-qa.json" 2>/dev/null)"
  jq -n --arg b "$BRANCH" --arg p "$PROVIDER" --arg v "$VERDICT" \
    '{outcome: "blocked-branch-left", provider: $p, branch: ($b | if . == "" then null else . end),
      summary: ("QA gate ran (" + $v + "), but the finalize pass did not record a result. The branch is left for the next run.")}' \
    > "$RES"
  echo "=== qa finalize left no result; recorded blocked-branch-left ==="
  FIN_RC=1
fi
echo "=== qa finalize exit=$FIN_RC outcome=$(jq -r '.outcome // "none"' "$RES" 2>/dev/null) ==="
exit "$FIN_RC"

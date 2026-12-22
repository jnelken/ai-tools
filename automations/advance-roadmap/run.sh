#!/bin/zsh
# Scheduled roadmap advance — launched by launchd (com.jake.advance-roadmap).
#
# Architecture:
#   1. Refresh providers-usage.json (lib/usage.py — Claude/Codex/Cursor quota probes ∪ prior limits).
#   2. Read-only orchestrator: Codex Sol (high) default; Claude Sonnet (medium) fallback.
#   3. Parse ORCHESTRATOR_RESULT_JSON; dispatch worker.sh (Codex → Claude) in the
#      item's own Superset workspace terminal, so the PR it merges is credited (lib/workspaces.py).
#   4. Record limit hits for the next tick.
#   5. Append exactly one row to runs.jsonl (lib/runrecord.py) — the run record the
#      dashboard, state.json, Slack and the failure alert all read. Built from exit
#      codes seen here and result files the agents write; never from the log text.
#   6. Chain: if this run shipped a feature and the chain is under $CHAIN_MINUTES old, re-exec
#      for another item. Each link is a full run with its own stamp, log and row.
#
# Guardrails live in skills/advance-roadmap/SAFETY.md.
set -u

ROOT="${ADVANCE_ROADMAP_ROOT:-$HOME/.claude/automations/advance-roadmap}"
# Unattended: the status-glyph Stop hook must not force a sign-off turn over a result fence.
export ADVANCE_ROADMAP_HEADLESS=1
[ -r "$ROOT/lib/models.sh" ] || { echo "advance-roadmap: missing model defaults: $ROOT/lib/models.sh" >&2; exit 1; }
. "$ROOT/lib/models.sh"
# Personal machines only (OMEN, JXIV): this commits across the personal repos.
if [ -x "$HOME/dotfiles/bin/is-personal-machine" ]; then
  "$HOME/dotfiles/bin/is-personal-machine"
  if [ $? -eq 1 ]; then
    echo "advance-roadmap: work machine — runs on the personal machines only."
    exit 0
  fi
fi

# Where the personal repos live differs by machine; ai-tools' personal-code-dir
# decides (never ~/code, which holds work checkouts). Unresolved = nothing to do.
CODE_DIR="${PERSONAL_CODE_DIR:-$("${0:A:h:h:h}/bin/personal-code-dir" 2>/dev/null)}" || CODE_DIR=""
if [ -z "$CODE_DIR" ]; then
  echo "advance-roadmap: no personal code dir on this machine (set PERSONAL_CODE_DIR) — nothing to do."
  exit 0
fi
# Children (worker.sh, lib/*.py) resolve the same dir without re-deciding.
export PERSONAL_CODE_DIR="$CODE_DIR"
SKILL_DIR="${ADVANCE_ROADMAP_SKILL_DIR:-$HOME/.claude/skills/advance-roadmap}"
# ORCHESTRATOR.md lives in the conductor skill (skills/conductor); everything else stays in SKILL_DIR.
CONDUCTOR_DIR="${ADVANCE_ROADMAP_CONDUCTOR_DIR:-$(dirname "$SKILL_DIR")/conductor}"
USAGE_PY="$ROOT/lib/usage.py"
RECORD_PY="$ROOT/lib/runrecord.py"
PLAN_PY="$ROOT/lib/pendingplan.py"
TOKENS_PY="$ROOT/lib/tokens.py"
LINEAR_SNAP_PY="$ROOT/lib/linearsnap.py"
DEPLOY_SNAP_PY="$ROOT/lib/deploysnap.py"
VERDICT_PY="$ROOT/lib/verdict.py"
FENCE_PY="$ROOT/lib/lastfence.py"
MEMORY_PY="$ROOT/lib/runmemory.py"
SCOPE_PY="$ROOT/lib/linearscope.py"
LAST_VERDICT="${ADVANCE_ROADMAP_LAST_VERDICT:-$CODE_DIR/.advance-roadmap/last-verdict.json}"
# Provider-neutral: the plan belongs to the repos, not to whichever CLI orchestrates. One file
# per repo (pending-plan-<repo>.json), so parallel lanes never pick up each other's plan.
PENDING_DIR="${ADVANCE_ROADMAP_PENDING_DIR:-$CODE_DIR/.advance-roadmap}"
PENDING_PLAN=""
WORKER_SH="$ROOT/worker.sh"
# QA gate between a worker's ready-for-qa pass and its finalize pass (qa-handoff.sh, lib/qa_gate.py).
# review (default) runs /code-review low on the branch before merge; off keeps the single-pass flow.
# Exported so the Superset workspace launcher inherits it.
QA_HANDOFF="$ROOT/qa-handoff.sh"
QA_MODE="${ADVANCE_ROADMAP_QA:-review}"
export ADVANCE_ROADMAP_QA="$QA_MODE"
WORKSPACES_PY="$ROOT/lib/workspaces.py"
# Cross-machine repo claims on GitHub (ADR 0012), off unless ADVANCE_ROADMAP_CLAIMS=1.
CLAIMS_PY="$ROOT/lib/claims.py"
CLAIM_HEARTBEAT_S="${ADVANCE_ROADMAP_CLAIM_HEARTBEAT_S:-900}"
PARTIAL_TRIAGE_PY="$ROOT/lib/partialtriage.py"
# 1 = each dispatched item runs in its own Superset workspace and ships as a merged PR
# (the only output the Production Run leaderboard credits). 0 = run worker.sh in-process,
# for tests. With 1 and the Superset app down, a dispatch is skipped and its plan kept.
SUPERSET_MODE="${ADVANCE_ROADMAP_SUPERSET:-1}"
WORKER_TIMEOUT_MIN="${ADVANCE_ROADMAP_WORKER_TIMEOUT_MIN:-360}"
WORKER_POLL_S="${ADVANCE_ROADMAP_WORKER_POLL_S:-10}"

CLAUDE="${ADVANCE_ROADMAP_CLAUDE_BIN:-/Users/jake/.local/bin/claude}"
CODEX="${ADVANCE_ROADMAP_CODEX_BIN:-/opt/homebrew/bin/codex}"

ORCH_CODEX_MODEL="${ADVANCE_ROADMAP_ORCH_CODEX_MODEL:-$CODEX_MODEL_DEFAULT}"
ORCH_CLAUDE_MODEL="${ADVANCE_ROADMAP_ORCH_CLAUDE_MODEL:-$CLAUDE_PLANNER_MODEL_DEFAULT}"
ORCH_CLAUDE_EFFORT="${ADVANCE_ROADMAP_ORCH_CLAUDE_EFFORT:-$CLAUDE_PLANNER_EFFORT_DEFAULT}"

# ADVANCE_ROADMAP_EXTRA_PATH adds Linux CLI dirs (OMEN's systemd unit sets it; ADR 0012).
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.local/bin${ADVANCE_ROADMAP_EXTRA_PATH:+:$ADVANCE_ROADMAP_EXTRA_PATH}"
# No Homebrew on Linux: an unset CLI path falls back to the one on PATH.
[ -x "$CLAUDE" ] || CLAUDE="$(command -v claude 2>/dev/null || print -r -- "$CLAUDE")"
[ -x "$CODEX" ] || CODEX="$(command -v codex 2>/dev/null || print -r -- "$CODEX")"

LOGDIR="$ROOT/logs"
PROBE_FLAG="$ROOT/.dispatch-probe-done"
STATE_FILE="$ROOT/state.json"

# launchd gives a bare environment, so source the scheduled run's configuration.
SECRETS="${ADVANCE_ROADMAP_SECRETS:-$HOME/.claude/automations/secrets.env}"
[ -r "$SECRETS" ] && . "$SECRETS"

# A tick keeps shipping items back to back until one fails to ship or the chain
# passes this many minutes. The check is at the end of a link, so the last item
# can run past it. 0 = one item per tick.
CHAIN_MINUTES="${ADVANCE_ROADMAP_CHAIN_MINUTES:-40}"
# Lane mode: supervisor.py runs several of these at once in a scheduled window. It decides when
# a lane starts (no cadence gate here), holds the global lock itself, refills lanes instead of
# chaining, and tells each lane which repos the others are in.
LANE="${ADVANCE_ROADMAP_LANE:-}"
TARGET_REPO="${ADVANCE_ROADMAP_TARGET_REPO:-}"
if [ -n "$TARGET_REPO" ]; then
  LAST_VERDICT="${ADVANCE_ROADMAP_LAST_VERDICT:-$CODE_DIR/.advance-roadmap/last-verdict-$TARGET_REPO.json}"
fi
BATCH_PID="${ADVANCE_ROADMAP_BATCH_PID:-}"
# Thread N of a repo's work in one daily batch (daily_batch.py). Thread 1 is the repo's primary
# planner; later threads plan around the earlier ones' plans (PEER_PLANS) and own no bookkeeping.
THREAD="${ADVANCE_ROADMAP_THREAD:-1}"
case "$THREAD" in ''|*[!0-9]*|0) THREAD=1 ;; esac
# Match followup.take_repo_lock's REPO_THREAD_LOCK_CEILING so a repair's preclaimed
# slots cover every THREAD run.sh may open.
if [ "$THREAD" -gt 64 ]; then
  echo "FATAL: ADVANCE_ROADMAP_THREAD=$THREAD exceeds the repair lock ceiling (64)" >&2
  exit 2
fi
PEER_PLANS="${ADVANCE_ROADMAP_PEER_PLANS:-}"
BATCH_SNAPSHOT="${ADVANCE_ROADMAP_BATCH_SNAPSHOT:-}"
BUSY_REPOS="${ADVANCE_ROADMAP_BUSY_REPOS:-}"
INFLIGHT_STAMPS="${ADVANCE_ROADMAP_INFLIGHT_STAMPS:-}"
[ -n "$LANE" ] && CHAIN_MINUTES=0
CHAIN_START="${ADVANCE_ROADMAP_CHAIN_START:-$(date +%s)}"
CHAIN_LINK="${ADVANCE_ROADMAP_CHAIN_LINK:-1}"

regen_dashboard() {
  [ -f "$ROOT/gen-dashboard.py" ] || return 0
  python3 "$ROOT/gen-dashboard.py" >> "$LOG" 2>&1
}

PARTIAL_TRIAGE_FILE=""
[[ "$THREAD" -eq 1 && "$TARGET_REPO" =~ '^[A-Za-z0-9][A-Za-z0-9._-]*$' ]] \
  && PARTIAL_TRIAGE_FILE="$CODE_DIR/.advance-roadmap/partial-triage-$TARGET_REPO.md"
PLANNER_ACTIVE=0
ACTIVE_ORCH_OUT=""
ACTIVE_ORCH_PROVIDER=""
ACTIVE_PLANNER_STARTED=""
ACTIVE_ATTEMPT_CAPTURED=0
PARTIAL_TRIAGE_CONSUMED=0
PARTIAL_ATTEMPT_COUNT=0
capture_partial_attempt() {
  local ended="$1" out="$2" provider="$3" started="$4"
  [ -n "$PARTIAL_TRIAGE_FILE" ] || return 0
  PARTIAL_ATTEMPT_COUNT=$(( PARTIAL_ATTEMPT_COUNT + 1 ))
  local attempt_file="$RUN_DIR/partial-triage-attempt-$PARTIAL_ATTEMPT_COUNT.md"
  python3 "$PARTIAL_TRIAGE_PY" capture --repo "$TARGET_REPO" --provider "$provider" --ended "$ended" \
    --stamp "$STAMP" --started "$started" --result-json "$out.json" --session-file "$out.session" \
    --stdout "$out" --out "$attempt_file" >> "$LOG" 2>&1 \
    || echo "(partial triage capture failed for $TARGET_REPO/$provider)" >> "$LOG"
  ACTIVE_ATTEMPT_CAPTURED=1
}
combine_partial_triage() {
  [ -n "$PARTIAL_TRIAGE_FILE" ] || return 0
  python3 "$PARTIAL_TRIAGE_PY" combine --repo "$TARGET_REPO" --stamp "$STAMP" --ended "$1" \
    --attempt-dir "$RUN_DIR" --out "$PARTIAL_TRIAGE_FILE" >> "$LOG" 2>&1 \
    || echo "(partial triage combine failed for $TARGET_REPO)" >> "$LOG"
}
on_planner_term() {
  if [ "$PLANNER_ACTIVE" -eq 1 ]; then
    capture_partial_attempt planning-timeout "$ACTIVE_ORCH_OUT" "$ACTIVE_ORCH_PROVIDER" "$ACTIVE_PLANNER_STARTED"
    combine_partial_triage planning-timeout
  fi
  exit 143
}

mkdir -p "$LOGDIR"
STAMP="${ADVANCE_ROADMAP_STAMP:-$(date +%Y%m%d-%H%M%S)}"  # the supervisor picks unique lane stamps
LOG="$LOGDIR/run-$STAMP.log"
find "$LOGDIR" -name 'run-*.log' -mtime +30 -delete 2>/dev/null

# Per-run scratch the agents write into; runs.jsonl is the durable copy.
RUN_DIR="$ROOT/runs/$STAMP"
mkdir -p "$RUN_DIR"
# A decision replan covers one ticket, not the whole repo. Never read or write
# the repo-wide no-work verdict for this narrower scope.
if [ "${ADVANCE_ROADMAP_TARGETED_DECISION:-0}" = "1" ]; then
  LAST_VERDICT="$RUN_DIR/target-verdict.json"
fi
find "$ROOT/runs" -mindepth 1 -maxdepth 1 -type d -mtime +30 -exec rm -rf {} + 2>/dev/null
ORCH_RESULT="$RUN_DIR/orchestrator-result.json"
WORKER_RESULT="$RUN_DIR/worker-result.json"
WORKER_STATUS="$RUN_DIR/worker-status.json"
# Every model call this run makes (orchestrator here, worker and reviewers in worker.sh /
# review.sh) appends a line; runrecord.py folds it into the run row.
USAGE_LOG="$RUN_DIR/model-usage.jsonl"

RECORDED=0
ORCH=""
orch_rc=""
planner_failed=0
record() {
  # record STATUS [DETAIL] [EXIT] — exactly once per run.
  [ "$RECORDED" -eq 0 ] || return 0
  RECORDED=1
  local -a extra=()
  [ -n "$TARGET_REPO" ] && extra+=(--repo "$TARGET_REPO")
  [ -n "${3:-}" ] && extra+=(--exit "$3")
  [ -n "$LANE" ] && extra+=(--lane "$LANE")
  [ -f "$RUN_DIR/workspace.json" ] && extra+=(--expect-pr)  # a workspace run must ship a PR
  [ -n "${orch_rc:-}" ] && extra+=(--orch-exit "$orch_rc")
  [ -f "$RUN_DIR/quota-gates.json" ] && extra+=(--quota-gates "$RUN_DIR/quota-gates.json")
  python3 "$RECORD_PY" --root "$ROOT" append --stamp "$STAMP" --status "$1" \
    --detail "${2:-}" "${extra[@]}" \
    --orch-provider "$ORCH" \
    --orch-result "$ORCH_RESULT" \
    --worker-status "$WORKER_STATUS" --worker-result "$WORKER_RESULT" \
    --usage-log "$USAGE_LOG" --linear-snapshot "$RUN_DIR/linear-snapshot.json" \
    --target-repo "$TARGET_REPO" >> "$LOG" 2>&1 || true
}
# ── Follow-ups (deterministic report-only until Phase B slice 3) ───────────────
# A lone run (not a batch lane) queues its own follow-ups (followup.py): a project cleanup when
# a link shipped, and once the chain stops, one tooling-hardening pass over every link. The batch
# does this itself for its lanes. Slice 2 runs recognition tests only (no model) — no repair/PR/Linear.
FOLLOWUP_PY="$ROOT/followup.py"
CHAIN_STAMPS="${ADVANCE_ROADMAP_CHAIN_STAMPS:+$ADVANCE_ROADMAP_CHAIN_STAMPS }$STAMP"
CHAIN_ORIGIN="${ADVANCE_ROADMAP_CHAIN_ORIGIN:-run-$STAMP}"
followups=0
if [ -z "$LANE" ] && [ -z "$BATCH_PID" ] && [ "${ADVANCE_ROADMAP_FOLLOWUP:-}" != "1" ] \
   && [ "${ADVANCE_ROADMAP_FOLLOWUPS:-1}" = "1" ] && [ -f "$FOLLOWUP_PY" ]; then
  followups=1
fi
link_started=0   # this link got past the cadence/window gates and is a real run
item_hooked=0
chain_finalized=0
followup_item_done() {
  [ "$followups" = 1 ] && [ "$item_hooked" = 0 ] || return 0
  item_hooked=1
  python3 "$FOLLOWUP_PY" hook item-done --stamp "$STAMP" --origin "$CHAIN_ORIGIN" >> "$LOG" 2>&1 || true
}
# The chain stopped, however this link exited: queue its tooling pass, then drain detached so this
# run's locks are released first (the cleanup waits for the repo to be quiescent; --wait-s bounds
# that wait). Runs from the EXIT trap, which the chain's re-exec clears; a link-1 tick that never
# started a run has nothing to follow up.
followup_chain_end() {
  [ "$followups" = 1 ] && [ "$chain_finalized" = 0 ] || return 0
  [ "$CHAIN_LINK" -gt 1 ] || [ "$link_started" = 1 ] || return 0
  chain_finalized=1
  followup_item_done
  local -a fu_args=()
  local s
  for s in ${=CHAIN_STAMPS}; do fu_args+=(--stamp "$s"); done
  python3 "$FOLLOWUP_PY" hook run-end --origin "$CHAIN_ORIGIN" "${fu_args[@]}" >> "$LOG" 2>&1 || true
  nohup python3 "$FOLLOWUP_PY" drain --origin "$CHAIN_ORIGIN" --wait-s "${ADVANCE_ROADMAP_FOLLOWUP_WAIT_S:-1800}" \
    >> "$LOGDIR/followup-$CHAIN_ORIGIN.log" 2>&1 < /dev/null &!
  echo "=== follow-ups: queued for $CHAIN_ORIGIN ($CHAIN_STAMPS); draining in the background ===" >> "$LOG"
}
planner_quota_record() {
  # planner_quota_record OUT [--primary P] [--hit P=FILE]... — every planner who is out and until
  # when. When quota-record (which refreshes first) fails, the gates as last saved still name them.
  local out="$1"; shift
  python3 "$USAGE_PY" --root "$ROOT" quota-record --role orchestrator "$@" > "$out" 2>/dev/null && return 0
  python3 - "$USAGE_PY" "$ROOT" "$@" > "$out" 2>/dev/null <<'PY' && return 0
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import usage
args, hits, primary = sys.argv[3:], [], None
for flag, value in zip(args[::2], args[1::2]):
    if flag == "--hit":
        hits.append(value)
    elif flag == "--primary":
        primary = value
print(json.dumps(usage.saved_quota_record(Path(sys.argv[2]), "orchestrator",
                                          usage.read_attempts(None, hits), primary)))
PY
  rm -f "$out"; return 1
}
save_quota_gates() {
  # So a batch's quota summary counts this repo's skip too.
  planner_quota_record "$RUN_DIR/quota-gates.json" || true
}
on_exit() {
  local rc=$?
  [ -n "${LOCK:-}" ] && [ "${HOLDS_LOCK:-0}" -eq 1 ] && rm -rf "$LOCK"
  if [ "$RECORDED" -ne 1 ]; then
    record aborted "run.sh exited $rc before recording" "$rc"
    regen_dashboard
  fi
  followup_chain_end
  post_continuous_summary
  cleanup_workspaces
}
post_slack() {
  local entry="$1"
  shift
  local slackagent_dir="${ADVANCE_ROADMAP_SLACKAGENT_DIR:-$CODE_DIR/slackagent}"
  local script="$slackagent_dir/scripts/post-roadmap-summary.mjs"
  if [ ! -f "$script" ]; then
    echo "=== slack: Slackagent unavailable ===" >> "$LOG"
    return 0
  fi
  if python3 - "$ROOT/lib/$entry" "$script" "$@" >> "$LOG" 2>&1 <<'PY'
import subprocess, sys
try:
    sys.exit(subprocess.run(['node', sys.argv[1], '--script', sys.argv[2], *sys.argv[3:]],
                            timeout=120, stdin=subprocess.DEVNULL).returncode)
except (OSError, subprocess.TimeoutExpired):
    print('Slackagent could not run or timed out', file=sys.stderr)
    sys.exit(1)
PY
  then
    echo "=== slack: $entry posted ===" >> "$LOG"
  else
    echo "=== slack: $entry unavailable or refused (non-fatal) ===" >> "$LOG"
  fi
}
post_run_summary() {
  # Milestone yields are recovery details. Keep quota stops and requests for input visible.
  if python3 "$ROOT/lib/notification_policy.py" "$ROOT/runs.jsonl" "$STAMP" "$RUN_DIR"; then
    echo "=== slack: routine checkpoint suppressed ===" >> "$LOG"
    return 0
  fi
  post_slack post_run_summary.mjs --stamp "$STAMP" --runs "$ROOT/runs.jsonl"
}
post_continuous_summary() {
  [ "${ADVANCE_ROADMAP_CONTINUOUS:-0}" = "1" ] && [ -n "$BATCH_PID" ] || return 0
  [ "${ADVANCE_ROADMAP_RUN_SUMMARY:-1}" = "1" ] || return 0
  post_run_summary
}
cleanup_workspaces() {
  if [ "$SUPERSET_MODE" = "1" ] && [ -f "$WORKSPACES_PY" ]; then
    python3 "$WORKSPACES_PY" cleanup --root "$ROOT" --min-idle-minutes 0 >> "$LOG" 2>&1 || echo "(workspace cleanup failed — non-fatal)" >> "$LOG"
  fi
}
trap on_exit EXIT
trap 'exit 130' INT
trap on_planner_term TERM

# ── Cadence ───────────────────────────────────────────────────────────────────
# launchd fires once an hour inside two daily sprint windows (10:30–15:30, 16:00–21:00;
# the tick list is in the plist). ADVANCE_ROADMAP_CADENCE_HOURS (plist: 1, so every tick
# runs) is the base. gen-dashboard.py owns the backoff and writes cadence_hours to
# state.json: the base normally, 2× after 4 consecutive blocked runs, 4× after 8, capped at
# 24h. Any run that ships resets it. A tick runs when (hour - 3) is a multiple of the
# cadence, so backoff thins the window's ticks (2× keeps the odd hours) rather than
# moving them. Pick a divisor of 24 or the grid drifts at midnight.
# A Linear ticket edit since the last no-work verdict bypasses the backoff (below).
export ADVANCE_ROADMAP_CADENCE_HOURS="${ADVANCE_ROADMAP_CADENCE_HOURS:-1}"
BASE_CADENCE="$ADVANCE_ROADMAP_CADENCE_HOURS"
case "$BASE_CADENCE" in ''|0|*[!0-9]*) BASE_CADENCE=1 ;; esac
CADENCE="$BASE_CADENCE"
if [ -r "$STATE_FILE" ] && command -v jq >/dev/null 2>&1; then
  CADENCE="$(jq -r ".cadence_hours // $BASE_CADENCE" "$STATE_FILE" 2>/dev/null || echo "$BASE_CADENCE")"
fi
case "$CADENCE" in ''|0|*[!0-9]*) CADENCE="$BASE_CADENCE" ;; esac
[ "$CADENCE" -lt "$BASE_CADENCE" ] && CADENCE="$BASE_CADENCE"  # state.json from an older, faster base
HOUR_NOW=$(( 10#$(date +%H) ))
on_grid() { [ $(( (HOUR_NOW - 3 + 24) % $1 )) -eq 0 ]; }
# Sprint windows ("HH:MM-HH:MM …", set in the plist; unset = always). launchd fires a tick
# missed during sleep when the Mac wakes, so a 2am wake would otherwise start a run.
in_window() {
  [ -n "${ADVANCE_ROADMAP_WINDOWS:-}" ] || return 0
  local now=$(( 10#$(date +%H) * 60 + 10#$(date +%M) )) w a b
  for w in ${=ADVANCE_ROADMAP_WINDOWS}; do
    a="${w%-*}"; b="${w#*-}"
    [ "$now" -ge $(( 10#${a%:*} * 60 + 10#${a#*:} )) ] && [ "$now" -lt $(( 10#${b%:*} * 60 + 10#${b#*:} )) ] && return 0
  done
  return 1
}
if [ -z "$LANE" ] && [ "$CHAIN_LINK" -eq 1 ] && ! in_window; then  # the supervisor owns lane timing
  # A catch-up fire outside the windows: not a run, so no record, log or dashboard churn.
  rm -f "$LOG"; rm -rf "$RUN_DIR"; RECORDED=1
  exit 0
fi
if [ -n "$LANE" ]; then
  :  # the supervisor's window replaces the cadence grid and its backoff
elif [ "$CHAIN_LINK" -eq 1 ] && ! on_grid "$BASE_CADENCE"; then
  # An hourly tick between slots: not a run, so no record, log or dashboard churn.
  rm -f "$LOG"; rm -rf "$RUN_DIR"; RECORDED=1
  exit 0
fi
run_this_tick=1
if [ -n "$LANE" ] || [ "$CHAIN_LINK" -gt 1 ]; then
  :  # the tick already passed this gate; a shipped link resets cadence anyway
elif ! on_grid "$CADENCE"; then
  run_this_tick=0  # a base slot the backoff skips
fi
# A ticket edit since the last no-work verdict (a repo label added, a blocker answered,
# a ticket moved out of Needs Input) is Jake unblocking something: run now rather than wait
# out the backoff. Read-only peek — repo churn doesn't bypass, and no verdict means no bypass.
# (A run's own Needs-Input/Paused writes don't cause a false bypass at the *next* tick: the
# fingerprint saved below is taken after the worker runs, so those writes are already baked in.)
if [ "$run_this_tick" -eq 0 ]; then
  peek_snap="$RUN_DIR/backoff-peek-snapshot.json"
  peek_fp="$RUN_DIR/backoff-peek-fingerprint.json"
  python3 "$LINEAR_SNAP_PY" --out "$peek_snap" >> "$LOG" 2>&1
  python3 "$VERDICT_PY" fingerprint --snapshot "$peek_snap" --out "$peek_fp" >> "$LOG" 2>&1
  if ticket_changes="$(python3 "$VERDICT_PY" ticket-changes --file "$LAST_VERDICT" --fingerprint "$peek_fp")"; then
    echo "(backoff bypassed — ticket changes since last verdict: $ticket_changes)" >> "$LOG"
    run_this_tick=1
  fi
fi
if [ "$run_this_tick" -eq 0 ]; then
  streak="$(jq -r '.blocked_streak // 0' "$STATE_FILE" 2>/dev/null || echo '?')"
  echo "=== advance-roadmap $STAMP: skipping — backed off to every ${CADENCE}h after ${streak} blocked runs ===" >> "$LOG"
  record skipped-backoff "cadence ${CADENCE}h after ${streak} blocked runs"
  ln -sf "$LOG" "$LOGDIR/latest.log"
  regen_dashboard
  exit 0
fi

if [ ! -f "$USAGE_PY" ]; then
  echo "=== advance-roadmap $STAMP: FATAL missing $USAGE_PY ===" >> "$LOG"
  record aborted "missing $USAGE_PY" 1
  ln -sf "$LOG" "$LOGDIR/latest.log"
  regen_dashboard
  exit 1
fi

[ -n "$BATCH_PID" ] || python3 "$USAGE_PY" --root "$ROOT" refresh >> "$LOG" 2>&1 || true

ORCH="$(python3 "$USAGE_PY" --root "$ROOT" pick-orchestrator 2>/dev/null | tr -d '\r')"
orch_pick_rc=$?
# A saved plan may run without a planner lease. If it cannot be reused,
# run_orchestrator below refuses an unreserved planning call.
[ "${ADVANCE_ROADMAP_BUDGET_PENDING:-0}" = 1 ] && ORCH="${ADVANCE_ROADMAP_BUDGET_PLANNER:-none}" && orch_pick_rc=0
if [ "$orch_pick_rc" -ne 0 ] || [ -z "$ORCH" ] || { [ "$ORCH" = "none" ] && [ "${ADVANCE_ROADMAP_BUDGET_PENDING:-0}" != 1 ]; }; then
  echo "=== advance-roadmap $STAMP: skipping — no orchestrator available ===" >> "$LOG"
  ORCH=""
  save_quota_gates
  record skipped-quota "no orchestrator available"
  ln -sf "$LOG" "$LOGDIR/latest.log"
  regen_dashboard
  exit 0
fi

WORKERS="$(python3 "$USAGE_PY" --root "$ROOT" pick-worker-chain 2>/dev/null | tr -d '\r' || true)"

# One scheduler at a time: a lone run holds this lock, and so does supervisor.py for its whole
# window (its lanes run under it). The real lock is a kernel fcntl lock on run.lock.f — released
# by the kernel when its holder dies, so never stale, and shared with supervisor.py
# (fcntl.lockf). -e keeps it across a chain link's exec. The run.lock directory beside it is only
# the "a run is in flight" marker serve.py reads; whoever holds the kernel lock owns the marker.
zmodload zsh/system
LOCK="$ROOT/run.lock"
if [ -z "$LANE" ]; then
  : >> "$ROOT/run.lock.f"  # zsystem flock won't create its file
  if ! zsystem flock -t 0 -e -f RUN_LOCK_FD "$ROOT/run.lock.f" 2>/dev/null; then
    echo "=== advance-roadmap $STAMP: another run holds $LOCK — skipping ===" >> "$LOG"
    record skipped-lock "another run held the lock"
    ln -sf "$LOG" "$LOGDIR/latest.log"
    regen_dashboard
    exit 0
  fi
  rm -rf "$LOCK"  # a dead holder's marker; the kernel lock says it's ours now
  mkdir "$LOCK" 2>/dev/null || {
    echo "=== advance-roadmap $STAMP: could not take lock — skipping ===" >> "$LOG"
    record skipped-lock "could not take lock"
    ln -sf "$LOG" "$LOGDIR/latest.log"
    regen_dashboard
    exit 0
  }
  print -r -- $$ > "$LOCK/pid"
  HOLDS_LOCK=1
fi

# Workers run in Superset workspace terminals, so with the app down there's nothing to
# dispatch into: skip before spending an orchestrator pass. Any pending plan waits.
if [ "$SUPERSET_MODE" = "1" ] && ! python3 "$WORKSPACES_PY" available >> "$LOG" 2>&1; then
  echo "=== advance-roadmap $STAMP: skipping — Superset app or host service not reachable ===" >> "$LOG"
  record skipped-superset "Superset app or host service not reachable"
  ln -sf "$LOG" "$LOGDIR/latest.log"
  regen_dashboard
  exit 0
fi

# Workspaces whose PR Superset has seen merged are done; delete them so the sidebar and
# ~/.paradev/worktrees don't pile up. Never earlier — see lib/workspaces.py.
if [ "$SUPERSET_MODE" = "1" ] && [ -z "$LANE" ] && [ -f "$WORKSPACES_PY" ]; then  # lanes: the supervisor cleans up
  python3 "$WORKSPACES_PY" cleanup >> "$LOG" 2>&1 || echo "(workspace cleanup failed — non-fatal)" >> "$LOG"
fi

# run_worker_in_workspace REQ — run worker.sh in a Superset workspace terminal for the
# request's repo/branch and wait for it. Sets worker_rc. Returns 0 when the worker ran,
# 1 when Superset couldn't host it (sets superset_skip to why; the plan is kept).
run_worker_in_workspace() {
  local req="$1" repo branch slug name launcher="$RUN_DIR/worker-launch.zsh"
  repo="$(jq -r '.orchestrator.repo // empty' "$req")"
  branch="$(jq -r '.orchestrator.branch // empty' "$req")"
  if [ -z "$repo" ] || [ ! -d "$CODE_DIR/$repo" ]; then
    superset_skip="dispatch names no repo directory ($repo)"; return 1
  fi
  [ -n "$branch" ] || branch="roadmap/$STAMP"
  slug="${branch#roadmap/}"
  name="roadmap $repo $(jq -r '.orchestrator.linear_id // empty' "$req") ${slug}"
  # A worker an earlier run timed out on may still be going in this branch's workspace;
  # never start a second one beside it.
  # inflight/<repo>/<slug>.pid: the directory names the repo, so a repo or slug with "--" reads right.
  # Legacy flat inflight/<repo>--<slug>.pid is still honored so an older run's worker is seen.
  local inflight="$ROOT/inflight/$repo/${slug//\//-}.pid"
  local inflight_legacy="$ROOT/inflight/${repo}--${slug//\//-}.pid"
  mkdir -p "$ROOT/inflight/$repo"
  if { [ -s "$inflight" ] && kill -0 "$(cat "$inflight")" 2>/dev/null; } || \
     { [ -s "$inflight_legacy" ] && kill -0 "$(cat "$inflight_legacy")" 2>/dev/null; }; then
    superset_skip="a worker from an earlier run is still running on $branch"; return 1
  fi
  # One machine per repo (ADR 0012): claim the repo on GitHub before any workspace exists. Another
  # machine's live claim keeps this plan for a later run; so does a claim we couldn't make.
  local claim_item claim_repo="$CODE_DIR/$repo" claims_on="${ADVANCE_ROADMAP_CLAIMS:-}"
  [ -n "$claims_on" ] || { [ -f "$ROOT/claims.on" ] && claims_on=1 || claims_on=0; }
  claim_item="$(jq -r '.orchestrator.linear_id // empty' "$req")"
  [ -n "$claim_item" ] || claim_item="$branch"
  if [ "$claims_on" = 1 ]; then
    local claim_out claim_rc=0
    claim_out="$(python3 "$CLAIMS_PY" claim --repo "$claim_repo" --item "$claim_item" \
                   --branch "$branch" --stamp "$STAMP" 2>>"$LOG")" || claim_rc=$?
    if [ "$claim_rc" -eq 3 ]; then
      claim_skip=1
      superset_skip="$repo is claimed by $(print -r -- "$claim_out" | jq -r '.host // "another machine"' 2>/dev/null) for $(print -r -- "$claim_out" | jq -r '.item // "another item"' 2>/dev/null)"
      return 1
    elif [ "$claim_rc" -ne 0 ]; then
      claim_skip=1; superset_skip="could not claim $repo on GitHub"; return 1
    fi
    echo "(claimed $repo for $claim_item on GitHub)"
  fi
  # The terminal runs the user's shell, not launchd's env: carry over what this run set.
  {
    print -r -- '#!/bin/zsh'
    local v
    for v in ${(k)parameters[(I)ADVANCE_ROADMAP_*]} PERSONAL_CODE_DIR; do
      case "$v" in *WEBHOOK*|*SECRET*|*TOKEN*|*KEY*) continue ;; esac  # secrets stay in secrets.env
      [ -n "${(P)v-}" ] && print -r -- "export $v=${(q)${(P)v}}"
    done
    print -r -- "print -r -- \$\$ > ${(q)RUN_DIR}/worker.pid; print -r -- \$\$ > ${(q)inflight}"
    print -r -- "${(q)WORKER_SH} --stamp ${(q)STAMP} --request-file ${(q)req} --providers ${(q)WORKERS} --result-file ${(q)WORKER_RESULT} --status-file ${(q)WORKER_STATUS} 2>&1 | tee ${(q)RUN_DIR}/worker-output.log"
    print -r -- "rc=\${pipestatus[1]}"
    # The QA gate and finalize pass run before worker.exit is written, so run.sh waits for them.
    print -r -- "${(q)QA_HANDOFF} --stamp ${(q)STAMP} --request-file ${(q)req} --result-file ${(q)WORKER_RESULT} --status-file ${(q)WORKER_STATUS} --providers ${(q)WORKERS} --run-dir ${(q)RUN_DIR} --root ${(q)ROOT} --code-dir ${(q)CODE_DIR} >> ${(q)RUN_DIR}/worker-output.log 2>&1 || rc=\$?"
    print -r -- "print -r -- \$rc > ${(q)RUN_DIR}/worker.exit; rm -f ${(q)inflight}"
    # Settle here too: if run.sh timed out and moved on, nothing else would, and the next
    # tick would relaunch an item this worker already shipped.
    print -r -- "if python3 ${(q)PLAN_PY} --file ${(q)PENDING_PLAN} settle --worker-result ${(q)WORKER_RESULT} --worker-rc \$rc --request-file ${(q)req} >/dev/null 2>&1; then print -r -- complete > ${(q)RUN_DIR}/worker.complete; fi"
    # A settled item frees its repo for the other machines, even when run.sh stopped waiting.
    if [ "$claims_on" = 1 ]; then
      print -r -- "if [ -f ${(q)RUN_DIR}/worker.complete ]; then python3 ${(q)CLAIMS_PY} release --repo ${(q)claim_repo} --item ${(q)claim_item} >/dev/null 2>&1; fi"
    fi
  } > "$launcher"
  chmod 700 "$launcher"
  rm -f "$RUN_DIR/worker.pid" "$RUN_DIR/worker.exit" "$RUN_DIR/worker.complete"
  if ! python3 "$WORKSPACES_PY" launch --repo "$CODE_DIR/$repo" --branch "$branch" --name "${name//  / }" \
       --command "/bin/zsh ${(q)launcher}" --out "$RUN_DIR/workspace.json" >> "$LOG" 2>&1; then
    [ "$claims_on" = 1 ] && python3 "$CLAIMS_PY" release --repo "$claim_repo" --item "$claim_item" >> "$LOG" 2>&1
    superset_skip="could not create the Superset workspace for $repo ($branch)"; return 1
  fi
  echo "(worker running in Superset workspace $(jq -r '.workspace_id' "$RUN_DIR/workspace.json") on $branch)"
  local waited=0 pid="" beat=0
  while [ ! -f "$RUN_DIR/worker.exit" ]; do
    sleep "$WORKER_POLL_S"; waited=$(( waited + WORKER_POLL_S ))
    if [ "$claims_on" = 1 ] && [ $(( waited - beat )) -ge "$CLAIM_HEARTBEAT_S" ]; then
      beat=$waited
      python3 "$CLAIMS_PY" heartbeat --repo "$claim_repo" --item "$claim_item" >> "$LOG" 2>&1 \
        || echo "(claim heartbeat for $repo failed; the claim stays until it goes stale)" >> "$LOG"
    fi
    [ -z "$pid" ] && [ -s "$RUN_DIR/worker.pid" ] && pid="$(cat "$RUN_DIR/worker.pid")"
    if [ -z "$pid" ] && [ "$waited" -ge 180 ]; then
      echo "(the workspace terminal never started the worker)"; worker_rc=1
      [ "$claims_on" = 1 ] && python3 "$CLAIMS_PY" release --repo "$claim_repo" --item "$claim_item" >> "$LOG" 2>&1
      return 0
    fi
    if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null && [ ! -f "$RUN_DIR/worker.exit" ]; then
      echo "(worker terminal exited without an exit code — closed or killed)"; worker_rc=1; break
    fi
    if [ "${ADVANCE_ROADMAP_CONTINUOUS:-0}" != 1 ] && [ "$waited" -ge $(( WORKER_TIMEOUT_MIN * 60 )) ]; then
      echo "(worker still running after ${WORKER_TIMEOUT_MIN}m — leaving it, recording a timeout)"; worker_rc=124; break
    fi
  done
  [ -f "$RUN_DIR/worker.exit" ] && worker_rc="$(cat "$RUN_DIR/worker.exit")"
  case "$worker_rc" in ''|*[!0-9]*) worker_rc=1 ;; esac
  # Release only finished work. A timeout or an interrupted worker keeps the claim, so only this
  # machine resumes the item (or another takes it over once the claim goes stale).
  if [ "$claims_on" = 1 ] && { [ "$worker_rc" = 0 ] || [ -f "$RUN_DIR/worker.complete" ]; }; then
    python3 "$CLAIMS_PY" release --repo "$claim_repo" --item "$claim_item" >> "$LOG" 2>&1 || true
  fi
  cat "$RUN_DIR/worker-output.log" 2>/dev/null
  return 0
}

extract_json_fence() {
  # extract_json_fence LABEL infile outfile
  python3 - "$1" "$2" "$3" <<'PY'
import json, sys
label, infile, outfile = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(infile, encoding="utf-8", errors="replace").read()
start = f"```{label}"
# Callers pass a final answer only, never a transcript. That answer may still quote a
# malformed fence before its own, so take the last fence whose body actually parses.
end = len(text)
while (i := text.rfind(start, 0, end)) >= 0:
    end = i
    nl = text.find("\n", i)
    j = text.find("```", nl + 1) if nl >= 0 else -1
    if j < 0:
        continue
    body = text[nl + 1:j].strip()
    try:
        json.loads(body)
    except ValueError:
        continue
    open(outfile, "w", encoding="utf-8").write(body + "\n")
    sys.exit(0)
sys.exit(1)
PY
}

record_limit_from_log() {
  # record_limit_from_log PROVIDER LOGFILE [HIT_OUT] — HIT_OUT gets the recorded hit (reset time) as JSON.
  local provider="$1" logfile="$2" hit_out="${3:-}"
  # Only treat as a live CLI limit if the message looks like a banner, not prose
  # inside ORCHESTRATOR.md / prior logs the model may have read (those contain
  # the phrase "session limit" and were falsely tripping same-run failover).
  local text
  text="$(rg -m1 -i \
    '^(you.?ve hit your (session |usage )?limit|hit your session limit|rate limit exceeded|quota exceeded|out of (usage|credits|quota)\b)' \
    "$logfile" || true)"
  [ -n "$text" ] || return 1
  # Saved before the shared usage file is touched, so the run record keeps the banner and its
  # reset even when that update fails.
  if [ -n "$hit_out" ]; then
    python3 "$USAGE_PY" parse-limit --provider "$provider" --text "$text" --scope orchestrator \
      > "$hit_out" 2>/dev/null \
      || python3 -c 'import json, sys; print(json.dumps({"provider": sys.argv[1], "exact_cli_text": sys.argv[2]}))' \
           "$provider" "$text" > "$hit_out"
  fi
  python3 "$USAGE_PY" --root "$ROOT" record-limit --provider "$provider" --text "$text" --scope orchestrator \
    || true
  return 0
}

run_orchestrator_codex() {
  local out="$1" prompt="$2"
  # -o writes only the final message, so the fence can't be confused with the
  # prompt or ORCHESTRATOR.md that Codex echoes into stdout.
  rm -f "$out.last" "$out.json" "$out.session"
  # CODE_DIR is a multi-repo parent, not a git checkout — skip the repo check.
  "$CODEX" exec \
    -o "$out.last" \
    -m "$ORCH_CODEX_MODEL" \
    -c model_reasoning_effort=high \
    -s read-only \
    -C "$CODE_DIR" \
    --add-dir "$CODE_DIR" \
    --skip-git-repo-check \
    "$prompt" >"$out" 2>&1 </dev/null
  local rc=$?
  python3 "$TOKENS_PY" codex "$out" --role orchestrator --model "$ORCH_CODEX_MODEL" \
    --log "$USAGE_LOG" --session-out "$out.session" >> "$LOG" 2>&1
  return $rc
}

run_orchestrator_claude() {
  local out="$1" prompt="$2"
  rm -f "$out.last" "$out.json" "$out.session"
  python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/claude-session" run --label "roadmap:orchestrator:${STAMP:-unknown}" -- "$CLAUDE" -p "$prompt" \
    --model "$ORCH_CLAUDE_MODEL" \
    --effort "$ORCH_CLAUDE_EFFORT" \
    --permission-mode plan \
    --permission-prompts none \
    --disallowedTools "Edit,Write,NotebookEdit" \
    --add-dir "$CODE_DIR" \
    --output-format json >"$out.json" 2>&1
  local rc=$?
  # json carries the per-model token counts; tokens.py turns it back into plain text at $out,
  # and writes the json's final answer alone to $out.last, as Codex's -o does.
  python3 "$TOKENS_PY" claude-json "$out.json" "$out" --final "$out.last" --role orchestrator \
    --model "$ORCH_CLAUDE_MODEL" --log "$USAGE_LOG" >> "$LOG" 2>&1
  [ -s "$out" ] || cp "$out.json" "$out" 2>/dev/null   # tokens.py missing or broken: keep the raw output
  return $rc
}

run_orchestrator() {
  # run_orchestrator PROVIDER OUT PROMPT — 127 when that provider's CLI is missing.
  if [ -n "${ADVANCE_ROADMAP_BUDGET_PLANNER:-}" ] && [ "$1" != "$ADVANCE_ROADMAP_BUDGET_PLANNER" ]; then
    echo "planner $1 has no batch budget reservation" > "$2"; return 3
  fi
  case "$1" in
    codex)  command -v "$CODEX" >/dev/null 2>&1 || { echo "codex not found: $CODEX" > "$2"; return 127; }
            run_orchestrator_codex "$2" "$3" ;;
    claude) [ -x "$CLAUDE" ] || { echo "claude not found: $CLAUDE" > "$2"; return 127; }
            run_orchestrator_claude "$2" "$3" ;;
    *) echo "unknown orchestrator $1" > "$2"; return 127 ;;
  esac
}

# ── Unchanged-world gate ──────────────────────────────────────────────────────
# Linear goes through the `linear` CLI only. Its key is in the keychain, which the
# read-only Codex sandbox can't read — so snapshot the queue here and hand over the file.
LINEAR_SNAPSHOT="$RUN_DIR/linear-snapshot.json"
# Label issues filed without a repo/* label when their text names exactly one repo
# (jnelken-linear skill). Before the snapshot, so they're plannable this run and their
# label change moves the fingerprint. Resolved via SKILL_DIR so tests never reach Linear.
JLIN_PY="$(dirname "$SKILL_DIR")/jnelken-linear/jlin.py"
if [ -f "$JLIN_PY" ] && [ -z "$BATCH_PID" ]; then
  echo "=== repo-label inference ===" >> "$LOG"
  python3 "$JLIN_PY" infer --apply >> "$LOG" 2>&1 || echo "(repo-label inference failed — non-fatal)" >> "$LOG"
fi
# Fold duplicate pending directives onto one per repo before the snapshot, so the planner never
# sees a repo refused for having two (lib/directive_slot.py). Dirty-tree directives are left alone.
DIRECTIVE_SLOT_PY="$ROOT/lib/directive_slot.py"
if [ -f "$DIRECTIVE_SLOT_PY" ] && [ -z "$BATCH_PID" ]; then
  echo "=== directive slot merge ===" >> "$LOG"
  python3 -I "$DIRECTIVE_SLOT_PY" merge --apply >> "$LOG" 2>&1 || echo "(directive merge failed — non-fatal)" >> "$LOG"
fi
FINGERPRINT="$RUN_DIR/fingerprint.json"
VERDICT_CHANGES="$RUN_DIR/verdict-changes.json"
if [ -n "$TARGET_REPO" ]; then
  python3 "$PARTIAL_TRIAGE_PY" expire --code-dir "$CODE_DIR" --repo "$TARGET_REPO" >> "$LOG" 2>&1 || true
else
  python3 "$PARTIAL_TRIAGE_PY" expire-all --code-dir "$CODE_DIR" >> "$LOG" 2>&1 || true
fi
if [ -n "$BATCH_SNAPSHOT" ]; then
  cp "$BATCH_SNAPSHOT" "$LINEAR_SNAPSHOT" || exit 1
else
  python3 "$LINEAR_SNAP_PY" --out "$LINEAR_SNAPSHOT" >> "$LOG" 2>&1
fi
# The sandbox can't reach GitHub either, so production deploy state is snapshotted here too.
DEPLOY_SNAPSHOT="$RUN_DIR/deploy-snapshot.json"
deploy_scope=()
[ -n "$TARGET_REPO" ] && deploy_scope=(--repo "$TARGET_REPO")
python3 "$DEPLOY_SNAP_PY" --code-dir "$CODE_DIR" --out "$DEPLOY_SNAPSHOT" "${deploy_scope[@]}" >> "$LOG" 2>&1 \
  || echo "(deploy snapshot failed — non-fatal)" >> "$LOG"
# A daily batch plans one repo per planner: its verdict depends on that repo (and the issues labeled
# for it or for none) alone, so another repo's commit or ticket edit leaves it valid.
fp_scope=()
[ -n "$TARGET_REPO" ] && fp_scope=(--repo "$TARGET_REPO")
python3 "$VERDICT_PY" fingerprint --snapshot "$LINEAR_SNAPSHOT" --deploys "$DEPLOY_SNAPSHOT" --out "$FINGERPRINT" "${fp_scope[@]}" >> "$LOG" 2>&1
# Batch runs plan once a day and carry a no-work verdict for 72h (ORCHESTRATOR.md, *A carried no-work
# verdict exists*); a lone tick keeps 24h.
verdict_max_age=24
[ -n "$BATCH_PID" ] && verdict_max_age=72
# A pending plan always runs: it is work, not a verdict. In a target-scoped run only this repo's
# plans count (pending-plan-R.json and pending-plan-R.tN.json, not a repo that merely starts with R).
if [ -n "$TARGET_REPO" ]; then
  pending_plans=("$PENDING_DIR/pending-plan-$TARGET_REPO.json"(N) "$PENDING_DIR/pending-plan-$TARGET_REPO".t[0-9]*.json(N))
else
  pending_plans=("$PENDING_DIR"/pending-plan*.json(N))
fi
# The last run found no work and its bookkeeping landed. If no repo, issue, allowlist or skill
# doc has moved since, this run would re-derive the same verdict — skip planning and worker both.
if [ ${#pending_plans} -eq 0 ] && [ -z "${ADVANCE_ROADMAP_SELECTED_TICKETS:-}" ] \
     && python3 "$VERDICT_PY" check --file "$LAST_VERDICT" --max-age-hours "$verdict_max_age" \
     --fingerprint "$FINGERPRINT" --changes "$VERDICT_CHANGES" --root "$ROOT" > "$RUN_DIR/verdict-check.txt" 2>&1; then
  echo "=== advance-roadmap $STAMP: skipping — $(cat "$RUN_DIR/verdict-check.txt") ===" >> "$LOG"
  record skipped-unchanged "$(cat "$RUN_DIR/verdict-check.txt")"
  ln -sf "$LOG" "$LOGDIR/latest.log"
  regen_dashboard
  exit 0
fi

link_started=1
{
  echo "=== advance-roadmap run $STAMP ($(date)) ==="
  [ "$CHAIN_LINK" -gt 1 ] && echo "(chain link $CHAIN_LINK, started $(date -r "$CHAIN_START" '+%H:%M:%S'))"
  cat "$RUN_DIR/verdict-check.txt" 2>/dev/null
  echo "orchestrator=$ORCH  workers=${WORKERS:-none}  cwd=$CODE_DIR"
  cd "$CODE_DIR" || { echo "FATAL: cannot cd to $CODE_DIR"; exit 1; }
  [ -f "$CONDUCTOR_DIR/ORCHESTRATOR.md" ] || { echo "FATAL: missing ORCHESTRATOR.md"; exit 1; }
  [ -f "$SKILL_DIR/SAFETY.md" ] || { echo "FATAL: missing SAFETY.md"; exit 1; }

  ORCH_PROMPT="Read and follow $CONDUCTOR_DIR/ORCHESTRATOR.md and $SKILL_DIR/SAFETY.md exactly.

This is an unattended scheduled ORCHESTRATOR run (stamp=$STAMP). You are READ-ONLY.
Emit one \`\`\`ORCHESTRATOR_RESULT_JSON fence per ORCHESTRATOR.md. Do not implement.

providers-usage.json (consume only): $ROOT/providers-usage.json"
  if [ -n "$LANE" ]; then
    ORCH_PROMPT="$ORCH_PROMPT

This is lane $LANE of a parallel window (ORCHESTRATOR.md, *Parallel lanes*).
Busy repos — other lanes are working in them right now; skip them entirely: ${BUSY_REPOS:-none}
In-flight run stamps — still running, never interrupted: ${INFLIGHT_STAMPS:-none}"
  fi
  if [ -n "${ADVANCE_ROADMAP_SELECTED_TICKETS:-}" ]; then
    ORCH_PROMPT="$ORCH_PROMPT

The scheduler selected these Linear tickets before selecting this repository, in priority order: ${ADVANCE_ROADMAP_SELECTED_TICKETS}. Assess them in order against the current snapshot and current review availability; do not carry forward an earlier no-work assessment without checking it. Select only an actionable ticket from this list; if none is actionable, return blocked_no_item."
  fi
  if [ -n "$TARGET_REPO" ]; then
    ORCH_PROMPT="$ORCH_PROMPT

This is a finite daily batch. Your ONLY repository is $TARGET_REPO. You are THREAD $THREAD of at most ${ADVANCE_ROADMAP_THREADS_PER_REPO:-2} in it (ORCHESTRATOR.md, *Threads*).
Select at most ONE existing actionable ticket/roadmap item for your thread.
For a dispatch, list in touchpoints every file, directory or glob the item will change, and put
anything you expect to overlap with a sibling thread in conflict_notes (ORCHESTRATOR.md, JSON protocol).
Do not choose another repo, invent roadmap features, reconcile another repo's prior run,
or include another repo's archives, blockers, directives, or bookkeeping.
Other batch planners own every other repo. Keep considered and summary scoped to $TARGET_REPO."
    if [ "$THREAD" -le 1 ]; then
      ORCH_PROMPT="$ORCH_PROMPT
If no feature item is actionable, return blocked_no_item (Step 2d): there is no code-health fallback.
Later threads of this repo are planned after yours and approved against it, so plan yours as if alone."
    else
      ORCH_PROMPT="$ORCH_PROMPT
Earlier threads of $TARGET_REPO already hold the items in $PEER_PLANS (read it). Never pick one of
those items or anything that needs their branch. Pick the next-ranked eligible item whose
touchpoints are as disjoint from theirs as you can make them; if the only candidates collide, say
so in conflict_notes rather than hiding it, and the plan approver will decide.
You own NO bookkeeping: no archives, no blockers, no Linear comments,
no directive. If no second independent item exists, return blocked_no_item with the summary
\"no second thread\" and nothing else."
    fi
  fi

  if [ ! -f "$PROBE_FLAG" ]; then
    echo "(one-time Dispatch probe armed — flag absent: $PROBE_FLAG)"
    ORCH_PROMPT="$ORCH_PROMPT

If a PushNotification probe would have been useful, set a note in summary; the worker may attempt it. Do not call PushNotification yourself."
  fi

  result="$(mktemp "${TMPDIR:-/tmp}/advance-roadmap-result.XXXXXX")"
  req="$(mktemp "${TMPDIR:-/tmp}/advance-roadmap-req.XXXXXX")"
  # A plan whose worker died last run is handed straight to a worker — no second planning pass.
  # Oldest first; another lane's repo is not ours to resume. A plan that can't be reused is
  # dead (too old, retried out, repo unsafe) — drop it, as a fresh plan would have replaced it.
  reused=0
  held_pending=0
  # Only a repo's first thread resumes a saved plan; a later thread always plans fresh.
  for f in "$PENDING_DIR"/pending-plan*.json(N.Om); do
    [ "$THREAD" -gt 1 ] && break
    prepo="$(jq -r '.orchestrator.repo // empty' "$f" 2>/dev/null)"
    [ -n "$TARGET_REPO" ] && [ "$prepo" != "$TARGET_REPO" ] && continue
    [ -n "${ADVANCE_ROADMAP_DECISION_PLAN_PATH:-}" ] && [ "$f" != "$ADVANCE_ROADMAP_DECISION_PLAN_PATH" ] && continue
    if [ -n "${ADVANCE_ROADMAP_DECISION_TICKET:-}" ] && \
       [ "$(jq -r '.orchestrator.linear_id // empty' "$f" 2>/dev/null)" != "$ADVANCE_ROADMAP_DECISION_TICKET" ]; then
      continue
    fi
    [[ " $BUSY_REPOS " == *" $prepo "* ]] && continue
    python3 "$PLAN_PY" --file "$f" reuse --out "$result"
    reuse_rc=$?
    if [ "$reuse_rc" -eq 0 ]; then
      PENDING_PLAN="$f"; reused=1; break
    elif [ "$reuse_rc" -eq 2 ]; then
      held_pending=1
      continue
    fi
    # Preserve the rejected source for diagnosis rather than silently dropping its history.
    mv "$f" "$f.rejected-$STAMP"
  done
  if [ "$reused" -eq 0 ] && [ "$held_pending" -eq 1 ]; then
    record skipped-backoff "saved assignments are held or completed; no fresh planning"
    exit 0
  fi
  if [ "$reused" -eq 1 ]; then
    orch_rc=0
    ORCH=pending-plan  # the run record shows no planning pass ran
  else
    if [ "${ADVANCE_ROADMAP_DECISION_RESUME_ONLY:-0}" = '1' ]; then
      record skipped-backoff "saved decision assignment is unavailable; no new planning"
      exit 0
    fi
    if [ "${ADVANCE_ROADMAP_CONTINUATION_ONLY:-0}" = "1" ]; then
      record skipped-backoff "fresh Linear snapshot unavailable; no new planning"
      exit 0
    fi
    orch_out="$RUN_DIR/orchestrator-stdout.txt"  # kept, so a killed planning pass leaves a trace
    # The fingerprint above keeps the full snapshot; a target-scoped planner reads its repo's slice.
    PLANNER_SNAPSHOT="$LINEAR_SNAPSHOT"
    if [ -n "$TARGET_REPO" ] && python3 "$SCOPE_PY" --snapshot "$LINEAR_SNAPSHOT" --repo "$TARGET_REPO" \
         --out "$RUN_DIR/linear-snapshot-planner.json" >> "$LOG" 2>&1; then
      PLANNER_SNAPSHOT="$RUN_DIR/linear-snapshot-planner.json"
    fi
    ORCH_PROMPT="$ORCH_PROMPT

Linear snapshot (read this; never call Linear yourself): $PLANNER_SNAPSHOT
Production deploy snapshot (read this; never call GitHub yourself): $DEPLOY_SNAPSHOT"
    if [ -s "$VERDICT_CHANGES" ] && [ -z "${ADVANCE_ROADMAP_SELECTED_TICKETS:-}" ]; then
      ORCH_PROMPT="$ORCH_PROMPT
Previous no-work verdict and what changed since (carry unchanged verdicts forward): $VERDICT_CHANGES"
    fi
    if [ -n "$PARTIAL_TRIAGE_FILE" ] && [ -s "$PARTIAL_TRIAGE_FILE" ]; then
      partial_prompt="$(python3 "$PARTIAL_TRIAGE_PY" prompt --file "$PARTIAL_TRIAGE_FILE" 2>/dev/null || true)"
      [ -n "$partial_prompt" ] && ORCH_PROMPT="$ORCH_PROMPT
$partial_prompt"
    fi
    # The planner was picked before the snapshots; another lane may have gated it since.
    python3 "$USAGE_PY" --root "$ROOT" gate --role orchestrator --provider "$ORCH" >/dev/null 2>&1
    if [ $? -eq 3 ]; then
      alt=""
      for p in ${=$(python3 "$USAGE_PY" --root "$ROOT" pick-orchestrators 2>/dev/null | tr -d '\r')}; do
        [ "$p" = "$ORCH" ] || { alt="$p"; break; }
      done
      if [ -z "$alt" ]; then
        echo "=== advance-roadmap $STAMP: skipping — planner $ORCH went over its gate before launch, no other is under its gate ==="
        ORCH=""
        save_quota_gates
        record skipped-quota "no orchestrator available at launch"
        ln -sf "$LOG" "$LOGDIR/latest.log"
        regen_dashboard
        exit 0
      fi
      echo "(planner $ORCH went over its gate before launch — using $alt)"
      ORCH="$alt"
    fi
    orch_rc=0
    tried=""
    planner_hit=""   # the last planner's recorded limit hit, when it stopped on one
    had_json=0
    while :; do
      tried="$tried $ORCH"
      orch_rc=0
      planner_hit=""   # only the planner that answers last decides quota vs invalid output
      # Per-attempt artifacts: a prior Claude/Cursor .json must not be passed to the next
      # planner's live-limit (Codex writes no .json; stale is_error would gate the wrong provider).
      rm -f "$orch_out.last" "$orch_out.json" "$orch_out.session" "$orch_out.fence"
      ACTIVE_ORCH_OUT="$orch_out"
      ACTIVE_ORCH_PROVIDER="$ORCH"
      ACTIVE_PLANNER_STARTED="$(date +%s)"
      ACTIVE_ATTEMPT_CAPTURED=0
      PLANNER_ACTIVE=1
      run_orchestrator "$ORCH" "$orch_out" "$ORCH_PROMPT" || orch_rc=$?
      PLANNER_ACTIVE=0
      cat "$orch_out" 2>/dev/null
      echo ""
      echo "=== orchestrator provider=$ORCH exit=$orch_rc ==="
      # The plan comes only from the planner's final answer. The transcript echoes the prompt and
      # ORCHESTRATOR.md, whose example fences are valid plans; no final answer means no plan.
      if [ -s "$orch_out.last" ] && extract_json_fence ORCHESTRATOR_RESULT_JSON "$orch_out.last" "$result"; then
        had_json=1; break
      fi
      # A turn after the fence (a sign-off, a closing remark) pushes it out of the final answer. The
      # session transcript still has the assistant message that carried it: take the newest one, never
      # the prompt echo, which is a user entry.
      if [ "$ORCH" = claude ] && [ -s "$orch_out.json" ] \
         && ! python3 "$USAGE_PY" is-error --result-json "$orch_out.json" \
         && python3 "$FENCE_PY" --result-json "$orch_out.json" --label ORCHESTRATOR_RESULT_JSON --out "$orch_out.fence" \
         && extract_json_fence ORCHESTRATOR_RESULT_JSON "$orch_out.fence" "$result"; then
        echo "(plan recovered from the planner's transcript: its final answer held no fence)"
        had_json=1; break
      fi
      # Live-limit rule: a banner counts only when this planner produced no final answer
      # (successful triage dumps skill text that mentions "session limit" historically).
      # Claude JSON with is_error:true is a live limit even on exit 0 (result lands in .last).
      live_json=()
      [ -f "$orch_out.json" ] && live_json=(--result-json "$orch_out.json")
      if ! text="$(python3 "$USAGE_PY" live-limit --transcript-file "$orch_out" --exit "$orch_rc" \
          --final-file "$orch_out.last" "${live_json[@]}" 2>/dev/null)" || [ -z "$text" ]; then
        planner_hit=""
        capture_partial_attempt error "$orch_out" "$ORCH" "$ACTIVE_PLANNER_STARTED"
        break
      fi
      planner_hit="$RUN_DIR/orchestrator-limit-$ORCH.json"
      python3 "$USAGE_PY" parse-limit --provider "$ORCH" --text "$text" --scope orchestrator \
        > "$planner_hit" 2>/dev/null \
        || python3 -c 'import json, sys; print(json.dumps({"provider": sys.argv[1], "exact_cli_text": sys.argv[2]}))' \
             "$ORCH" "$text" > "$planner_hit"
      python3 "$USAGE_PY" --root "$ROOT" record-limit --provider "$ORCH" --text "$text" --scope orchestrator \
        || true
      capture_partial_attempt quota-paused "$orch_out" "$ORCH" "$ACTIVE_PLANNER_STARTED"
      # The planner that just hit its limit is gated now; try the next one still under its gate.
      alt=""
      for p in ${=$(python3 "$USAGE_PY" --root "$ROOT" pick-orchestrators 2>/dev/null | tr -d '\r')}; do
        [[ " $tried " == *" $p "* ]] || { alt="$p"; break; }
      done
      [ -n "$alt" ] || { echo "(orchestrator $ORCH hit its limit — no other planner is under its gate)"; break; }
      echo "(orchestrator $ORCH hit its limit — failing over to $alt)"
      ORCH="$alt"
    done

    invalid=""
    if [ "$had_json" -eq 1 ]; then
      invalid="$(python3 -c '
import json, sys
r = json.load(open(sys.argv[1]))
ok = isinstance(r, dict) and r.get("action") in ("dispatch_worker", "resume_worker", "blocked_no_item", "nothing_qualified")
ok or print("ORCHESTRATOR_RESULT_JSON has no valid action: %r" % (r.get("action") if isinstance(r, dict) else type(r).__name__))
sys.exit(0 if ok else 1)' "$result")" || had_json=0
    fi

    if [ "$had_json" -eq 1 ] && [ -n "$PARTIAL_TRIAGE_FILE" ] && [ -f "$PARTIAL_TRIAGE_FILE" ]; then
      rm -f "$PARTIAL_TRIAGE_FILE"
      PARTIAL_TRIAGE_CONSUMED=1
    fi

    if [ "$had_json" -eq 0 ]; then
      # No plan: nothing may act on this run — no worker, no batch-ready, no pending plan, no
      # verdict. A limit banner is a quota pause (provider and reset kept); anything else is an error.
      planner_failed=1
      echo "WARNING: the planner produced no usable ORCHESTRATOR_RESULT_JSON — nothing dispatched"
      partial_ended=error
      [ -n "$planner_hit" ] && partial_ended=quota-paused
      [ "$ACTIVE_ATTEMPT_CAPTURED" -eq 1 ] || capture_partial_attempt "$partial_ended" "$orch_out" "$ORCH" "$ACTIVE_PLANNER_STARTED"
      combine_partial_triage "$partial_ended"
      planner_quota=""
      if [ -n "$planner_hit" ]; then
        # Every planner in the role, with the limits the ones tried here hit and the gates of the rest.
        hits=()
        for p in ${=tried}; do
          [ -f "$RUN_DIR/orchestrator-limit-$p.json" ] && hits+=(--hit "$p=$RUN_DIR/orchestrator-limit-$p.json")
        done
        planner_quota="$RUN_DIR/planner-quota.json"
        planner_quota_record "$planner_quota" --primary "$ORCH" "${hits[@]}" || planner_quota=""
      fi
      python3 - "$orch_out" "$ORCH_RESULT" "$ORCH" "$tried" "$planner_hit" "$orch_rc" "$invalid" "$planner_quota" <<'PY'
import json, os, sys
out, dest, provider, tried, hit_path, rc, invalid, quota_path = sys.argv[1:9]
try:
    answered = os.path.getsize(out + ".last") > 0
except OSError:
    answered = False
hit, quota = {}, {}
try:
    hit = json.load(open(hit_path)) if hit_path else {}
except (OSError, ValueError):
    pass
try:
    quota = json.load(open(quota_path)) if quota_path else {}
except (OSError, ValueError):
    pass
r = {"action": None, "outcome_token": None, "repo": None, "item": None, "branch": None,
     "linear_id": None, "directive_ticket": None, "worker_brief": None,
     "archives": [], "blockers": [], "closeouts": [], "considered": []}
if hit_path:
    limits = quota.get("providers") or []
    if not limits:
        # No quota record at all: the limits this lane saved itself still name every planner it tried.
        for name in tried.split():
            try:
                h = json.load(open(os.path.join(os.path.dirname(hit_path), f"orchestrator-limit-{name}.json")))
            except (OSError, ValueError):
                continue
            if isinstance(h, dict):
                limits.append({"provider": name, "state": "limited", "cause": h.get("exact_cli_text"),
                               "reset_epoch": h.get("reset_epoch"), "reset_at": h.get("reset_at")})
    r["planner_error"] = {"kind": "quota", "provider": provider, "tried": tried.split(),
                          "limit_text": hit.get("exact_cli_text"), "reset_epoch": hit.get("reset_epoch"),
                          "reset_at": hit.get("reset_at"), "limits": limits}
    r["summary"] = (f"Planner {provider} hit its usage limit"
                    + (f" (resets {hit['reset_at']})" if hit.get("reset_at") else "")
                    + "; no other planner was under its gate, so nothing was dispatched.")
else:
    cause = invalid or ("the planner CLI was not found" if rc == "127"
                        else "missing ORCHESTRATOR_RESULT_JSON" if answered else "no final answer")
    try:
        tail = open(out, encoding="utf-8", errors="replace").read()[-2000:]
    except OSError:
        tail = ""
    r["planner_error"] = {"kind": "invalid_output", "provider": provider, "tried": tried.split(),
                          "exit": int(rc) if rc.lstrip("-").isdigit() else None, "cause": cause}
    r["parse_error"] = cause
    r["summary"] = f"Planner {provider} returned no usable plan ({cause}); nothing was dispatched.\n{tail}".strip()
json.dump(r, open(dest, "w"), indent=2)
open(dest, "a").write("\n")
PY
      final_rc=0
      [ -n "$planner_hit" ] || { final_rc=$orch_rc; [ "$final_rc" -ne 0 ] || final_rc=1; }
      rm -f "$result" "$req"
      echo "=== advance-roadmap exit=$final_rc finished $(date) (planner failed) ==="
    fi

  fi
} >> "$LOG" 2>&1
[ "$planner_failed" -eq 1 ] || {
  # The repo name becomes a path and a lock: it must be a top-level repo directory, and in lane
  # mode one no other lane holds. Anything else is turned into a no-dispatch decision.
  # Hold a kernel lock on the repo for the rest of this run (released when run.sh exits), so
  # even a supervisor that crashed and lost track can't put two lanes on one repo.
  pick="$(jq -r 'select(.action=="dispatch_worker" or .action=="resume_worker") | .repo // empty' "$result" 2>/dev/null)"
  if [[ "$pick" =~ '^[A-Za-z0-9][A-Za-z0-9._-]*$' ]] && { [ -z "$TARGET_REPO" ] || [ "$pick" = "$TARGET_REPO" ]; }; then
    # One lock per repo and thread: two lanes on the same thread of a repo are still a bug, but a
    # repo's threads are meant to run side by side.
    repo_lock="$ROOT/repo-locks/$pick.lock"; [ "$THREAD" -gt 1 ] && repo_lock="$ROOT/repo-locks/$pick.t$THREAD.lock"
    mkdir -p "$ROOT/repo-locks"; : >> "$repo_lock"
    zsystem flock -t 0 -e -f REPO_LOCK_FD "$repo_lock" 2>/dev/null \
      || BUSY_REPOS="$BUSY_REPOS $pick"
  fi
  ORCH_RESULT="$ORCH_RESULT" python3 - "$result" "$CODE_DIR" "$BUSY_REPOS" "$TARGET_REPO" "$THREAD" "$ROOT" <<'PY'
import json, os, re, sys
path, code, busy = sys.argv[1], sys.argv[2], sys.argv[3].split()
target, thread = sys.argv[4], int(sys.argv[5])
r = json.load(open(path))
repo = r.get("repo")
if thread > 1:
    # Bookkeeping belongs to a repo's first thread.
    r["blockers"], r["archives"], r["closeouts"] = [], [], []
    if r.get("action") == "resume_worker":
        r.update(action="blocked_no_item", outcome_token="blocked-no-item", repo=None, item=None,
                 branch=None, linear_id=None, directive_ticket=None, worker_brief=None,
                 summary="no second thread")
        json.dump(r, open(path, "w"), indent=2)
if target:
    # A target-scoped planner cannot authorize bookkeeping in another repo either.
    r["blockers"] = [b for b in r.get("blockers", []) if b.get("repo") == target]
    r["closeouts"] = [c for c in r.get("closeouts", []) if c.get("repo") == target]
    r["archives"] = [a for a in r.get("archives", [])
                     if a.startswith(target + "/") and ".." not in a.split("/")]
    if r.get("action") not in ("dispatch_worker", "resume_worker") and repo not in (None, target):
        r.update(repo=None, item=None, branch=None, linear_id=None, directive_ticket=None,
                 worker_brief=None, archives=[], blockers=[], closeouts=[], considered=[],
                 summary=f"Planner returned bookkeeping outside assigned repo {target}; ignored")
if r.get("action") in ("dispatch_worker", "resume_worker"):
    why = None
    if r.get("work_kind", "feature") != "feature":
        # The code-health fallback is retired: a run with nothing actionable reports that and stops.
        why = f"orchestrator asked for a {r.get('work_kind')!r} pass, which advance-roadmap no longer runs"
    elif not repo or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", repo) or not os.path.isdir(os.path.join(code, repo)):
        why = f"orchestrator named an invalid repo {repo!r}"
    elif os.environ.get('ADVANCE_ROADMAP_SELECTED_TICKETS') and r.get('linear_id') not in os.environ['ADVANCE_ROADMAP_SELECTED_TICKETS'].split():
        why = 'orchestrator did not select an eligible ticket from the scheduler list'
    elif repo in busy:
        why = f"orchestrator picked {repo}, which another lane holds"
    elif target and repo != target:
        why = f"orchestrator picked {repo}, outside its assigned repo {target}"
    decision_ticket = os.environ.get('ADVANCE_ROADMAP_DECISION_TICKET', '')
    if not why and decision_ticket:
        if not re.fullmatch(r'DEV-\d+', decision_ticket) or r.get('linear_id') != decision_ticket:
            why = 'decision ticket does not match the worker assignment'
        else:
            expected = os.environ.get('ADVANCE_ROADMAP_DECISION_REQUIREMENTS', '')
            if expected:
                try:
                    sys.path.insert(0, os.path.join(sys.argv[6], 'lib'))
                    import workqueue
                    if workqueue.requirements_fingerprint(r) != expected:
                        why = 'saved decision assignment changed since selection'
                except (ImportError, ValueError, TypeError):
                    why = 'could not verify saved decision assignment'
        if not why:
            # A reused plan predates the answer. Tell the exact assigned worker to
            # read the freshly verified directive before resuming its saved phase.
            r['directive_ticket'] = decision_ticket
            # Keep worker_brief unchanged: it authenticates the saved session.
            r['decision_instruction'] = (f"Before continuing, read and follow the pending owner "
                                         f"directive on {decision_ticket}; consume it using the "
                                         "normal directive workflow.")
    if why:
        # Every actionable field goes too: no worker may touch another lane's repo.
        # A refused dispatch is a failed check, not a finding that the repo has no work:
        # its own outcome keeps it out of no-work counts and the carried verdict.
        r.update(action="blocked_no_item", outcome_token="dispatch-rejected", repo=None, item=None,
                 branch=None, linear_id=None, directive_ticket=None, worker_brief=None,
                 archives=[], blockers=[], closeouts=[],
                 summary=(r.get("summary") or "") + f"\n({why} — not dispatched)")
        json.dump(r, open(path, "w"), indent=2)
        open(os.path.join(os.path.dirname(os.environ["ORCH_RESULT"]), "dispatch-rejected"), "w").write(why)
        print(f"WARNING: {why} — not dispatched")
if target:
    json.dump(r, open(path, "w"), indent=2)
PY
  echo "(orchestrator result)"
  cat "$result"
  cp "$result" "$ORCH_RESULT"
  if [ "$reused" -eq 0 ]; then
    plan_repo="$(jq -r '.repo // empty' "$result" 2>/dev/null)"
    if [ -n "$plan_repo" ]; then
      PENDING_PLAN="$PENDING_DIR/pending-plan-$plan_repo.json"
      [ "$THREAD" -gt 1 ] && PENDING_PLAN="$PENDING_DIR/pending-plan-$plan_repo.t$THREAD.json"
      if ! python3 "$PLAN_PY" --file "$PENDING_PLAN" save --result "$result" --stamp "$STAMP"; then
        record aborted "could not durably save assignment; no worker launched"
        exit 1
      fi
    fi
  fi

  # A no-work result with nothing to post (no archives, closeouts, directive, or blocker the previous
  # verdict doesn't already hold) needs no bookkeeping worker. Write the Step 8 ledger row here, in
  # WORKER.md's format, so the next run's "did the previous run finish?" lookup sees it, and let the
  # verdict save below carry the result. It skips the batch barrier too: it waits on no worker.
  if [ "$reused" -eq 0 ] && [ "$THREAD" -le 1 ] \
     && python3 "$VERDICT_PY" noop-check --file "$LAST_VERDICT" --orch-result "$ORCH_RESULT" >> "$LOG" 2>&1 \
     && python3 "$MEMORY_PY" append-ledger --repo "${TARGET_REPO:-none}" --stamp "$STAMP" \
          --outcome "$(jq -r '.outcome_token // "blocked-no-item"' "$ORCH_RESULT")" \
          --detail "no-op: verdict carried, no bookkeeping worker" >> "$LOG" 2>&1; then
    : > "$RUN_DIR/bookkeeping-skipped"
    echo "(no-op no-work result: nothing to post, bookkeeping worker skipped)"
  fi

  if [ -n "$BATCH_PID" ] && [ ! -f "$RUN_DIR/bookkeeping-skipped" ]; then
    # Persist the plan before announcing readiness. No implementation/bookkeeping model runs
    # until every planner finishes and the controller releases this slot in the finite batch.
    touch "$RUN_DIR/batch-ready"
    while [ ! -f "$RUN_DIR/batch-release" ]; do
      if [ -f "$RUN_DIR/batch-cancel" ]; then
        # A later thread's plan was judged against today's siblings; tomorrow it is planned afresh
        # (the plan may duplicate what thread 1 just shipped), so don't leave it to be replayed.
        [ "$THREAD" -gt 1 ] && [ -n "$PENDING_PLAN" ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" clear
        [ "$reused" -eq 1 ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" refund
        # A no-work result is a finished verdict, not a plan to replay: keep it, marked as having had
        # no bookkeeping, so tomorrow's run is skipped-unchanged or re-posts its blockers instead of
        # re-triaging a repo that was already triaged. Fingerprint as planned (no worker changed anything).
        if [ "$THREAD" -le 1 ] && [ "$reused" -eq 0 ] \
           && [[ "$(jq -r '.action // empty' "$ORCH_RESULT" 2>/dev/null)" == (blocked_no_item|nothing_qualified) ]]; then
          partial_triage_flags=()
          [ "$PARTIAL_TRIAGE_CONSUMED" -eq 1 ] && partial_triage_flags=(--partial-triage-consumed)
          python3 "$VERDICT_PY" save --file "$LAST_VERDICT" --fingerprint "$FINGERPRINT" \
            --repo "$TARGET_REPO" "${partial_triage_flags[@]}" \
            --orch-result "$ORCH_RESULT" --worker-result "$WORKER_RESULT" --stamp "$STAMP" \
            --bookkeeping-pending >> "$LOG" 2>&1 || true
        fi
        record skipped-quota "daily batch deferred before worker launch; pending plan retained"
        exit 0
      fi
      if ! kill -0 "$BATCH_PID" 2>/dev/null; then
        [ "$THREAD" -gt 1 ] && [ -n "$PENDING_PLAN" ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" clear
        [ "$reused" -eq 1 ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" refund
        record aborted "daily batch controller exited before worker launch; pending plan retained"
        exit 0
      fi
      sleep "${ADVANCE_ROADMAP_BATCH_POLL_S:-1}"
    done
    # The first plan may have waited for slower planners: route on the current pool state.
    WORKERS="$(python3 "$USAGE_PY" --root "$ROOT" pick-worker-chain 2>/dev/null | tr -d '\r' || true)"
    # Release reserves one worker. Try that provider first; keep the eligible chain for
    # auth/missing failover. worker.sh still stops at a live limit so it cannot spend an
    # unleased fallback.
    if [ -n "${ADVANCE_ROADMAP_BUDGET_PLANNER:-}" ]; then
      reserved="$(jq -r '.worker // empty' "$RUN_DIR/batch-budget.json")"
      export ADVANCE_ROADMAP_BUDGET_WORKER="$reserved"
      export ADVANCE_ROADMAP_BUDGET_REVIEWERS="$(jq -r '.reviewers | join(" ")' "$RUN_DIR/batch-budget.json")"
      export ADVANCE_ROADMAP_BUDGET_REVIEW_STRATEGY="$(jq -r '.review_strategy // empty' "$RUN_DIR/batch-budget.json")"
      export ADVANCE_ROADMAP_BUDGET_REVIEW_FALLBACK_REASON="$(jq -r '.review_fallback_reason // empty' "$RUN_DIR/batch-budget.json")"
      export ADVANCE_ROADMAP_INCREMENTAL_PHASE="$(jq -r '.phase // empty' "$RUN_DIR/batch-budget.json")"
      export ADVANCE_ROADMAP_JOB_OVERRIDE="$(jq -r 'if .job_override == true then "1" else "0" end' "$RUN_DIR/batch-budget.json")"
      if [ -z "$reserved" ]; then
        record skipped-quota "batch release has no worker reservation"; exit 0
      fi
      WORKERS="$(python3 -c 'import sys
reserved, chain = sys.argv[1], sys.argv[2].split()
print(" ".join([reserved] + [p for p in chain if p != reserved]))' "$reserved" "$WORKERS")"
    fi
  fi

  action="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("action",""))' "$result")"
  # A later thread owns no bookkeeping, so "nothing for me" ends here without a worker.
  if [ "$THREAD" -gt 1 ] && [ "$action" != "dispatch_worker" ] && [ ! -f "$RUN_DIR/dispatch-rejected" ]; then
    print -r -- "thread $THREAD found no second independent item" > "$RUN_DIR/dispatch-rejected"
  fi
  case "$action" in
    dispatch_worker|resume_worker)
      python3 - "$result" "$req" "$STAMP" "$RUN_DIR" <<'PY'
import json, os, sys
r = json.load(open(sys.argv[1]))
note = None
try:
    note = json.load(open(os.path.join(sys.argv[4], "batch-approval.json")))
except (OSError, ValueError):
    pass
if note and note.get("siblings"):
    lines = [f"## Plan approval — thread {note.get('thread')} of {note.get('repo')}",
             f"Ruling: {note.get('verdict')}" + (f" (after {note['after']} merged)" if note.get("after") else "")
             + (f" — {note['reason']}" if note.get("reason") else ""),
             "Sibling threads in this repo today (each is a separate branch and workspace):"]
    for sib in note["siblings"]:
        lines.append(f"- thread {sib.get('thread')}: {sib.get('item')} on {sib.get('branch')}; "
                     f"touches {', '.join(sib.get('touchpoints') or []) or 'unspecified'}")
    if note.get("acknowledged_conflicts"):
        lines.append("Conflicts acknowledged in advance:")
        for c in note["acknowledged_conflicts"]:
            lines.append(f"- {c.get('area')}: {c.get('handling') or 'handle at merge'}")
    if note.get("standing_conflicts"):
        lines.append("Overlap every thread of a repo has:")
        for c in note["standing_conflicts"]:
            lines.append(f"- {c.get('area')}: {c.get('handling')}")
    lines.append("WORKER.md *Threads* applies: merge origin/main into your branch before your PR merges, "
                 "never overwrite a sibling's roadmap or doc edit, and judge only your own merge commit's deploy.")
    r["worker_brief"] = ((r.get("worker_brief") or "").rstrip() + "\n\n" + "\n".join(lines)).strip()
req = {
  "mode": "implement" if r.get("action") == "dispatch_worker" else "resume",
  "stamp": sys.argv[3],
  "orchestrator": r,
}
json.dump(req, open(sys.argv[2], "w"), indent=2)
open(sys.argv[2], "a").write("\n")
PY
      ;;
    *)
      python3 - "$result" "$req" "$STAMP" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
req = {"mode": "bookkeeping", "stamp": sys.argv[3], "orchestrator": r}
json.dump(req, open(sys.argv[2], "w"), indent=2)
open(sys.argv[2], "a").write("\n")
PY
      ;;
  esac

  cp "$req" "$RUN_DIR/worker-request.json"; req="$RUN_DIR/worker-request.json"
  # Implement and resume passes stop at ready-for-qa and wait for the gate (WORKER.md Step 6b).
  if [ "$QA_MODE" != off ] && [[ "$action" == (dispatch_worker|resume_worker) ]]; then
    jq '. + {qa_gate: true}' "$req" > "$req.tmp" && mv "$req.tmp" "$req"
  fi
  if [[ "$action" == (dispatch_worker|resume_worker) ]] && [ -f "$ROOT/lib/workqueue.py" ]; then
    if ! python3 "$ROOT/lib/workqueue.py" --root "$ROOT" checkpoint --request-file "$req" --phase implementing; then
      record aborted "checkpoint storage failed; assignment retained and no worker launched"
      exit 1
    fi
  fi
  worker_rc=0
  chmod +x "$WORKER_SH" 2>/dev/null || true
  if [ -z "${WORKERS:-}" ] && [ "$action" = "dispatch_worker" -o "$action" = "resume_worker" ]; then
    echo "WARNING: no workers available — cannot implement; recording via bookkeeping if possible"
    python3 - "$result" "$req" "$STAMP" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
r["summary"] = (r.get("summary") or "") + "\n(no workers available this tick)"
req = {"mode": "bookkeeping", "stamp": sys.argv[3], "orchestrator": r}
json.dump(req, open(sys.argv[2], "w"), indent=2)
open(sys.argv[2], "a").write("\n")
PY
  fi

  superset_skip=""; claim_skip=""
  if [ -f "$RUN_DIR/dispatch-rejected" ]; then
    # A refused dispatch is a no-op: no worker, nothing written to any repo or ticket.
    echo "(dispatch refused: $(cat "$RUN_DIR/dispatch-rejected") — no worker)"
    print -r -- '{"used":"none","exit":0,"fatal":null}' > "$WORKER_STATUS"
    jq -n --arg s "$(cat "$RUN_DIR/dispatch-rejected")" '{outcome:"bookkeeping",provider:"cursor",summary:$s}' > "$WORKER_RESULT"
  elif [ -f "$RUN_DIR/bookkeeping-skipped" ]; then
    print -r -- '{"used":"none","exit":0,"fatal":null}' > "$WORKER_STATUS"
    jq -n '{outcome:"bookkeeping",provider:"none",summary:"No assignment; no bookkeeping worker ran"}' > "$WORKER_RESULT"
  elif [ "$SUPERSET_MODE" = "1" ] && [ -n "${WORKERS:-}" ] && [ "$action" = "dispatch_worker" -o "$action" = "resume_worker" ]; then
    # Keep the request where the workspace terminal can read it after this block's cleanup.
    run_worker_in_workspace "$req" || true
  else
    "$WORKER_SH" --stamp "$STAMP" --request-file "$req" --providers "${WORKERS:-}" \
      --result-file "$WORKER_RESULT" --status-file "$WORKER_STATUS" || worker_rc=$?
    # The QA gate and finalize pass (a no-op unless this request is gated and the worker reported ready-for-qa).
    "$QA_HANDOFF" --stamp "$STAMP" --request-file "$req" --result-file "$WORKER_RESULT" \
      --status-file "$WORKER_STATUS" --providers "${WORKERS:-}" --run-dir "$RUN_DIR" \
      --root "$ROOT" --code-dir "$CODE_DIR" >> "$LOG" 2>&1 || worker_rc=$?
  fi
  if [ -n "$superset_skip" ]; then
    # No worker ran: keep the pending plan for the next run, give back a reused plan's
    # attempt (nothing was tried), and save no verdict.
    echo "=== worker not launched: $superset_skip ==="
    [ "$reused" -eq 1 ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" refund
    # A fresh plan made for a worker that never launched stays for the next run to reuse.
    final_rc=0
    echo "=== advance-roadmap exit=0 finished $(date) (skipped: $superset_skip) ==="
  else
  echo "=== worker exit=$worker_rc ==="
  [ -n "$PENDING_PLAN" ] && python3 "$PLAN_PY" --file "$PENDING_PLAN" settle --worker-result "$WORKER_RESULT" --worker-rc "$worker_rc"
  # Keep the planner's view of the world. The post-worker snapshot is used only to settle
  # this run's own bookkeeping changes; unrelated changes must reopen triage next time.
  POST_SNAPSHOT="$RUN_DIR/linear-snapshot-post.json"
  POST_FINGERPRINT="$RUN_DIR/fingerprint-post.json"
  if [ -f "$RUN_DIR/bookkeeping-skipped" ]; then
    POST_FINGERPRINT="$FINGERPRINT"  # no worker ran: nothing moved since the fingerprint was taken
  else
    python3 "$LINEAR_SNAP_PY" --out "$POST_SNAPSHOT" >> "$LOG" 2>&1
    # Same inputs as the check-time fingerprint (deploys, repo scope), or `check` sees them all as changed.
    python3 "$VERDICT_PY" fingerprint --snapshot "$POST_SNAPSHOT" --deploys "$DEPLOY_SNAPSHOT" --out "$POST_FINGERPRINT" "${fp_scope[@]}" >> "$LOG" 2>&1
  fi
  # A no-work verdict reached while other lanes hold repos only covers the rest, so it isn't
  # one the next run may carry forward.
  if [ -z "$BUSY_REPOS" ] || [ -n "$TARGET_REPO" ]; then
    # Daily batches use a distinct verdict file for each target repo.
    partial_triage_flags=()
    [ "$PARTIAL_TRIAGE_CONSUMED" -eq 1 ] && partial_triage_flags=(--partial-triage-consumed)
    [ -f "$RUN_DIR/bookkeeping-deferred" ] && partial_triage_flags+=(--bookkeeping-pending)
    python3 "$VERDICT_PY" save --file "$LAST_VERDICT" --fingerprint "$FINGERPRINT" \
      --post-fingerprint "$POST_FINGERPRINT" --repo "$TARGET_REPO" \
      "${partial_triage_flags[@]}" \
      --orch-result "$ORCH_RESULT" --worker-result "$WORKER_RESULT" --stamp "$STAMP"
  fi

  [ -f "$PROBE_FLAG" ] || { touch "$PROBE_FLAG"; echo "(Dispatch probe flag set)"; }

  final_rc=0
  [ "$orch_rc" -eq 0 ] || final_rc=$orch_rc
  [ "$worker_rc" -eq 0 ] || final_rc=$worker_rc
  echo "=== advance-roadmap exit=$final_rc finished $(date) ==="
  fi
  rm -f "$result"
  [ "$req" = "$RUN_DIR/worker-request.json" ] || rm -f "$req"
} >> "$LOG" 2>&1
# zsh runs a redirected { } in this shell, so final_rc is still set here.
if [ -n "${claim_skip:-}" ]; then
  record skipped-claimed "$superset_skip"
elif [ -n "${superset_skip:-}" ]; then
  record skipped-superset "$superset_skip"
else
  record ran "" "${final_rc:-1}"
fi

ln -sf "$LOG" "$LOGDIR/latest.log"
regen_dashboard

# ── Slack summary ─────────────────────────────────────────────────────────────
# Daily batches post after the last thread stops. Continuous runs post from the exit handler.
if [ -n "$BATCH_PID" ]; then
  echo "=== slack: summary handled by scheduler mode ===" >> "$LOG"
else
  post_run_summary
fi

# ── Failure alert ─────────────────────────────────────────────────────────────
# A routine summary line saying "error" went unnoticed for 4.5 days (Sep 20–24).
# Consecutive failures get a louder, separate message plus a local notification.
alert="$(python3 "$RECORD_PY" --root "$ROOT" alert 2>>"$LOG" || true)"
# Lanes finishing together would each raise the same alert: send each distinct one once.
[ -n "$alert" ] && : >> "$ROOT/alert.lock"
if [ -n "$alert" ] && zsystem flock -t 30 -f ALERT_FD "$ROOT/alert.lock" 2>/dev/null; then
  if [ "$(cat "$ROOT/last-alert.txt" 2>/dev/null)" = "$alert" ]; then
    alert=""
  else
    print -r -- "$alert" > "$ROOT/last-alert.txt"
  fi
  zsystem flock -u "$ALERT_FD"
fi
if [ -n "$alert" ]; then
  echo "=== alert: $alert ===" >> "$LOG"
  [ "${ADVANCE_ROADMAP_NOTIFY:-1}" = "1" ] && osascript -e "display notification $(jq -rn --arg t "$alert" '$t|@json') with title \"advance-roadmap\" sound name \"Basso\"" >/dev/null 2>&1 || true
  post_slack post_failure_alert.mjs
fi

# Queue this link's cleanup before a chain re-exec can skip the EXIT trap.
followup_item_done

# ── Chain ─────────────────────────────────────────────────────────────────────
# Only a clean feature ship continues: blocked, failed, red deploys and quota
# skips all mean the next link would likely hit the same wall. The next link re-picks providers and re-plans from scratch, exactly like a fresh tick.
last_outcome="$(python3 -c 'import json,sys; r=json.loads(open(sys.argv[1]).readlines()[-1]); print(r.get("outcome",""), r.get("work_kind") or "feature")' "$ROOT/runs.jsonl" 2>/dev/null || true)"
elapsed=$(( $(date +%s) - CHAIN_START ))
if [ "$last_outcome" = "shipped feature" ] && ! in_window; then
  echo "=== chain: past the sprint window — not chaining ===" >> "$LOG"
elif [ "$last_outcome" = "shipped feature" ] && [ "$elapsed" -lt $(( CHAIN_MINUTES * 60 )) ]; then
  echo "=== chain: shipped at $(( elapsed / 60 ))m of ${CHAIN_MINUTES}m — starting link $(( CHAIN_LINK + 1 )) ===" >> "$LOG"
  cleanup_workspaces
  trap - EXIT
  rm -rf "$LOCK"
  export ADVANCE_ROADMAP_CHAIN_START="$CHAIN_START" ADVANCE_ROADMAP_CHAIN_LINK=$(( CHAIN_LINK + 1 ))
  export ADVANCE_ROADMAP_CHAIN_STAMPS="$CHAIN_STAMPS" ADVANCE_ROADMAP_CHAIN_ORIGIN="$CHAIN_ORIGIN"
  sleep 1  # stamps are per-second; the next link must not reuse this one's
  exec /bin/zsh "${0:A}"
fi
# The chain stops here: the EXIT trap queues its tooling pass (followup_chain_end).

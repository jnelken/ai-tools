#!/usr/bin/env zsh
# Tests lib/review_log.sh: a failed-over worker attempt drops only the rounds it wrote, so a
# finalize pass (qa-handoff.sh re-running worker.sh on the build pass's run dir) keeps the build
# pass's review as merge evidence. Also checks worker.sh wires the snapshot before any attempt.
set -u

TEST_DIR="${0:A:h:h}"
. "$TEST_DIR/lib/review_log.sh"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/advance-roadmap-review-log-test.XXXXXX")"
trap 'rm -rf "$TMP_ROOT"' EXIT INT TERM

failures=0
check() {
  local name="$1" expected="$2" actual="$3"
  if [ "$expected" = "$actual" ]; then
    echo "ok   $name"
  else
    echo "FAIL $name: expected '$expected', got '$actual'"
    failures=$(( failures + 1 ))
  fi
}

# 1. Finalize pass: the build pass left two review lines and a round file. The first attempt
# fails over. Its rounds go; the build pass's stay.
D="$TMP_ROOT/finalize"; mkdir -p "$D"
printf '%s\n' '{"round":1,"worker":"codex","verdict":"clean"}' '{"round":2,"worker":"codex","verdict":"clean"}' > "$D/reviews.jsonl"
mkdir -p "$D/reviews-rounds"; print -r -- '{"round":1}' > "$D/reviews-rounds/r1.json"
review_log_snapshot "$D/reviews.jsonl" "$D/reviews-start"
# failed-over attempt writes its own round and a third line
print -r -- '{"round":3,"worker":"claude","verdict":"findings"}' >> "$D/reviews.jsonl"
print -r -- '{"round":3}' > "$D/reviews-rounds/r3.json"
review_log_restore "$D/reviews.jsonl" "$D/reviews-start"
check "finalize failover keeps build log lines" "2" "$(wc -l < "$D/reviews.jsonl" | tr -d ' ')"
check "finalize failover drops the failed round line" "0" "$(grep -c '"round":3' "$D/reviews.jsonl")"
check "finalize failover keeps build round file" "yes" "$([ -f "$D/reviews-rounds/r1.json" ] && echo yes || echo no)"
check "finalize failover drops the failed round file" "no" "$([ -f "$D/reviews-rounds/r3.json" ] && echo yes || echo no)"

# 2. Fresh invocation with no prior log: a failover leaves no log and no rounds behind.
F="$TMP_ROOT/fresh"; mkdir -p "$F"
review_log_snapshot "$F/reviews.jsonl" "$F/reviews-start"
print -r -- '{"round":1,"worker":"codex"}' > "$F/reviews.jsonl"
mkdir -p "$F/reviews-rounds"; print -r -- '{"round":1}' > "$F/reviews-rounds/r1.json"
review_log_restore "$F/reviews.jsonl" "$F/reviews-start"
check "fresh failover removes the log" "no" "$([ -e "$F/reviews.jsonl" ] && echo yes || echo no)"
check "fresh failover removes the rounds dir" "no" "$([ -d "$F/reviews-rounds" ] && echo yes || echo no)"

# 3. A failed attempt that wrote nothing changes nothing.
E="$TMP_ROOT/silent"; mkdir -p "$E"
printf '%s\n' '{"round":1,"worker":"codex"}' > "$E/reviews.jsonl"
review_log_snapshot "$E/reviews.jsonl" "$E/reviews-start"
review_log_restore "$E/reviews.jsonl" "$E/reviews-start"
check "silent failover leaves the log alone" "1" "$(wc -l < "$E/reviews.jsonl" | tr -d ' ')"

# 4. The snapshot is a copy: writes after it don't change what restore brings back.
C="$TMP_ROOT/copy"; mkdir -p "$C"
printf '%s\n' '{"round":1}' > "$C/reviews.jsonl"
review_log_snapshot "$C/reviews.jsonl" "$C/reviews-start"
printf '%s\n' '{"round":2}' >> "$C/reviews.jsonl"
review_log_restore "$C/reviews.jsonl" "$C/reviews-start"
check "snapshot is independent of later writes" "1" "$(wc -l < "$C/reviews.jsonl" | tr -d ' ')"

# 5. worker.sh takes the snapshot before its attempt loop and restores only on failover.
W="$TEST_DIR/worker.sh"
snap_line="$(grep -n 'review_log_snapshot "\$REVIEW_LOG"' "$W" | head -1 | cut -d: -f1)"
attempt_line="$(grep -n 'worker try provider=' "$W" | head -1 | cut -d: -f1)"
check "worker.sh snapshots before the first attempt" "yes" "$([ "${snap_line:-0}" -gt 0 ] && [ "${snap_line:-0}" -lt "${attempt_line:-0}" ] && echo yes || echo no)"
check "worker.sh restores only on failover (attempts > 1)" "yes" "$(grep -q 'if \[ "\$attempts" -gt 1 \]; then' "$W" && grep -q 'review_log_restore "\$REVIEW_LOG" "\$REVIEW_SNAP"' "$W" && echo yes || echo no)"

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "all review-log checks passed"

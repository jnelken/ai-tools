# review_log.sh — snapshot and restore the Step 5b review evidence for worker.sh.
#
# A finalize pass (qa-handoff.sh) re-runs worker.sh on the build pass's run dir, so the build
# pass's review log and its rounds must survive into the merge. Only rounds written by an attempt
# that failed over are dropped. Sourced by worker.sh and tests/test-review-log.sh; zsh only.
#
#   review_log_snapshot LOG SNAP   copy LOG and LOG's -rounds dir into SNAP (at invocation start)
#   review_log_restore  LOG SNAP   put back exactly what the snapshot saw, removing anything newer

review_log_snapshot() {
  local log="$1" snap="$2"
  rm -rf "$snap"
  mkdir -p "$snap"
  if [ -f "$log" ]; then cp "$log" "$snap/log"; fi
  if [ -d "${log:r}-rounds" ]; then cp -R "${log:r}-rounds" "$snap/rounds"; fi
  return 0
}

review_log_restore() {
  local log="$1" snap="$2"
  rm -rf "${log:r}-rounds"
  rm -f "$log"
  if [ -f "$snap/log" ]; then cp "$snap/log" "$log"; fi
  if [ -d "$snap/rounds" ]; then cp -R "$snap/rounds" "${log:r}-rounds"; fi
  return 0
}

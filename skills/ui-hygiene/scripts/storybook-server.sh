#!/usr/bin/env bash
# storybook-server: start, check and stop a Storybook for ui-hygiene without
# hand-written process management. Run it from the worktree whose stories you
# want to measure.
#
#   storybook-server.sh start   --port P [--wait S] [--max-life S]
#   storybook-server.sh stories --port P <story-id> ...
#   storybook-server.sh stop    --port P
#   storybook-server.sh status  --port P
#
# start   Starts `storybook dev` on port P in its own process group and waits
#         (at most --wait seconds, default 360) until index.json and iframe.html
#         answer. It refuses with exit 3 when something else already answers
#         on P: another worktree's Storybook, or one this helper did not start.
#         When this worktree's own Storybook is already up, it reuses it.
#         A watchdog stops the server after --max-life seconds (default 2700),
#         so a caller that dies or stalls cannot leave it running for hours.
#         The first output line is `storybook-server: started ...`,
#         `storybook-server: reusing ...` or, when an earlier start of this
#         worktree's server is still booting, `storybook-server: waiting ...`
#         (it never launches a second one). Run it with a shell timeout above
#         --wait, or pass a smaller --wait.
# stories Exits 4 and names every story id missing from the index, so a bad id
#         fails loudly instead of measuring Storybook's "No Preview" page.
# stop    Stops the process group this helper started for this worktree on P
#         and waits until the port closes. Never touches a server it did not
#         start, or one started from another worktree.
#
# Why: an agent that stops Storybook with an inline `lsof`/`kill` loop (zsh
# `${(f)...}` flags in particular) can trip Claude Code's safety prompt. A
# background agent cannot answer it, so it waits forever with no output
# (2026-12-17: 54 minutes). One fixed script avoids that.
#
# Every network call is bounded (curl --max-time). Exit codes: 0 ok, 2 failed
# to start or stop, 3 port held by a server this helper does not own,
# 4 story ids missing, 64 usage.
# Env: UI_HYGIENE_STORYBOOK_CMD overrides the server command (it runs under
# `sh -c` with STORYBOOK_PORT set); UI_HYGIENE_STATE_DIR moves the pidfiles.
# Bash 3.2 compatible.

set -u

usage() { echo "Usage: storybook-server.sh {start|stories|stop|status} --port P [--wait S] [--max-life S] [story-id ...]" >&2; exit 64; }

[ $# -gt 0 ] || usage
CMD="$1"; shift
PORT=""; WAIT=360; MAX_LIFE=2700; IDS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:?--port needs a value}"; shift 2 ;;
    --wait) WAIT="${2:?--wait needs a value}"; shift 2 ;;
    --max-life) MAX_LIFE="${2:?--max-life needs a value}"; shift 2 ;;
    -*) usage ;;
    *) IDS+=("$1"); shift ;;
  esac
done
case "$PORT" in ''|*[!0-9]*) usage ;; esac

STATE_DIR="${UI_HYGIENE_STATE_DIR:-${TMPDIR:-/tmp}/ui-hygiene-storybook}"
PIDFILE="$STATE_DIR/$PORT.pid"
BASE="http://localhost:$PORT"
HERE_WT="$(pwd -P)"
mkdir -p "$STATE_DIR"

say() { echo "storybook-server: $*"; }
answers() { curl -sf --max-time 5 -o /dev/null "$BASE/index.json" 2>/dev/null; }
# The group exists once perl has run setpgrp; the leader pid exists from fork.
alive() { kill -0 -- "-$1" 2>/dev/null || kill -0 "$1" 2>/dev/null; }

# Pidfile lines: pgid, watchdog pid, worktree, log path.
read_pidfile() {
  PF_PGID=""; PF_WATCH=""; PF_WT=""; PF_LOG=""
  [ -f "$PIDFILE" ] || return 1
  { read -r PF_PGID; read -r PF_WATCH; read -r PF_WT; read -r PF_LOG; } <"$PIDFILE"
  [ -n "$PF_PGID" ]
}

owned_here() { read_pidfile && [ "$PF_WT" = "$HERE_WT" ] && alive "$PF_PGID"; }

kill_group() { # pgid
  kill -TERM -- "-$1" 2>/dev/null; kill -TERM "$1" 2>/dev/null
  i=0
  while alive "$1" && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
  alive "$1" && { kill -KILL -- "-$1" 2>/dev/null; kill -KILL "$1" 2>/dev/null; }
  return 0
}

cmd_stop() {
  if ! read_pidfile; then say "nothing started by this helper on port $PORT"; return 0; fi
  if [ "$PF_WT" != "$HERE_WT" ]; then
    say "port $PORT was started from $PF_WT, not $HERE_WT; not stopping it" >&2
    return 3
  fi
  [ -n "$PF_WATCH" ] && kill "$PF_WATCH" 2>/dev/null
  kill_group "$PF_PGID"
  i=0
  while answers && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
  rm -f "$PIDFILE"
  if answers; then say "port $PORT still answers after stopping group $PF_PGID" >&2; return 2; fi
  say "stopped group $PF_PGID; port $PORT closed"
}

cmd_status() {
  if owned_here; then say "running for this worktree on port $PORT (group $PF_PGID, log $PF_LOG)"
  elif read_pidfile && alive "$PF_PGID"; then say "port $PORT belongs to $PF_WT"
  elif answers; then say "port $PORT answers but this helper did not start it"
  else say "nothing on port $PORT"; fi
}

cmd_stories() {
  [ ${#IDS[@]} -gt 0 ] || usage
  index="$(curl -sf --max-time 10 "$BASE/index.json" 2>/dev/null)" || { say "no Storybook index on port $PORT" >&2; return 2; }
  missing="$(printf '%s' "$index" | python3 -I -c '
import json, sys
entries = json.load(sys.stdin).get("entries", {})
print(" ".join(i for i in sys.argv[1:] if i not in entries))' "${IDS[@]}")" || { say "could not parse index.json" >&2; return 2; }
  if [ -n "$missing" ]; then say "NOT IN THIS STORYBOOK: $missing" >&2; return 4; fi
  say "all ${#IDS[@]} story ids found"
}

wait_ready() { # pgid watchdog-pid log
  deadline=$((SECONDS + WAIT))
  while [ $SECONDS -lt $deadline ]; do
    if answers && curl -sf --max-time 10 -o /dev/null "$BASE/iframe.html" 2>/dev/null; then
      say "ready on $BASE after $((SECONDS))s"; return 0
    fi
    if ! alive "$1"; then
      say "Storybook exited before it was ready; last lines of $3:" >&2
      tail -n 15 "$3" >&2
      kill "$2" 2>/dev/null; kill_group "$1"; rm -f "$PIDFILE"; return 2
    fi
    sleep 1
  done
  say "not ready after ${WAIT}s; stopping it. Last lines of $3:" >&2
  tail -n 15 "$3" >&2
  cmd_stop >&2
  return 2
}

cmd_start() {
  if answers; then
    if owned_here; then say "reusing this worktree's Storybook on port $PORT (group $PF_PGID)"; return 0; fi
    say "port $PORT already serves a Storybook this helper did not start for $HERE_WT; pick another --port and never stop that one" >&2
    return 3
  fi
  if read_pidfile && alive "$PF_PGID"; then
    if [ "$PF_WT" != "$HERE_WT" ]; then
      say "port $PORT is still starting for $PF_WT; pick another --port" >&2; return 3
    fi
    # A start that was cut off (a shell timeout) left it booting: wait, never launch a second.
    say "waiting for this worktree's Storybook, already starting on port $PORT (group $PF_PGID)"
    wait_ready "$PF_PGID" "$PF_WATCH" "$PF_LOG"
    return $?
  fi
  rm -f "$PIDFILE"
  LOG="$STATE_DIR/$PORT.log"
  default="pnpm exec storybook dev -p \"\$STORYBOOK_PORT\" --ci --no-open"
  command -v mise >/dev/null 2>&1 && default="mise exec -- $default"
  # perl setpgrp gives the server its own process group, so stop reaches every
  # child (pnpm, node, esbuild) instead of orphaning the listener.
  STORYBOOK_PORT="$PORT" nohup perl -e 'setpgrp(0, 0); exec @ARGV' -- \
    sh -c "exec ${UI_HYGIENE_STORYBOOK_CMD:-$default}" >"$LOG" 2>&1 </dev/null &
  PGID=$!
  nohup perl -e 'setpgrp(0, 0); sleep $ARGV[0]; kill "TERM", -$ARGV[1]; sleep 5; kill "KILL", -$ARGV[1]; unlink $ARGV[2]' \
    "$MAX_LIFE" "$PGID" "$PIDFILE" >/dev/null 2>&1 </dev/null &
  WATCH=$!
  printf '%s\n%s\n%s\n%s\n' "$PGID" "$WATCH" "$HERE_WT" "$LOG" >"$PIDFILE"
  say "started group $PGID on port $PORT from $HERE_WT (log $LOG, stops itself after ${MAX_LIFE}s)"
  wait_ready "$PGID" "$WATCH" "$LOG"
}

case "$CMD" in
  start) cmd_start ;;
  stories) cmd_stories ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  *) usage ;;
esac

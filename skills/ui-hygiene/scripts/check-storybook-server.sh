#!/usr/bin/env bash
# check-storybook-server: prove storybook-server.sh starts, checks and stops a
# server without a browser or a real Storybook. A small Python server stands in
# for `storybook dev` and spawns a child, so stop must reach the whole group.
#   bash ~/.ai-tools/skills/ui-hygiene/scripts/check-storybook-server.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SB="$HERE/storybook-server.sh"
TMP="$(mktemp -d)"
export UI_HYGIENE_STATE_DIR="$TMP/state"
mkdir -p "$TMP/wt-a" "$TMP/wt-b"
fail=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }

free_port() {
  python3 -I -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()'
}
answers() { curl -sf --max-time 3 -o /dev/null "http://localhost:$1/index.json"; }

cat >"$TMP/fake.py" <<'PY'
import http.server, json, os, subprocess, sys, time
time.sleep(float(os.environ.get("FAKE_DELAY", "0")))
child = subprocess.Popen(["sleep", "600"])
open(os.environ["FAKE_CHILD_FILE"], "w").write(str(child.pid))
index = json.dumps({"v": 5, "entries": {"ui-button--default": {}, "ui-menu--open": {}}}).encode()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = index if self.path.startswith("/index.json") else b"<html></html>"
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["STORYBOOK_PORT"])), H).serve_forever()
PY
export FAKE_CHILD_FILE="$TMP/child.pid"
export UI_HYGIENE_STORYBOOK_CMD="python3 -I '$TMP/fake.py'"

P=$(free_port)
cd "$TMP/wt-a"
out=$("$SB" start --port "$P" --wait 30 2>&1); rc=$?
[ $rc -eq 0 ] && answers "$P" && printf '%s' "$out" | head -1 | grep -q '^storybook-server: started' \
  && ok "start: ready and says started" || bad "start: rc=$rc $out"
"$SB" start --port "$P" --wait 30 | head -1 | grep -q 'reusing' && ok "start again from same worktree reuses" || bad "start reuse"
"$SB" stories --port "$P" ui-button--default ui-menu--open >/dev/null && ok "stories: present ids pass" || bad "stories present"
out=$("$SB" stories --port "$P" ui-button--default ui-gone--renamed 2>&1); rc=$?
[ $rc -eq 4 ] && printf '%s' "$out" | grep -q 'ui-gone--renamed' && ok "stories: missing id exits 4 and is named" || bad "stories missing rc=$rc"
cd "$TMP/wt-b"
"$SB" start --port "$P" --wait 5 >/dev/null 2>&1; rc=$?
[ $rc -eq 3 ] && ok "start from another worktree on a busy port exits 3" || bad "foreign start rc=$rc"
"$SB" stop --port "$P" >/dev/null 2>&1; rc=$?
[ $rc -eq 3 ] && answers "$P" && ok "stop from another worktree refuses and leaves it running" || bad "foreign stop rc=$rc"
cd "$TMP/wt-a"
child=$(cat "$FAKE_CHILD_FILE")
"$SB" stop --port "$P" >/dev/null; rc=$?
[ $rc -eq 0 ] && ! answers "$P" && ok "stop: port closed" || bad "stop rc=$rc"
sleep 1
kill -0 "$child" 2>/dev/null && bad "stop: child $child survived" || ok "stop: child process of the server is gone too"

# A start cut off while Storybook boots (a shell timeout) must not launch a second one.
P5=$(free_port)
FAKE_DELAY=3 "$SB" start --port "$P5" --wait 30 >"$TMP/first.out" 2>&1 &
first=$!
sleep 1
out=$("$SB" start --port "$P5" --wait 30 2>&1); rc=$?
wait "$first"
n=$(pgrep -f "$TMP/fake.py" | wc -l | tr -d ' ')
[ $rc -eq 0 ] && printf '%s' "$out" | head -1 | grep -q 'waiting' && [ "$n" = 1 ] \
  && ok "second start while booting waits on the first, one server" || bad "booting start rc=$rc servers=$n $out"
"$SB" stop --port "$P5" >/dev/null 2>&1

# A server this helper did not start must never be stopped.
P2=$(free_port)
STORYBOOK_PORT=$P2 FAKE_CHILD_FILE="$TMP/foreign.pid" python3 -I "$TMP/fake.py" >/dev/null 2>&1 &
foreign=$!
disown "$foreign" 2>/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do answers "$P2" && break; sleep 0.5; done
"$SB" start --port "$P2" --wait 5 >/dev/null 2>&1; rc=$?
[ $rc -eq 3 ] && ok "start on a foreign server's port exits 3" || bad "foreign port rc=$rc"
"$SB" stop --port "$P2" >/dev/null 2>&1
answers "$P2" && ok "stop leaves a foreign server alone" || bad "foreign server was stopped"
kill "$foreign" "$(cat "$TMP/foreign.pid" 2>/dev/null)" 2>/dev/null

# Readiness is bounded: a server that never listens in time is stopped.
P3=$(free_port)
start=$SECONDS
FAKE_DELAY=60 "$SB" start --port "$P3" --wait 4 >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ $((SECONDS - start)) -lt 25 ] && ok "start gives up after --wait and exits 2" || bad "wait bound rc=$rc"
[ ! -f "$UI_HYGIENE_STATE_DIR/$P3.pid" ] && ok "timed-out start leaves no pidfile" || bad "pidfile left after timeout"

# The watchdog stops an abandoned server after --max-life.
P4=$(free_port)
"$SB" start --port "$P4" --wait 30 --max-life 5 >/dev/null 2>&1 || bad "max-life start"
child=$(cat "$FAKE_CHILD_FILE")
sleep 9
! answers "$P4" && ! kill -0 "$child" 2>/dev/null && ok "watchdog stops the server after --max-life" || bad "watchdog"
"$SB" stop --port "$P4" >/dev/null 2>&1

rm -rf "$TMP"
exit $fail

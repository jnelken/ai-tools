#!/bin/sh
# Tests for bin/sleep-guard against a stub pmset. Run: sh skills/agenton/tests/sleep-guard.test.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
guard="$here/../../../bin/sleep-guard"
tmp=$(mktemp -d)
trap 'kill $(cat "$tmp/state/watcher.pid" 2>/dev/null) 2>/dev/null; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/state"
echo 0 > "$tmp/flag"
cat > "$tmp/pmset" <<STUB
#!/bin/sh
if [ "\$1" = "-g" ]; then printf ' SleepDisabled\t\t%s\n' "\$(cat "$tmp/flag")"; exit 0; fi
[ "\$1 \$2" = "-a disablesleep" ] && echo "\$3" > "$tmp/flag"
STUB
chmod +x "$tmp/pmset"
export SLEEP_GUARD_STATE="$tmp/state" SLEEP_GUARD_PMSET="$tmp/pmset" SLEEP_GUARD_ALLOW_NONROOT=1 SLEEP_GUARD_POLL=1

fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$2', got '$3'"; fail=1; fi
}
flag() { cat "$tmp/flag"; }

# arm sets the flag, records a deadline, starts a watcher
SLEEP_GUARD_NOW=1000 "$guard" arm 2
check "arm sets flag" 1 "$(flag)"
check "arm records deadline" 1120 "$(cat "$tmp/state/deadline")"
kill -0 "$(cat "$tmp/state/watcher.pid")" 2>/dev/null; check "arm starts watcher" 0 $?

# off restores and clears state
"$guard" off
check "off clears flag" 0 "$(flag)"
[ ! -e "$tmp/state/deadline" ]; check "off removes deadline" 0 $?

# bad input
"$guard" arm abc 2>/dev/null; check "arm rejects non-integer" 1 $?
"$guard" arm 0 2>/dev/null; check "arm rejects zero" 1 $?

# watcher restores on its own once the deadline passes (real clock, 1s deadline)
unset SLEEP_GUARD_NOW
"$guard" arm 1
echo $(( $(date +%s) + 2 )) > "$tmp/state/deadline"
sleep 4
check "watcher restores at deadline" 0 "$(flag)"

# tick: live deadline is left alone
echo 1 > "$tmp/flag"; echo 5000 > "$tmp/state/deadline"
SLEEP_GUARD_NOW=4000 "$guard" tick
check "tick keeps flag before deadline" 1 "$(flag)"
# tick: expired deadline is cleared
SLEEP_GUARD_NOW=5001 "$guard" tick
check "tick clears expired deadline" 0 "$(flag)"
# tick: no deadline -> first sight records, 4h later clears
echo 1 > "$tmp/flag"; rm -f "$tmp/state/deadline" "$tmp/state/seen"
SLEEP_GUARD_NOW=10000 "$guard" tick
check "tick records first sight" 1 "$(flag)"
SLEEP_GUARD_NOW=$((10000 + 14399)) "$guard" tick
check "tick waits under 4h" 1 "$(flag)"
SLEEP_GUARD_NOW=$((10000 + 14400)) "$guard" tick
check "tick clears after 4h" 0 "$(flag)"
# tick: flag off wipes stale state
echo 5 > "$tmp/state/seen"; SLEEP_GUARD_NOW=1 "$guard" tick
[ ! -e "$tmp/state/seen" ]; check "tick wipes state when flag is off" 0 $?
env -u HOME -u DOTFILES -u SLEEP_GUARD_SPAWNWAIT_SRC "$guard" tick; check "tick works without HOME" 0 $?

exit $fail

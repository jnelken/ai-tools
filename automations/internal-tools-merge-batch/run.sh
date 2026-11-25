#!/bin/sh
# Stable entry point for enqueue, ticks, --dry-run, --now and --status.
if [ "$#" -eq 0 ] || [ -t 1 ]; then
  exec "$HOME/.ai-tools/bin/script-automation" internal-tools-merge-batch merge_batch.py "$@"
fi

# script-automation silences non-TTY output; CLI callers need output and the log.
# Keep this PATH line identical to script-automation's launchd setup.
export PATH="$HOME/superset/bin:$HOME/.superset/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
: "${USER:=$(id -un)}"
export USER

DIR=$(cd "$(dirname "$0")" && pwd) || exit 1
LOG_DIR="$HOME/.claude/automations/internal-tools-merge-batch/logs"
mkdir -p "$LOG_DIR" || exit 1
STATUS_FILE=$(mktemp) || exit 1
trap 'rm -f "$STATUS_FILE"' 0
{
  python3 -I "$DIR/merge_batch.py" "$@"
  echo "$?" >"$STATUS_FILE"
} 2>&1 | tee -a "$LOG_DIR/merge_batch.log"
STATUS=$(cat "$STATUS_FILE")
exit "${STATUS:-1}"

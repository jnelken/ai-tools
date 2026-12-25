#!/usr/bin/env bash
# Install advance-roadmap's systemd user timer on a Linux personal machine (OMEN's WSL). ADR 0012.
#
#   automations/advance-roadmap/systemd/install-linux.sh [--host NAME] [--dry-run]
#
# Resolves the CLIs on this machine, writes ~/.config/advance-roadmap/env, installs the
# service and timer into ~/.config/systemd/user, and enables the timer. Re-run after a CLI moves.
# Claims are always on here: a second scheduler without them would collide with JMIV.
set -euo pipefail

HOST_NAME="OMEN"; DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST_NAME="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

[ "$(uname -s)" = Linux ] || { echo "install-linux.sh is for Linux; JMIV uses the launchd plist." >&2; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/.claude/automations/advance-roadmap"
CONF="$HOME/.config/advance-roadmap"
UNITS="$HOME/.config/systemd/user"

resolve() {  # resolve NAME [CANDIDATE...]: first executable candidate, else the one on PATH
  local name="$1"; shift
  local c; for c in "$@"; do [ -x "$c" ] && { echo "$c"; return; }; done
  command -v "$name" 2>/dev/null || true
}
CLAUDE_BIN="$(resolve claude "$HOME/.local/bin/claude")"
CODEX_BIN="$(resolve codex)"
AGENT_BIN="$(resolve cursor-agent "$HOME/.local/bin/cursor-agent")"
[ -n "$AGENT_BIN" ] || AGENT_BIN="$(resolve agent "$HOME/.local/bin/agent")"
SUPERSET_BIN="$(resolve superset "$HOME/superset/bin/superset")"
# The batch's Linear snapshot shells out to `linear`. A Windows install seen through /mnt/c is not on the
# service PATH and is not a WSL binary, so only a Linux-native one counts.
LINEAR_BIN="$(resolve linear "$HOME/.local/bin/linear" "$HOME/.npm-global/bin/linear")"
case "$LINEAR_BIN" in /mnt/*) echo "note: $LINEAR_BIN is a Windows install; install the linear CLI inside WSL" >&2; LINEAR_BIN="" ;; esac
CODE_DIR="${PERSONAL_CODE_DIR:-$HOME/code}"

missing=()
for tool in zsh python3 jq git gh node; do command -v "$tool" >/dev/null 2>&1 || missing+=("$tool"); done
[ -n "$CLAUDE_BIN" ] || missing+=(claude)
[ -n "$CODEX_BIN" ] || missing+=(codex)
[ -n "$AGENT_BIN" ] || missing+=(cursor-agent)
[ -n "$SUPERSET_BIN" ] || missing+=(superset)
[ -n "$LINEAR_BIN" ] || missing+=("linear (Linux-native CLI; the batch's Linear snapshot needs it)")
[ -d "$CODE_DIR" ] || missing+=("$CODE_DIR (personal repos)")
[ -e "$ROOT/daily_batch.py" ] || missing+=("$ROOT (run ~/.ai-tools/install.sh first)")
[ -d "$CODE_DIR/slackagent" ] || echo "note: no $CODE_DIR/slackagent checkout; Slack summaries will stay in local logs"

tz="$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo unknown)"
[ "$tz" = "America/New_York" ] || echo "warning: this machine's time zone is $tz; the timer fires at 10:30 and 15:30 local time"

extra_path=""
for d in "$(dirname "${CLAUDE_BIN:-/usr/local/bin/x}")" "$(dirname "$(command -v node || echo /usr/local/bin/x)")" \
         "$(dirname "${CODEX_BIN:-/usr/local/bin/x}")" "$(dirname "${AGENT_BIN:-/usr/local/bin/x}")" \
         "$(dirname "${SUPERSET_BIN:-/usr/local/bin/x}")" "$(dirname "${LINEAR_BIN:-/usr/local/bin/x}")" /usr/local/bin "$HOME/.npm-global/bin"; do
  case ":$extra_path:" in *":$d:"*) ;; *) extra_path="${extra_path:+$extra_path:}$d" ;; esac
done

env_file="ADVANCE_ROADMAP_HOST=$HOST_NAME
ADVANCE_ROADMAP_CLAIMS=1
ADVANCE_ROADMAP_REPO_SYNC=1
ADVANCE_ROADMAP_ROOT=$ROOT
ADVANCE_ROADMAP_SKILL_DIR=$HOME/.claude/skills/advance-roadmap
ADVANCE_ROADMAP_CLAUDE_BIN=$CLAUDE_BIN
ADVANCE_ROADMAP_CODEX_BIN=$CODEX_BIN
ADVANCE_ROADMAP_AGENT_BIN=$AGENT_BIN
ADVANCE_ROADMAP_SUPERSET_BIN=$SUPERSET_BIN
ADVANCE_ROADMAP_EXTRA_PATH=$extra_path
PERSONAL_CODE_DIR=$CODE_DIR
PATH=/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin:$extra_path"

if [ "${#missing[@]}" -gt 0 ]; then
  echo "missing on this machine: ${missing[*]}" >&2
  [ "$DRY" = 1 ] || { echo "fix these, then re-run." >&2; exit 1; }
fi
if [ "$DRY" = 1 ]; then
  echo "--- would write $CONF/env:"; echo "$env_file"; exit 0
fi

mkdir -p "$CONF" "$UNITS" "$ROOT/logs"
# Keep lines this script doesn't manage (e.g. LINEAR_API_KEY added by hand), so a re-install
# doesn't drop a secret.
kept=""
if [ -r "$CONF/env" ]; then
  managed="$(printf '%s\n' "$env_file" | sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' | tr '\n' ' ')"
  while IFS= read -r line || [ -n "$line" ]; do
    key="${line%%=*}"
    case "$line" in ''|'#'*) continue ;; esac
    case " $managed " in *" $key "*) continue ;; esac
    kept="${kept}${line}
"
  done < "$CONF/env"
fi
( umask 077; { printf '%s\n' "$env_file"; printf '%s' "$kept"; } > "$CONF/env" )
chmod 600 "$CONF/env"
install -m 644 "$HERE/advance-roadmap.service" "$HERE/advance-roadmap.timer" "$UNITS/"
systemctl --user daemon-reload
systemctl --user enable --now advance-roadmap.timer
# Without lingering, user timers stop when the last WSL shell closes.
loginctl enable-linger "$USER" 2>/dev/null || echo "note: run 'sudo loginctl enable-linger $USER' so the timer runs with no shell open"
systemctl --user list-timers advance-roadmap.timer --no-pager

# Clone and set up the roadmap repos this machine lacks now, so the first batch finds them.
# The batch repeats this before every slot; failures are listed, not fatal.
echo "--- cloning missing roadmap repos into $CODE_DIR"
gh auth status >/dev/null 2>&1 || echo "warning: gh isn't signed in; run 'gh auth login' and 'gh auth setup-git' first"
ADVANCE_ROADMAP_ROOT="$ROOT" python3 "$ROOT/lib/repo_sync.py" --code-dir "$CODE_DIR" || \
  echo "some repos failed to clone or set up; see $ROOT/repo-sync.json"

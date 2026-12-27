#!/usr/bin/env bash
# Bootstrap ai-tools into ~/.claude/ and selected assets into Codex.
#
# Deploy model: the dev checkout (e.g. ~/code/ai-tools) is for development only. What's
# on origin/main is what actually gets deployed — identically on every
# machine and every cloud environment. This script maintains a DEPLOY CLONE
# at $AI_TOOLS_HOME (default ~/.ai-tools) that tracks origin/main, and
# symlinks ~/.claude/* into THAT clone, never into the dev checkout.
#
# Works three ways:
#   1. Piped, no checkout at all:
#        curl -fsSL https://raw.githubusercontent.com/jnelken/ai-tools/main/install.sh | bash
#   2. Run from the deploy clone itself (~/.ai-tools/install.sh).
#   3. Run from the dev checkout (e.g. ~/code/ai-tools/install.sh) — default
#      behavior is STILL the hosted install (update+link from AI_TOOLS_HOME).
#      Pass --dev to link from the checkout instead, for testing an unpushed
#      change; a plain run afterward flips the links back.
#
# GOTCHA: the symlink is on the SKILL/HOOK DIRECTORY or FILE itself, not
# individual files inside it (e.g. ~/.claude/skills/<name> -> the deploy
# clone's skills/<name>). Any rm/ln/cp against a path *inside* an installed
# skill (~/.claude/skills/<name>/foo) resolves straight through that symlink
# to the real file. Never `rm` + `ln -s` a file at such a path expecting to
# "add" a symlink — it deletes the real file and replaces it with a symlink
# pointing at its own path. If a per-file symlink is ever truly wanted,
# target the resolved source path directly, never the ~/.claude/... path.
#
# Bash 3.2 compatible (macOS default bash), Linux compatible, and runs under
# Git Bash on Windows (needs Developer Mode for symlinks — see README): no
# mapfile, no associative arrays, no ${var,,}, no GNU-only `realpath`/`readlink -f`.
set -euo pipefail

# ── defaults (all overridable from the environment) ──
AI_TOOLS_HOME="${AI_TOOLS_HOME:-$HOME/.ai-tools}"
AI_TOOLS_REPO="${AI_TOOLS_REPO:-https://github.com/jnelken/ai-tools.git}"
AI_TOOLS_REF="${AI_TOOLS_REF:-main}"
# Strip trailing slashes so link targets compare byte-for-byte on re-runs
# (link_one compares `readlink` output to $src as plain strings).
while [ "${AI_TOOLS_HOME%/}" != "$AI_TOOLS_HOME" ] && [ "$AI_TOOLS_HOME" != "/" ]; do
  AI_TOOLS_HOME="${AI_TOOLS_HOME%/}"
done

# Windows (Git Bash / MSYS): plain `ln -s` silently COPIES instead of linking.
# nativestrict makes it create real NTFS symlinks, or fail loudly if the OS
# won't allow them (Developer Mode off and not elevated).
IS_WINDOWS=0
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    IS_WINDOWS=1
    export MSYS=winsymlinks:nativestrict
    ;;
esac

CLAUDE_DIR="$HOME/.claude"
SETTINGS="$CLAUDE_DIR/settings.json"
SETTINGS_BACKED_UP=0

# settings_target: the file settings.json writes must land in. If
# ~/.claude/settings.json is itself a symlink (e.g. into a dotfiles repo),
# write THROUGH it to the real file — a `jq > tmp && mv tmp settings.json`
# would otherwise replace the symlink with a detached real file and silently
# fork the config from its versioned source.
settings_target() {
  local p="$SETTINGS" t
  while [ -L "$p" ]; do
    t="$(readlink "$p")"
    case "$t" in /*) p="$t" ;; *) p="$(dirname "$p")/$t" ;; esac
  done
  printf '%s\n' "$p"
}

INSTALL_ARGS=("$@")
DEV_MODE=0
NO_UPDATE=0
QUIET=0

usage() {
  cat <<EOF
Usage: install.sh [--dev] [--no-update] [--quiet] [-h|--help]

Symlinks ai-tools content (skills, commands, agents, hooks, automations,
statusline) into ~/.claude/, sourced from a deploy clone that tracks
origin/main — never from an uncommitted dev checkout, unless --dev is given.
Also links the Codex bootstrap, selected skills, and native agent definitions.

Invocation modes:
  curl -fsSL https://raw.githubusercontent.com/jnelken/ai-tools/main/install.sh | bash
      Piped from GitHub, no local checkout needed. Clones/updates
      \$AI_TOOLS_HOME, then links from it.

  ~/.ai-tools/install.sh
      Run from the deploy clone itself. Same behavior as piped.

  <dev checkout>/install.sh   (e.g. ~/code/ai-tools/install.sh)
      Run from the dev checkout. Default behavior is STILL the hosted
      install (update + link from \$AI_TOOLS_HOME) — the dev checkout is
      NOT linked unless --dev is passed.

Flags:
  --dev         Link from THIS checkout instead of \$AI_TOOLS_HOME. Prints a
                loud warning — this is a temporary test mode. Run
                ./install.sh (no flags) afterward to flip back to the
                deployed copy. Errors out if used when piped (no checkout to
                link from).
  --no-update   Skip the git fetch/merge of \$AI_TOOLS_HOME; just (re)link
                from whatever is already there. Implied by --dev.
  --quiet       Only print changes and warnings — suppress "already linked"
                lines and section headers that have nothing to report.
  -h, --help    Show this help and exit.

Environment variables:
  AI_TOOLS_HOME   Deploy clone location (default: \$HOME/.ai-tools)
  AI_TOOLS_REPO   Git remote to clone/update from
                  (default: https://github.com/jnelken/ai-tools.git)
  AI_TOOLS_REF    Branch/ref to track (default: main)
  AI_TOOLS_DEV    Dev checkout named in guard messages (default: resolved —
                  this script's own checkout, else ~/code/ai-tools or
                  ~/Dropbox/code/ai-tools, whichever is an ai-tools clone)

Dev workflow: edit in the dev checkout, commit, push — that IS the deploy
step. Then run ~/.ai-tools/install.sh (or wait for the next session's
ai-tools-sync SessionStart hook) to pick it up on a given machine.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dev) DEV_MODE=1 ;;
    --no-update) NO_UPDATE=1 ;;
    --quiet) QUIET=1 ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
  shift
done

# ── resolve SCRIPT_DIR only if BASH_SOURCE[0] is a readable file ──
# (empty/unset when bash is reading a piped script from stdin)
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ] && [ -r "${BASH_SOURCE[0]}" ]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
fi

if [ "$DEV_MODE" -eq 1 ]; then
  if [ -z "$SCRIPT_DIR" ]; then
    echo "Error: --dev requires running install.sh from a checkout (e.g. ~/code/ai-tools/install.sh)." >&2
    echo "There is no checkout to link from when the script is piped via stdin." >&2
    exit 1
  fi
  SRC_ROOT="$SCRIPT_DIR"
  NO_UPDATE=1
  echo "⚠ --dev: linking ~/.claude/* from $SRC_ROOT (an uncommitted checkout may be live)."
  echo "  This is a temporary test mode. Run ./install.sh (no flags) to flip back to the deployed copy."
else
  SRC_ROOT="$AI_TOOLS_HOME"
fi

# link_one <src> <dest> <kind>
# Creates a symlink dest -> src, with safety:
#   - if dest is already the right symlink, no-op (quiet-suppressible)
#   - if dest is a different symlink, replace it
#   - if dest is a real file/dir, refuse + print manual override instructions
link_one() {
  local src=$1 dest=$2 kind=$3

  if [ -L "$dest" ]; then
    if [ "$(readlink "$dest")" = "$src" ]; then
      if [ "$QUIET" -eq 0 ]; then echo "  ✓ $(basename "$dest") (already linked)"; fi
      return
    fi
    echo "  ↻ $(basename "$dest") (replacing symlink)"
    rm "$dest"
  elif [ -e "$dest" ]; then
    echo "  ⚠ $(basename "$dest") — existing $kind, NOT symlinked."
    echo "     To replace with this repo's version:"
    echo "       rm -rf \"$dest\" && ln -s \"$src\" \"$dest\""
    return
  fi

  ln -s "$src" "$dest"
  echo "  → $(basename "$dest") linked"
}

# backup_settings_once: back up settings.json exactly once per run, before
# the first write to it — regardless of how many sections end up writing.
backup_settings_once() {
  if [ "$SETTINGS_BACKED_UP" -eq 0 ] && [ -f "$SETTINGS" ]; then
    local backup
    backup="$SETTINGS.backup-$(date +%Y%m%d-%H%M%S)"
    cp "$SETTINGS" "$backup"
    echo "  settings.json backup: $(basename "$backup")"
  fi
  SETTINGS_BACKED_UP=1
}

# run_section <header> <fn>
# Runs section function $fn. Under --quiet, buffers its output and only
# prints the header + content if the function actually produced output
# (link_one and section functions suppress purely-informational/no-op lines
# under QUIET, so a section with nothing to report stays fully silent).
run_section() {
  local header="$1" fn="$2"
  if [ "$QUIET" -eq 0 ]; then
    echo ""
    echo "$header"
    "$fn"
  else
    local tmp
    tmp="$(mktemp)"
    "$fn" > "$tmp" 2>&1
    if [ -s "$tmp" ]; then
      echo ""
      echo "$header"
      cat "$tmp"
    fi
    rm -f "$tmp"
  fi
}

# ensure_jq: jq is needed for every settings.json write (statusLine, the
# ai-tools-sync/deploy-guard wiring) and for the statusline itself. Try to install it, but
# NEVER let that abort the installer: package managers may need a sudo
# password nobody can type (cloud containers, `curl | bash` where stdin IS the
# script), so every attempt is non-interactive (sudo -n, stdin from /dev/null)
# and failure just falls through to a loud warning.
ensure_jq() {
  command -v jq >/dev/null 2>&1 && return 0
  echo "jq not found — attempting automatic install..."
  if   command -v brew    >/dev/null 2>&1; then brew install jq </dev/null || true
  elif command -v apt-get >/dev/null 2>&1; then { sudo -n apt-get update && sudo -n apt-get install -y jq; } </dev/null || true
  elif command -v dnf     >/dev/null 2>&1; then sudo -n dnf install -y jq </dev/null || true
  elif command -v yum     >/dev/null 2>&1; then sudo -n yum install -y jq </dev/null || true
  elif command -v pacman  >/dev/null 2>&1; then sudo -n pacman -S --noconfirm jq </dev/null || true
  elif command -v zypper  >/dev/null 2>&1; then sudo -n zypper install -y jq </dev/null || true
  elif command -v apk     >/dev/null 2>&1; then sudo -n apk add jq </dev/null || true
  elif command -v scoop   >/dev/null 2>&1; then scoop install jq </dev/null || true
  elif command -v winget  >/dev/null 2>&1; then winget install -e --id jqlang.jq --accept-source-agreements --accept-package-agreements </dev/null || true
  fi
  if command -v jq >/dev/null 2>&1; then
    echo "  jq installed."
    return 0
  fi
  echo "⚠ jq is NOT available. Symlinks will still be created, but every settings.json"
  echo "  write is skipped — including the ai-tools-sync SessionStart hook, so this"
  echo "  machine will NOT auto-update from origin until jq is installed and install.sh"
  echo "  is re-run. Install: https://jqlang.github.io/jq/download/"
  return 0
}

# ── deploy-clone guard ──────────────────────────────────────────────────────────
# The deploy clone is fast-forwarded from origin and is NOT where edits belong.
# Editing here is silently costly: update_ai_tools_home() skips the sync while the
# clone is dirty, so the machine quietly stops receiving updates and the work never
# reaches origin. These two markers make that mistake loud instead.
#   - .git/hooks/pre-commit  refuses `git commit` here (hooks are per-clone, unversioned)
# The agent-facing half lives in the repo's own CLAUDE.md, which is path-aware. It is NOT
# written here: CLAUDE.md is tracked, so writing it would leave the clone permanently dirty
# and trip the skip-update path above — the exact failure this guard exists to prevent.
#
# The dev checkout the guard points edits at lives in different places on
# different machines, so it is resolved rather than assumed: $AI_TOOLS_DEV, then
# this script's own checkout when it isn't the deploy clone, then the first
# common location holding an ai-tools clone. Unresolved, the messages say so
# instead of naming a path that doesn't exist.
is_ai_tools_checkout() {
  local dir="$1" url
  [ -e "$dir/.git" ] || return 1
  [ "$(cd "$dir" 2>/dev/null && pwd -P)" != "$(cd "$AI_TOOLS_HOME" 2>/dev/null && pwd -P)" ] || return 1
  url="$(git -C "$dir" remote get-url origin 2>/dev/null)" || return 1
  case "$url" in */ai-tools|*/ai-tools.git) return 0 ;; esac
  return 1
}

resolve_ai_tools_dev() {
  local candidate
  for candidate in "$SCRIPT_DIR" "$HOME/code/ai-tools" "$HOME/Dropbox/code/ai-tools"; do
    if [ -n "$candidate" ] && is_ai_tools_checkout "$candidate"; then
      (cd "$candidate" && pwd -P)
      return
    fi
  done
}

AI_TOOLS_DEV="${AI_TOOLS_DEV:-$(resolve_ai_tools_dev)}"
AI_TOOLS_DEV_HINT="${AI_TOOLS_DEV:-<your ai-tools dev checkout>}"

install_deploy_guard() {
  [ -d "$AI_TOOLS_HOME/.git" ] || return 0

  local hook="$AI_TOOLS_HOME/.git/hooks/pre-commit"
  mkdir -p "$AI_TOOLS_HOME/.git/hooks"
  cat > "$hook" <<HOOK
#!/bin/sh
# Installed by ai-tools install.sh — see install_deploy_guard().
cat >&2 <<'MSG'
✗ Refusing to commit: this is the ai-tools DEPLOY CLONE, not a dev checkout.

install.sh fast-forwards this clone from origin. A commit here never reaches
origin, and while the clone is dirty install.sh skips the update entirely — so
this machine silently stops syncing.
The working tree is read-only on purpose; edit the dev checkout instead.

Put the change in the dev checkout and push:

    cd "$AI_TOOLS_DEV_HINT"
    git add -p && git commit && git push
    $AI_TOOLS_HOME/install.sh        # pull it back down here

Already made the edits here? Move them across, don't retype them:

    git -C $AI_TOOLS_HOME diff > /tmp/ai-tools.diff
    git -C "$AI_TOOLS_DEV_HINT" apply /tmp/ai-tools.diff
    $AI_TOOLS_HOME/bin/ai-tools-clone-lock run -- git -C $AI_TOOLS_HOME checkout -- .

Untracked files won't be in that diff — copy those over by hand first.
MSG
exit 1
HOOK
  chmod +x "$hook"

}

# Older deploy clones do not have the helper yet and are still writable.
clone_lock() {
  if [ -x "$AI_TOOLS_HOME/bin/ai-tools-clone-lock" ]; then
    AI_TOOLS_HOME="$AI_TOOLS_HOME" "$AI_TOOLS_HOME/bin/ai-tools-clone-lock" "$@"
  elif [ "${1:-}" = run ] && [ "${2:-}" = -- ]; then
    shift 2
    "$@"
  fi
}

# A successful update can replace this script and helpers already parsed by Bash.
# Restart before linking so this invocation uses the deployed revision throughout.
# --no-update and the process-local marker independently prevent restart loops.
restart_updated_installer() {
  [ "${AI_TOOLS_INSTALL_RESTARTED:-0}" != 1 ] || return 0
  [ -r "$AI_TOOLS_HOME/install.sh" ] || return 0
  if [ "$QUIET" -eq 0 ]; then echo "Continuing with the updated installer."; fi
  export AI_TOOLS_HOME AI_TOOLS_INSTALL_RESTARTED=1
  # Bash 3.2 treats an empty array as unset under nounset.
  exec "$BASH" "$AI_TOOLS_HOME/install.sh" ${INSTALL_ARGS[@]+"${INSTALL_ARGS[@]}"} --no-update
}

# Diagnostics only: preserve the dirty-tree guard and never repair permissions implicitly.
explain_deploy_drift() {
  local mode_changes content_changes structural_changes untracked metadata changed_path operation
  mode_changes="$(git -C "$AI_TOOLS_HOME" diff --no-ext-diff --summary HEAD -- | sed -n '/^ mode change /p')"
  [ -n "$mode_changes" ] || return 0
  content_changes="$(git -C "$AI_TOOLS_HOME" diff --no-ext-diff --numstat HEAD -- | awk '$1 != "0" || $2 != "0" {print}')"
  structural_changes="$(git -C "$AI_TOOLS_HOME" diff --no-ext-diff --no-renames --name-only --diff-filter=ADRTUXB HEAD --)"
  untracked="$(git -C "$AI_TOOLS_HOME" ls-files --others --exclude-standard)"
  if [ -z "$content_changes" ] && [ -z "$structural_changes" ] && [ -z "$untracked" ]; then
    echo "  Detected mode-only deploy drift (executable bits; no content changes):"
  else
    echo "  Executable-bit changes are present alongside other edits:"
  fi
  printf '%s\n' "$mode_changes"
  echo "  Preserve tracked changes before any explicit repair:"
  echo '    deploy_patch=$(mktemp -t ai-tools-deploy.XXXXXX)'
  printf '    git -C %q diff --binary HEAD > "$deploy_patch"\n' "$AI_TOOLS_HOME"
  echo '    printf "Saved tracked changes to %s\n" "$deploy_patch"'
  echo "  This patch does not include untracked files; preserve those separately."
  echo "  Review the diff first. If these executable-bit changes are unintended,"
  echo "  restore only the tracked executable bits with the clone-lock helper:"
  while IFS= read -r -d '' metadata && IFS= read -r -d '' changed_path; do
    case "$metadata" in
      ':100644 100755 '*) operation=a-x ;;
      ':100755 100644 '*) operation=u+x ;;
      *) continue ;;
    esac
    printf '    %q run -- chmod %s %q\n' "$AI_TOOLS_HOME/bin/ai-tools-clone-lock" "$operation" "$AI_TOOLS_HOME/$changed_path"
  done < <(git -C "$AI_TOOLS_HOME" diff --no-ext-diff --no-renames --diff-filter=M --raw -z HEAD --)
  echo "  These commands change working-tree bits only; review staged changes separately with git diff --cached."
  echo "  Re-run install.sh after reviewing and repairing the drift. No edits were discarded."
}

# ── update step: sync $AI_TOOLS_HOME from origin (skipped w/ --no-update or --dev) ──
update_ai_tools_home() {
  if [ ! -e "$AI_TOOLS_HOME" ] || { [ -d "$AI_TOOLS_HOME" ] && [ -z "$(ls -A "$AI_TOOLS_HOME" 2>/dev/null)" ]; }; then
    echo "Cloning $AI_TOOLS_REPO ($AI_TOOLS_REF) into ${AI_TOOLS_HOME}..."
    git clone --branch "$AI_TOOLS_REF" "$AI_TOOLS_REPO" "$AI_TOOLS_HOME"
    install_deploy_guard
    clone_lock lock -q || echo "⚠ Could not lock $AI_TOOLS_HOME — continuing."
    restart_updated_installer
    return
  fi

  if [ -d "$AI_TOOLS_HOME/.git" ]; then
    install_deploy_guard
    if [ -n "$(git -C "$AI_TOOLS_HOME" status --porcelain 2>/dev/null)" ]; then
      echo "⚠ $AI_TOOLS_HOME (the deployed copy) has uncommitted edits — skipping update."
      echo "  Edits belong in $AI_TOOLS_DEV_HINT (commit + push there); this deploy clone is"
      echo "  managed by install.sh and gets overwritten on the next clean update."
      explain_deploy_drift
      return
    fi
    local before_rev after_rev
    before_rev="$(git -C "$AI_TOOLS_HOME" rev-parse HEAD 2>/dev/null || true)"
    if git -C "$AI_TOOLS_HOME" fetch -q origin "$AI_TOOLS_REF" \
      && clone_lock run -- git -C "$AI_TOOLS_HOME" merge --ff-only -q "origin/$AI_TOOLS_REF"; then
      after_rev="$(git -C "$AI_TOOLS_HOME" rev-parse HEAD 2>/dev/null || true)"
      if [ "$before_rev" != "$after_rev" ]; then
        echo "Updated $AI_TOOLS_HOME to latest $AI_TOOLS_REF."
        restart_updated_installer
      elif [ "$QUIET" -eq 0 ]; then
        echo "$AI_TOOLS_HOME already up to date with $AI_TOOLS_REF."
      fi
    else
      echo "⚠ Could not fast-forward $AI_TOOLS_HOME (fetch/merge failed) — continuing with what's there."
    fi
    return
  fi

  echo "Error: $AI_TOOLS_HOME exists, is non-empty, and is not a git repo." >&2
  echo "Refusing to touch it automatically. Move it aside and re-run, e.g.:" >&2
  echo "  mv \"$AI_TOOLS_HOME\" \"$AI_TOOLS_HOME.bak\"" >&2
  exit 1
}

# ── personal-only content ──
# These work across the personal repos, the personal Linear workspace (advance-roadmap
# and wrapup-repos commit and push there), or personal finance data (lunchmoney-hygiene
# audits Jake's Lunch Money account), so they belong on the personal machines
# (OMEN, JXIV) only. On the work laptop they aren't linked at all, and links left by
# an earlier install are removed.
# dotfiles' is-personal-machine decides; without it (a cloud env, a machine with
# no dotfiles) the machine counts as personal, same as hygiene-scan-all.sh.
PERSONAL_ONLY="advance-roadmap wrapup-repos unblock-roadmap jnelken-linear lunchmoney-hygiene paradev tailnet-index machine-status tana-find"
IS_WORK_MACHINE=0
if [ -x "$HOME/dotfiles/bin/is-personal-machine" ]; then
  # Only exit 1 means "work": a guard that can't run (no zsh) must not hide them.
  guard_rc=0
  "$HOME/dotfiles/bin/is-personal-machine" >/dev/null 2>&1 || guard_rc=$?
  [ "$guard_rc" -eq 1 ] && IS_WORK_MACHINE=1
fi
skip_personal_only() {
  [ "$IS_WORK_MACHINE" -eq 1 ] || return 1
  case " $PERSONAL_ONLY " in *" $1 "*) return 0 ;; esac
  return 1
}
# unlink_personal_only <path>: remove the ai-tools symlinks at or under <path>,
# then any directories left empty. Real files (logs, state) are never touched.
unlink_personal_only() {
  local path="$1" link removed=0
  [ -L "$path" ] || [ -d "$path" ] || return 0
  if [ -L "$path" ]; then
    if is_ai_tools_target "$(readlink "$path")"; then rm "$path"; removed=1; fi
  else
    while IFS= read -r link; do
      if is_ai_tools_target "$(readlink "$link")"; then rm "$link"; removed=$((removed + 1)); fi
    done < <(find "$path" -type l)
    find "$path" -depth -type d -empty -exec rmdir {} \;
  fi
  if [ "$removed" -gt 0 ]; then
    echo "  ✂ ${path#"$HOME"/} (personal machines only) unlinked${removed:+ ($removed link(s))}"
  fi
}

# ── Windows preflight: fail before touching anything if symlinks are refused ──
check_windows_symlinks() {
  [ "$IS_WINDOWS" -eq 1 ] || return 0
  local probe
  probe="$(mktemp -d)"
  touch "$probe/target"
  if ! ln -s "$probe/target" "$probe/link" 2>/dev/null; then
    rm -rf "$probe"
    echo "Error: Windows refused to create a symlink." >&2
    echo "Turn on Developer Mode (Settings → System → For developers), then re-run." >&2
    exit 1
  fi
  rm -rf "$probe"
}
check_windows_symlinks

if [ "$DEV_MODE" -eq 0 ] && [ "$NO_UPDATE" -eq 0 ]; then
  update_ai_tools_home
fi

if [ ! -d "$SRC_ROOT" ]; then
  echo "Error: source directory $SRC_ROOT does not exist — nothing to link." >&2
  exit 1
fi
# Physical path, so links are stable across re-runs regardless of how
# AI_TOOLS_HOME was spelled (symlinked parent dirs, ./, trailing slashes).
SRC_ROOT="$(cd -P "$SRC_ROOT" && pwd -P)"

ensure_jq

if [ "$QUIET" -eq 0 ]; then
  echo ""
  echo "Linking ~/.claude/* from: $SRC_ROOT"
fi

# ── skills/ ──
section_skills() {
  [ -d "$SRC_ROOT/skills" ] || return 0
  mkdir -p "$CLAUDE_DIR/skills"
  local skill name
  for skill in "$SRC_ROOT/skills"/*/; do
    [ -d "$skill" ] || continue
    if [ -d "$skill/codex" ] && [ ! -f "$skill/SKILL.md" ]; then continue; fi
    name="$(basename "${skill%/}")"
    if skip_personal_only "$name"; then unlink_personal_only "$CLAUDE_DIR/skills/$name"; continue; fi
    link_one "$SRC_ROOT/skills/$name" "$CLAUDE_DIR/skills/$name" "skill directory"
  done
}

# ── commands/ (slash commands) ──
section_commands() {
  [ -d "$SRC_ROOT/commands" ] || return 0
  mkdir -p "$CLAUDE_DIR/commands"
  local cmd name
  for cmd in "$SRC_ROOT/commands"/*.md; do
    [ -e "$cmd" ] || continue
    name="$(basename "$cmd")"
    link_one "$SRC_ROOT/commands/$name" "$CLAUDE_DIR/commands/$name" "command file"
  done
}

# ── output-styles/ (custom output styles, selected via settings.json outputStyle) ──
section_output_styles() {
  [ -d "$SRC_ROOT/output-styles" ] || return 0
  mkdir -p "$CLAUDE_DIR/output-styles"
  local style name
  for style in "$SRC_ROOT/output-styles"/*.md; do
    [ -e "$style" ] || continue
    name="$(basename "$style")"
    link_one "$SRC_ROOT/output-styles/$name" "$CLAUDE_DIR/output-styles/$name" "output style file"
  done
}

# ── agents/ ──
section_agents() {
  [ -d "$SRC_ROOT/agents" ] || return 0
  mkdir -p "$CLAUDE_DIR/agents"
  local agent name
  for agent in "$SRC_ROOT/agents"/*.md; do
    [ -e "$agent" ] || continue
    name="$(basename "$agent")"
    link_one "$SRC_ROOT/agents/$name" "$CLAUDE_DIR/agents/$name" "agent file"
  done
}

# wire_ai_tools_sync_hook: idempotently add the ai-tools-sync.sh SessionStart
# entry to settings.json, unless some SessionStart command already mentions
# it. Runs BEFORE the "not wired" diagnostic below so that diagnostic sees
# ai-tools-sync.sh as already wired on a fresh install.
wire_ai_tools_sync_hook() {
  if ! command -v jq >/dev/null 2>&1; then
    echo "  ⚠ jq unavailable — skipped settings.json SessionStart wiring for ai-tools-sync.sh."
    echo "     Add manually — see hooks/README.md."
    return
  fi

  mkdir -p "$CLAUDE_DIR"
  # shellcheck disable=SC2016  # literal $HOME — meant for settings.json, not expanded here
  local cmd_str='bash "$HOME/.claude/hooks/ai-tools-sync.sh"'

  if [ -f "$SETTINGS" ]; then
    if jq -e '(.hooks.SessionStart // [])[]? | .hooks[]? | select(.command? and (.command | contains("ai-tools-sync.sh")))' \
      "$SETTINGS" >/dev/null 2>&1; then
      if [ "$QUIET" -eq 0 ]; then echo "  ✓ settings.json SessionStart already wires ai-tools-sync.sh"; fi
      return
    fi
    backup_settings_once
    local real; real="$(settings_target)"
    jq --arg cmd "$cmd_str" '
      .hooks = (.hooks // {}) |
      .hooks.SessionStart = ((.hooks.SessionStart // []) + [{"hooks":[{"type":"command","command":$cmd,"timeout":30}]}])
    ' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
    echo "  settings.json: wired ai-tools-sync.sh into hooks.SessionStart"
  else
    jq -n --arg cmd "$cmd_str" \
      '{hooks:{SessionStart:[{"hooks":[{"type":"command","command":$cmd,"timeout":30}]}]}}' > "$SETTINGS"
    echo "  settings.json: created, with ai-tools-sync.sh wired into hooks.SessionStart"
  fi
}

# wire_ai_tools_deploy_guard_hook: idempotently protect the deploy clone from
# Claude file tools, unless a PreToolUse command already mentions this guard.
wire_ai_tools_deploy_guard_hook() {
  if ! command -v jq >/dev/null 2>&1; then
    echo "  ⚠ jq unavailable — skipped settings.json PreToolUse wiring for ai-tools-deploy-guard.sh."
    echo "     Add manually: matcher Edit|Write|MultiEdit|NotebookEdit, command bash \"\$HOME/.claude/hooks/ai-tools-deploy-guard.sh\"."
    return
  fi

  mkdir -p "$CLAUDE_DIR"
  # shellcheck disable=SC2016  # literal $HOME — meant for settings.json, not expanded here
  local cmd_str='bash "$HOME/.claude/hooks/ai-tools-deploy-guard.sh"'
  local matcher='Edit|Write|MultiEdit|NotebookEdit'

  if [ -f "$SETTINGS" ]; then
    if jq -e '(.hooks.PreToolUse // [])[]? | .hooks[]? | select(.command? and (.command | contains("ai-tools-deploy-guard.sh")))' \
      "$SETTINGS" >/dev/null 2>&1; then
      if [ "$QUIET" -eq 0 ]; then echo "  ✓ settings.json PreToolUse already wires ai-tools-deploy-guard.sh"; fi
      return
    fi
    backup_settings_once
    local real; real="$(settings_target)"
    jq --arg cmd "$cmd_str" --arg matcher "$matcher" '
      .hooks = (.hooks // {}) |
      .hooks.PreToolUse = ((.hooks.PreToolUse // []) + [{"matcher":$matcher,"hooks":[{"type":"command","command":$cmd}]}])
    ' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
    echo "  settings.json: wired ai-tools-deploy-guard.sh into hooks.PreToolUse"
  else
    jq -n --arg cmd "$cmd_str" --arg matcher "$matcher" \
      '{hooks:{PreToolUse:[{"matcher":$matcher,"hooks":[{"type":"command","command":$cmd}]}]}}' > "$SETTINGS"
    echo "  settings.json: created, with ai-tools-deploy-guard.sh wired into hooks.PreToolUse"
  fi
}

# Preserve existing settings, adding only missing quota lifecycle hooks.
wire_claude_quota_hooks() {
  command -v jq >/dev/null 2>&1 || return 0
  [ -f "$SRC_ROOT/hooks/claude-quota.sh" ] || return 0
  mkdir -p "$CLAUDE_DIR"
  if [ -f "$SETTINGS" ]; then
    backup_settings_once
  else
    echo '{}' > "$SETTINGS"
  fi
  local real; real="$(settings_target)"
  local cmd='bash "$HOME/.claude/hooks/claude-quota.sh"'
  jq --arg cmd "$cmd" '
    reduce ["SessionStart", "SessionEnd"][] as $event (. ;
      if any((.hooks[$event] // [])[]?.hooks[]?; (.command // "" | contains("claude-quota.sh")))
      then . else .hooks[$event] = ((.hooks[$event] // []) + [{hooks:[{
        type:"command", command:$cmd, timeout:10
      }]}]) end)
  ' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
}

# The Python guard enforces machine, account, and interactive-session eligibility.
wire_claude_weekly_guard_hooks() {
  command -v jq >/dev/null 2>&1 || return 0
  [ -f "$SRC_ROOT/hooks/claude-weekly-guard.py" ] || return 0
  python3 -B - "$SRC_ROOT/lib" <<'PY' || return 0
import sys

sys.path.insert(0, sys.argv[1])
try:
    from claude_quota import work_machine
except ImportError:
    sys.exit(1)
sys.exit(0 if work_machine() else 1)
PY
  mkdir -p "$CLAUDE_DIR"
  if [ -f "$SETTINGS" ]; then
    backup_settings_once
  else
    echo '{}' > "$SETTINGS"
  fi
  local real; real="$(settings_target)"
  local cmd='python3 "$HOME/.claude/hooks/claude-weekly-guard.py"'
  jq --arg cmd "$cmd" '
    reduce ["SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"][] as $event (. ;
      if any((.hooks[$event] // [])[]?.hooks[]?; (.command // "" | contains("claude-weekly-guard.py")))
      then . else .hooks[$event] = ((.hooks[$event] // []) + [{hooks:[{
        type:"command", command:$cmd, timeout:(if $event == "PostToolUse" then 3 else 8 end)
      }]}]) end)
  ' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
}

# Shared admission gate and exact-child lifecycle release; preserve custom hooks.
wire_agent_budget_hooks() {
  command -v jq >/dev/null 2>&1 || return 0
  [ -f "$SRC_ROOT/hooks/agent-budget-gate.py" ] || return 0
  mkdir -p "$CLAUDE_DIR"
  if [ -f "$SETTINGS" ]; then
    backup_settings_once
  else
    echo '{}' > "$SETTINGS"
  fi
  local real; real="$(settings_target)"
  local cmd='python3 "$HOME/.claude/hooks/agent-budget-gate.py"'
  jq --arg cmd "$cmd" '
    # Remove the retired session accounting hooks, preserving other commands
    # even when a user placed several commands in the same hook entry.
    reduce ["SessionStart", "SessionEnd"][] as $event (. ;
      if .hooks[$event] then .hooks[$event] |= map(
        .hooks |= map(select((.command // "" | contains("agent-budget-gate.py")) | not))
      ) | .hooks[$event] |= map(select(.hooks | length > 0)) else . end)
    | reduce ["PreToolUse", "SubagentStop"][] as $event (. ;
      if any((.hooks[$event] // [])[]?.hooks[]?; (.command // "" | contains("agent-budget-gate.py")))
      then . else .hooks[$event] = ((.hooks[$event] // []) + [
        ({hooks:[{type:"command", command:$cmd, timeout:30}]} +
         if $event == "PreToolUse" then {matcher:"^(Agent|Workflow)$"} else {} end)
      ]) end)
  ' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
}

# ── hooks/ ──
section_hooks() {
  [ -d "$SRC_ROOT/hooks" ] || return 0
  mkdir -p "$CLAUDE_DIR/hooks"
  local hook name
  for hook in "$SRC_ROOT/hooks"/*; do
    [ -e "$hook" ] || continue
    name="$(basename "$hook")"
    # Skip documentation files — only symlink executables/scripts (and the
    # shared lib/ dir, which link_one symlinks as a single directory).
    case "$name" in
      README*|*.md) continue ;;
    esac
    link_one "$SRC_ROOT/hooks/$name" "$CLAUDE_DIR/hooks/$name" "hook file"
  done

  if [ "$QUIET" -eq 0 ]; then
    echo ""
    echo "  Note: hooks are wired up via ~/.claude/settings.json — symlinking the script"
    echo "        alone doesn't enable execution. See hooks/README.md for required config."
  fi

  wire_ai_tools_sync_hook
  wire_ai_tools_deploy_guard_hook
  wire_claude_quota_hooks
  wire_claude_weekly_guard_hooks
  wire_agent_budget_hooks
  local entry
  for entry in agent-budget fanout host-mem; do
    [ -f "$SRC_ROOT/bin/$entry" ] || continue
    mkdir -p "$HOME/.local/bin"
    link_one "$SRC_ROOT/bin/$entry" "$HOME/.local/bin/$entry" "agent CLI"
  done

  # Diff symlinked hook scripts against settings.json to flag ones that are
  # present on disk but not actually wired into any hooks.<EVENT> entry.
  # Runs AFTER both wiring functions so newly added hooks aren't flagged as
  # unwired the moment they're added above.
  if command -v jq >/dev/null 2>&1 && [ -f "$SETTINGS" ]; then
    local NOT_WIRED=()
    for hook in "$SRC_ROOT/hooks"/*; do
      [ -e "$hook" ] || continue
      name="$(basename "$hook")"
      case "$name" in
        README*|*.md) continue ;;
        # Wired outside settings.json's hooks tree — not applicable here.
        enforce-claude-symlinks.sh) continue ;;  # git pre-commit hook (.git/hooks/pre-commit)
        lib) continue ;;                         # shared helper dir, not an individual hook
      esac
      if ! jq -e --arg name "$name" \
        '.hooks // {} | to_entries[] | .value[]? | .hooks[]? | select(.command? and (.command | contains($name)))' \
        "$SETTINGS" >/dev/null 2>&1; then
        NOT_WIRED+=("$name")
      fi
    done
    # Steady-state on a fresh machine (settings.json is machine-local and not
    # deployed), so it repeats identically every run — informational, hidden
    # under --quiet (which the ai-tools-sync hook uses).
    if [ ${#NOT_WIRED[@]} -gt 0 ] && [ "$QUIET" -eq 0 ]; then
      echo ""
      echo "  ⚠ Symlinked but NOT wired in settings.json (inactive until added):"
      for n in "${NOT_WIRED[@]}"; do
        echo "     - $n"
      done
      echo "     See hooks/README.md for the exact settings.json entry for each."
    else
      if [ "$QUIET" -eq 0 ]; then
        echo ""
        echo "  ✓ All hooks are wired in settings.json."
      fi
    fi
  fi
}

# ── automations/ ──
section_automations() {
  [ -d "$SRC_ROOT/automations" ] || return 0
  local auto name script sub f
  for auto in "$SRC_ROOT/automations"/*/; do
    [ -d "$auto" ] || continue
    name="$(basename "${auto%/}")"
    if skip_personal_only "$name"; then unlink_personal_only "$CLAUDE_DIR/automations/$name"; continue; fi
    mkdir -p "$CLAUDE_DIR/automations/$name"
    for script in "$auto"*.sh "$auto"*.py; do
      [ -e "$script" ] || continue
      link_one "$script" "$CLAUDE_DIR/automations/$name/$(basename "$script")" "automation script"
    done
    # Helper trees used by advance-roadmap (usage probe, JSON schemas).
    for sub in lib schemas; do
      [ -d "$auto$sub" ] || continue
      mkdir -p "$CLAUDE_DIR/automations/$name/$sub"
      for f in "$auto$sub"/*; do
        [ -e "$f" ] || continue
        [ -f "$f" ] || continue
        link_one "$f" "$CLAUDE_DIR/automations/$name/$sub/$(basename "$f")" "automation $sub file"
      done
    done
  done
  # sswt-board's override CLI has no extension, so the loop above skips it.
  local board_cli="$SRC_ROOT/automations/sswt-board/sswt-board"
  if [ -f "$board_cli" ]; then
    link_one "$board_cli" "$CLAUDE_DIR/automations/sswt-board/sswt-board" "automation script"
    mkdir -p "$HOME/.local/bin"
    link_one "$board_cli" "$HOME/.local/bin/sswt-board" "sswt-board CLI"
  fi
  if [ "$QUIET" -eq 0 ]; then
    echo ""
    echo "  Note: scheduling (launchd plists) isn't symlinked and doesn't auto-install —"
    echo "        see automations/README.md to wire each automation up on a new machine."
  fi
}

# ── statusline/ ──
section_statusline() {
  [ -d "$SRC_ROOT/statusline" ] || return 0

  # jq (needed to parse the statusline JSON on stdin) is bootstrapped by
  # ensure_jq before any section runs.
  link_one "$SRC_ROOT/statusline/awesome-statusline.sh" "$CLAUDE_DIR/awesome-statusline.sh" "statusline script"

  if command -v jq >/dev/null 2>&1; then
    local target_cmd='bash ~/.claude/awesome-statusline.sh'
    mkdir -p "$CLAUDE_DIR"
    local current_cmd=""
    if [ -f "$SETTINGS" ]; then
      current_cmd="$(jq -r '.statusLine.command // empty' "$SETTINGS" 2>/dev/null || true)"
    fi
    if [ "$current_cmd" = "$target_cmd" ]; then
      if [ "$QUIET" -eq 0 ]; then echo "  ✓ settings.json statusLine already set"; fi
    else
      local statusline_json='{"type":"command","command":"bash ~/.claude/awesome-statusline.sh"}'
      if [ -f "$SETTINGS" ]; then
        backup_settings_once
        local real; real="$(settings_target)"
        jq --argjson sl "$statusline_json" '.statusLine = $sl' "$real" > "$real.tmp" && mv "$real.tmp" "$real"
        echo "  settings.json: statusLine set"
      else
        jq -n --argjson sl "$statusline_json" '{statusLine: $sl}' > "$SETTINGS"
        echo "  settings.json: created with statusLine set"
      fi
    fi
  else
    echo "  ⚠ jq unavailable — skipped settings.json statusLine wiring. Set it manually:"
    echo "     statusLine.command = \"bash ~/.claude/awesome-statusline.sh\""
  fi
}

# ── personal context: ~/.claude/JAKE.md ──
# The global CLAUDE.md imports @~/.claude/JAKE.md: imports can't be computed, so
# this stable path is linked to wherever sync-claude-projects-memory wrote the
# synthesis on this machine. No personal code dir (or no JAKE.md) = nothing to link.
section_personal() {
  command -v python3 >/dev/null 2>&1 || return 0
  local dir
  dir="$(python3 "$SRC_ROOT/bin/personal-code-dir" --repo claude-projects-memory 2>/dev/null)" || return 0
  [ -f "$dir/JAKE.md" ] || return 0
  link_one "$dir/JAKE.md" "$CLAUDE_DIR/JAKE.md" "personal context file"
}

# ── named LaunchAgent trampolines (built from dotfiles) ──
# Plists in automations/ point launchd at ~/.local/libexec/jake-agents/<name> so
# Login Items shows the agent's name, not sh/python3. Those Mach-O trampolines
# come from dotfiles' manifest; rebuild them here so a pull that changes a plist
# never leaves a machine pointing at a binary that doesn't exist yet. No dotfiles
# checkout, no clang, or a non-Mac = nothing to do; a failure only warns.
section_trampolines() {
  local sync="${DOTFILES:-$HOME/dotfiles}/libexec/jake-agents/sync-jake-agents.sh"
  [ "$(uname -s)" = Darwin ] && [ -x "$sync" ] || return 0
  "$sync" >/dev/null 2>&1 || echo "⚠ sync-jake-agents.sh failed; run it by hand ($sync)"
}

# ── prune: dangling ~/.claude/* symlinks left by renamed/removed ai-tools content ──
# install.sh only ever links names that exist in the source tree, so a skill or
# automation that was renamed upstream leaves an orphan behind (and would trip
# ai-tools-sync's stale-link check forever). Only links whose target was inside
# an ai-tools checkout are touched: under $AI_TOOLS_HOME, under $SRC_ROOT, or a
# path containing "ai-tools". Anything else in ~/.claude is left alone.
is_ai_tools_target() {
  case "$1" in
    "$AI_TOOLS_HOME"/*|"$SRC_ROOT"/*|*ai-tools*) return 0 ;;
    *) return 1 ;;
  esac
}
prune_one() {
  local link=$1 target
  [ -L "$link" ] || return 0
  [ -e "$link" ] && return 0          # resolves fine — not dangling
  target="$(readlink "$link")"
  is_ai_tools_target "$target" || return 0
  rm "$link"
  echo "  ✂ ${link#"$HOME"/} (dangling → $target) pruned"
}
section_prune() {
  local sub link autodir
  for sub in skills commands output-styles hooks agents; do
    [ -d "$CLAUDE_DIR/$sub" ] || continue
    for link in "$CLAUDE_DIR/$sub"/* "$CLAUDE_DIR/$sub"/.[!.]*; do
      prune_one "$link"
    done
  done
  if [ -d "$CLAUDE_DIR/automations" ]; then
    for autodir in "$CLAUDE_DIR/automations"/*/; do
      [ -d "$autodir" ] || continue
      for link in "$autodir"*; do
        prune_one "$link"
      done
      # An automation dir with nothing left in it was a renamed/removed automation.
      if [ -z "$(ls -A "$autodir" 2>/dev/null)" ]; then
        rmdir "$autodir" && echo "  ✂ ${autodir#"$HOME"/} (empty) removed"
      fi
    done
  fi
  prune_one "$CLAUDE_DIR/awesome-statusline.sh"
}

run_section "── prune stale links ──" section_prune
run_section "── skills ──" section_skills
run_section "── commands ──" section_commands
run_section "── output-styles ──" section_output_styles
run_section "── agents ──" section_agents
run_section "── hooks ──" section_hooks
run_section "── automations ──" section_automations
run_section "── statusline ──" section_statusline
run_section "── personal context ──" section_personal
run_section "── launchd trampolines ──" section_trampolines
CODEX_INSTALL_STATUS=0
AI_TOOLS_HOME="$SRC_ROOT" python3 "$SRC_ROOT/bin/install-codex-skills" || CODEX_INSTALL_STATUS=$?
python3 "$SRC_ROOT/bin/install-agent-profiles"

echo ""
if [ "$DEV_MODE" -eq 0 ] && [ -d "$AI_TOOLS_HOME/.git" ]; then
  clone_lock lock -q || echo "⚠ Could not lock $AI_TOOLS_HOME — continuing."
fi
if [ "$CODEX_INSTALL_STATUS" -ne 0 ]; then
  echo "Finished with Codex asset installation errors; see above." >&2
  exit "$CODEX_INSTALL_STATUS"
fi
echo "Done."

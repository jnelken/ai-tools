#!/bin/sh
# Legacy positional adapter. Python owns all eligibility checks and removal;
# this layer must never archive or force-delete anything itself.
# sh reap-workspace.sh WS_ID ROOT WORKTREE BRANCH [TERMINAL_ID] SHA
ws=$1 root=$2 wt=$3 branch=$4 term=$5 sha=$6
[ -n "$ws" ] && [ -n "$root" ] && [ -n "$wt" ] && [ -n "$branch" ] && [ -n "$sha" ] || {
  echo 'usage: reap-workspace.sh WS_ID ROOT WORKTREE BRANCH [TERMINAL_ID] FULL_SHA' >&2
  exit 2
}
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
repo=$(CDPATH= cd -- "$script_dir/../../.." && pwd -P) || exit 1
# Never retain cwd in the worktree being removed.
cd / || exit 1
set -- python3 "$repo/automations/reap-sswts/reap.py" --workspace "$ws" --expected-head "$sha" \
  --expected-root "$root" --expected-worktree "$wt" --expected-branch "$branch"
[ -z "$term" ] || set -- "$@" --caller-terminal "$term"
[ -z "$REAP_DRY_RUN" ] || set -- "$@" --dry-run
exec "$@"

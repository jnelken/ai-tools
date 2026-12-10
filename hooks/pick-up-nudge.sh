#!/bin/bash
# SessionStart hook: offer /pick-up when the repo's .in-progress/open.md has open items.
# Thin wrapper kept for the registered hook path; the logic is in pick-up-nudge.py beside the
# real file (this script is usually reached through a ~/.claude/hooks symlink).
src=${BASH_SOURCE[0]}
while [[ -L "$src" ]]; do
  dir=$(cd -P "$(dirname "$src")" && pwd)
  src=$(readlink "$src")
  [[ "$src" == /* ]] || src="$dir/$src"
done
exec python3 "$(cd -P "$(dirname "$src")" && pwd)/pick-up-nudge.py"

#!/usr/bin/env bash
# PreToolUse Bash entry point for Claude and Codex. Resolve the maintained helper
# even when the hook was invoked through its installed ~/.claude/hooks symlink.
exec python3 -c 'import runpy, sys; from pathlib import Path; helper = Path(sys.argv[1]).resolve().parents[1] / "lib/sswt_host_guard.py"; sys.path.insert(0, str(helper.parent)); runpy.run_path(str(helper), run_name="__main__")' "$0"

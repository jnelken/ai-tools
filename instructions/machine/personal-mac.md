## Lunch Money MCP Cache

Before calling any `mcp__Lunch_Money__*` tool, check the local cache first. Details: `~/.claude/instructions/lunch-money.md`.

## Personal code dir

The personal code dir on this Mac is `~/Dropbox/code` today and becomes `~/code` once the pending move lands. The standing Git and deployment grant in `development/shared.md` applies to repositories under it, on this machine only. Update this line, `lib/personal_code_dir.py` and the agent-profiles roots in the same change as the move.

## ai-tools checkout

The ai-tools dev checkout on this Mac is `~/Dropbox/code/ai-tools`. It is also `AI_TOOLS_HOME` and `AI_TOOLS_DEV_DIR`, so hooks, the resolver and the shell auto-sync all read the same copy and edits take effect immediately. Other machines keep their own layout; this path is a fact of this machine only.

## Spark CLI (personal Mac only)

The `spark` CLI is a thin IPC client to the Spark Desktop app and exists only on this machine. Use the `scoutmail` skill here; for everyday email, calendar and contacts use the Spark connector in claude.ai. On the work Mac, the PC and cloud sessions there is no `spark`, so do not try to run it or install it.

# agent-model-badge

A Claude Code mod that prefixes every row in the agent list with its model and effort, for example `🤖 Opus 5.5 ⚡high · name`. It replaces the `subagentStatusLine` shell command (`subagent-statusline.sh`), which the mod API supersedes. Effort falls back to the agent's latest request when its definition names none.

Loaded in every session through `env.CLAUDE_CODE_PLUGIN_DIRS` in `dotfiles/claude/settings.base.json`, so it applies on personal and work machines alike. Edits hot-reload.

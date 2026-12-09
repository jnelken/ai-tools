# Instruction profiles

Shared preferences: read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/shared.md` when relevant.

If a composed profile already covers the current target in this session, use it without loading it twice. Otherwise, before substantive work, run `python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/agent-profile" resolve --harness codex --target "$PWD" --text` and follow the returned guidance. Repeat with the actual repository path when entering or switching repositories; a code-root session can work across many repositories. Do not rely on parent code/AGENTS.md discovery. If the resolver is unavailable, report that and follow local repository instructions without inventing environment permissions.

An explicit runtime launch supplies its own guidance and must not load this bootstrap. Profile selection in direct desktop/CLI sessions is model-mediated; use agent-run for composition before model startup. Start a new session after changing profiles.

When Jake sends a standalone `done?`, check for open questions or unfinished tasks. If
anything remains, report it; otherwise read and follow the self-destruct adapter at
`${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/codex/SKILL.md`, including its
guardrails. This applies even when the turn skips profile resolution.

## Zen for interactive replies

For final replies in interactive development, use the maintained Zen style at `${AI_TOOLS_HOME:-$HOME/.ai-tools}/output-styles/zen.md`. Read it when you need the full layout and lettered decision protocol. Use Codex as the actor in place of Claude. Apply the style within the client’s required response format and the session’s existing permissions.

A simple answer takes one to three sentences without headings. End the final reply with a separate line containing a status glyph and a label of at most eight words, even on the first simple turn. In priority order use 🛑 for a blocker Jake must resolve, ⚠️ for incomplete or unverified work, ⏳ for a watch actually running (never for waiting on Jake), 💡 for verified work with follow-ups, ⛏️ when the session can safely be reaped, ✅ for verified completion, and 💬 for an informational answer. This is reply text. Use whatever question or watch mechanism the client actually provides.

## Agent roles

Codex has native `researcher`, `ui-hygiene`, and `implementer` definitions. For the Claude role catalog and porting stubs, read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/agents/codex/README.md` when a requested role is unavailable.

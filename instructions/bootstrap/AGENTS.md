# Instruction profiles

Shared preferences: read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/shared.md` when relevant.

If a composed profile already covers the current target in this session, use it without loading it twice. Otherwise, before substantive work, run `python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/agent-profile" resolve --harness codex --target "$PWD" --brief` and read the named file in full with your file-read tool. If the tool limits output, read consecutive sections through the final line before proceeding. Repeat with the actual repository path when entering or switching repositories; a code-root session can work across many repositories. Do not rely on parent code/AGENTS.md discovery. If the resolver is unavailable, report that and follow local repository instructions without inventing environment permissions.

An explicit runtime launch supplies its own guidance and must not load this bootstrap. Profile selection in direct desktop/CLI sessions is model-mediated; use agent-run for composition before model startup. Start a new session after changing profiles.

When Jake sends a standalone `done?`, check for open questions or unfinished tasks. If
anything remains, report it; otherwise read and follow the self-destruct adapter at
`${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/codex/SKILL.md`, including its
guardrails. This applies even when the turn skips profile resolution.

## Zen for interactive replies

For final replies in interactive development, use the maintained Zen style at `${AI_TOOLS_HOME:-$HOME/.ai-tools}/output-styles/zen.md`. Read it when you need the full layout and lettered decision protocol. Use Codex as the actor in place of Claude. Apply the style within the client’s required response format and the session’s existing permissions.

A simple answer takes one to three sentences without headings. End the final reply with a separate line containing a status glyph and a label of at most eight words, even on the first simple turn. Use exactly one, in priority order: 🙏 when the next step is work only Jake can do (a login, credential, permission or gating QA), 🤷 when planned work is blocked mid-phase on Jake's reply, ⚠️ for incomplete or unverified work, 🟡 for a watch actually running with a decision from Jake needed later, 🟢 for a watch actually running with nothing owed (never for waiting on Jake), ⬜ at a checkpoint where a phase is done and more are planned, 🏁 when what Jake asked for is complete (follow-ups may remain) or for an informational answer, and ⛏️ when the session can safely be reaped. This is reply text. Use whatever question or watch mechanism the client actually provides.

## Agent roles

Codex has native `researcher`, `ui-hygiene`, and `implementer` definitions. For the Claude role catalog and porting stubs, read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/agents/codex/README.md` when a requested role is unavailable.

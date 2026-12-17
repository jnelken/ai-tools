# Instruction profiles

Shared preferences: read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/shared.md` when relevant.

If a composed profile already covers the current target in this session, use it without loading it twice. Otherwise, before substantive work, run `python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/agent-profile" resolve --harness claude --target "$PWD" --brief` and read the named file in full with your file-read tool. If the tool limits output, read consecutive sections through the final line before proceeding. Repeat with the actual repository path when entering or switching repositories; a code-root session can work across many repositories. Do not rely on parent code/AGENTS.md discovery. If the resolver is unavailable, report that and follow local repository instructions without inventing environment permissions.

Every final message ends with one status line, `<glyph> <label, ≤8 words>`, using 🙏 🤷 ⚠️ 🟡 🟢 ⬜ 🏁 or ⛏️. A circle (🟡 🟢) only while something other than Jake (an armed watch, wakeup or background job) will resume the session; waiting on Jake's reply is 🤷 mid-phase or ⬜ at a checkpoint. This applies even to trivial turns that skip the resolver; nothing re-asks for a missing line, so write it in the same message. For a trivial informational reply, use `🏁` (done). Before choosing another status, read its meaning in `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/providers/claude-development.md`; that file owns the full meanings and priority rules.

An explicit runtime launch supplies its own guidance and must not load this bootstrap. Profile selection in direct desktop/CLI sessions is model-mediated; use agent-run for composition before model startup. Start a new session after changing profiles.

When Jake sends a standalone `done?`, check for open questions or unfinished tasks. If
anything remains, report it; otherwise read and follow the self-destruct skill at
`${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/SKILL.md`, including its guardrails.
This applies even when the turn skips profile resolution.

## macOS machine

Personal projects live under the personal code dir (`~/.ai-tools/bin/personal-code-dir`, normally `~/Dropbox/code`); `~/code` holds work repositories. Dotfiles' launchd agents run only on macOS. This section states where things are; what you may push or merge still comes from the target repository's classification.

## LaunchAgent argv0 (hard rule, 2026-12-15)

Never set a personal launchd agent's `Program` / `ProgramArguments[0]` to `bash`, `python3`, `node`, `uv`, or another shared interpreter — macOS Login Items labels by live executable basename, so those show up as generic names. Point argv0 at `~/.local/libexec/jake-agents/<short-name>` (Mach-O trampoline from `dotfiles/libexec/jake-agents/`). Procedure: `~/.claude/instructions/launchd-named-agents.md`.

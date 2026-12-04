---
name: self-destruct
description: End this session and clean up its merged Superset workspace using the maintained ai-tools self-destruct workflow. Use when the user explicitly invokes self-destruct, asks to close or reap this session, sends a standalone "done?" with no open questions or unfinished tasks, or handoff calls its non-destructive marker path after verifying a successor.
---

# Self-destruct for Codex

Resolve this adapter directory's symlink to its maintained location before resolving
relative paths. Read the complete [canonical instructions](../SKILL.md) in its parent
directory before taking any action, and follow that workflow and all its guardrails.
If the source cannot be read, stop and report the missing source.

Resolve every canonical `scripts/` reference, including paths written as
`~/.claude/skills/self-destruct/scripts/`, to the live [canonical scripts](../scripts/)
beside that source. Do not copy instructions or scripts into this adapter or depend on
a separate Claude skill installation.

Use the installed `$close-out` and `$pick-up` companion skills when the workflow calls
for them. If `AskUserQuestion` is unavailable, ask the same confirmation in the
conversation and wait for the user's answer before any dependent action.

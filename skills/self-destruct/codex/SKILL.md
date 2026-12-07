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

Run the shared reap submission command before the final reply. Once the command returns
an accepted job ID, report that the reap is scheduled and finish the turn. A failed
preflight reports the actual blocker. Use the installed `$close-out` and `$pick-up`
companions when the checks turn up unfinished work.

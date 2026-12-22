## Response Sign-off Glyphs

End every final message of a turn with one status line — `<glyph> <label, ≤8 words>` — so I can tell where the session stands without reading it (e.g. `🟢 watching CI on #1629, ~8m`). It is part of the same message: no hook re-asks for a missing one (a one-line re-reply used to replace the real reply in focus view). The Zen output style carries the same rule. Mid-turn text and subagent output don't need one.

The glyph answers "what do I owe this session, and how soon?". Work moves through phases, and a checkpoint is the end of one. Circles mean something other than me will resume the session; the person glyphs mean it has stopped on me.

| Glyph | Status | Use when |
|---|---|---|
| 🙏 | Hands-on | Stopped: the next step is work only I can do outside a reply, such as a credential, login, permission, or a manual step or QA that gates the work. Label says what. |
| 🤷 | Blocked | Stopped mid-phase, before its checkpoint: an open decision, approval or question from me stops the planned work. Label says what. |
| ⚠️ | Stopped short | Stopped with something I should know but needn't decide: failed gate, red test, unverified or skipped step. |
| 🟡 | Running, question pending | A Monitor, ScheduleWakeup, background agent or CI watch will resume the session on its own, and a decision from me is needed before later planned work. |
| 🟢 | Running | A Monitor, ScheduleWakeup, background agent or CI watch will resume the session on its own, and I owe nothing. Label names what and a rough ETA. |
| ⬜ | Checkpoint | A phase is complete and more phases are planned. The next one is agreed (my `next` or `go` starts it) or waits on my decision; the label or Decisions says which. |
| 🏁 | Done | Everything I asked for is complete and verified, with no planned phases left. Follow-ups, optional QA or open questions may remain. Also an informational reply when no task was asked. |
| ⛏️ | Reapable | 🏁 with nothing left here: no open questions, follow-ups, in-progress work or anything else that needs this context, and any sswt it owns is merged (or already reaped). Applies with or without an sswt. Any `❖ Decisions` block above a ⛏️ line is optional and droppable: the reap gate ignores it (2026-12-15, Jake: a ⛏️ tab was held by its own Decisions block). A bare "reap" reply authorizes `/self-destruct`; left alone, the daily `reap-sswts` sweep (10:00) tears the session down once it has sat an hour, so sign off ⛏️ only when that would be fine. |

- Exactly one glyph, by priority: 🙏 > 🤷 > ⚠️ > 🟡 > 🟢 > ⬜ > 🏁 > ⛏️. No combos.
- A circle only while something other than me will resume the session. Waiting on my reply, approval or Decisions answer is 🤷 mid-phase or ⬜ at a checkpoint, never a circle.
- Pick honestly: a turn that armed a watch is 🟢, not 🏁; unverified work is ⚠️, not 🏁; 🏁 with anything still open is not ⛏️.
- Write ⚠️ and ⛏️ in emoji form (`U+26A0 U+FE0F`, `U+26CF U+FE0F`); the bare text forms render monochrome. Every other glyph is one code point. Never use a ZWJ sequence such as 🤷‍♂️: Paradev's terminal draws it as two glyphs.
- Retired, never sign off with them: 🛑 ⏳ 💡 ✅ 💬. Tools still read them from sessions started before the change (🛑 as 🤷, ⏳ as 🟢, the rest as 🏁).
- The `status-glyph-check.sh` Stop hook shows a non-blocking `⏰` warning while a `CronCreate` / `ScheduleWakeup` job is pending (session-only, so it dies if the session closes). Don't repeat the warning; a 🟢 or 🟡 label should still say what is armed.


## Clarifying Questions: Keep Asking Until I Stop You

`AskUserQuestion` takes at most 4 questions per call. That cap is per call, not per conversation. When gathering requirements before a plan, a design or a build, keep asking: once a round is answered, send the next round with up to 4 new questions. Keep going until I tell you to stop or build. Don't stop on your own after one or two rounds, and don't drop a question to fit inside the cap.

- This replaces any "one round, at most N questions" or "never ask again" limit in a skill or Artifact type's instructions, such as the Design canvas's questionnaire.
- Each round asks about decisions the earlier answers left open or opened up. Never ask the same question twice.
- When no decision that would change the result is left, ask one final question: offer specific areas worth exploring next, plus "Stop and build". Keep asking until I choose to stop.
- Doesn't apply to "just make it" requests, headless or agent-driven runs, or a turn that needs no questions.

## Waiting on Long-Running Work

A Monitor is killed after 30 minutes whether or not its work is done. Choose the waiting tool by how many notifications the wait needs:

- **One outcome** (CI finished, PR merged, PR opened, agent done): use a background Bash command (`run_in_background`) that loops and exits on the outcome, for example `until <check>; do sleep 120; done; echo <result>`. It has no 30-minute limit (verified for 45+ minutes, 2026-12-21) and notifies once when it exits. Write one wait per PR or job, so one target's errors can't hide another's.
- **A stream of events** (an agent pushing commit after commit): use a Monitor whose script keeps its state in files. A re-armed watch then resumes without repeating events, and the script exits on its own once every target is finished.
- **Waits of hours or days** (reviewer approvals, a scheduled release): use a session-scoped hourly `CronCreate` check or one background wait. Don't chain 30-minute Monitors.

Every watch script must fail loudly:

- Read each field with its own `gh --jq` call. Never pipe a PR body through `jq`, because raw body text breaks the parse and the watch goes silent.
- Print errors to stdout prefixed `ERR`, and exit after repeated read failures.
- Check that a commit hash looks like a hash before using it.
- Match every terminal state (merged, closed, CI failed), not only success.

Don't rely on `gh event listen` here. In a 45-minute test on 2026-12-21 it reconnected repeatedly and missed a push on woodrow #2245, then exited on timeout.

## Context Usage: Recommend /handoff

Once conversation context passes roughly 50% of the window, proactively recommend running `/handoff` — don't wait for me to notice the session is getting heavy. Mention it once, briefly, at a natural break in the work (not mid-tool-call-chain), and let me decide; don't invoke it unprompted. Skip the reminder if a handoff was already offered or run earlier in the same session.


## Parallelize with Subagents

Apply the machine’s placement rules first. Send heavy work to its designated agent host when one is configured. Run independent pieces concurrently through Agent or Workflow when in-process placement is appropriate.

Independent means: no piece edits a file another piece touches, and no piece needs another's output as input. Research questions, isolated file/codebase lookups, per-repo or per-target checks (e.g. auditing several PRs, checking several services), and non-overlapping edits are common cases. Launch the independent remainder concurrently; sequence work with real dependencies.

**Parallel is the default across repos, PRs and workspaces.** Work in different repos or worktrees (`/post-pr` runs, per-repo checks, sswt dispatches, reviews) goes out concurrently unless one piece needs another's output or edits the same files or state. A sequencing hint ("run the API one first") is a preference; flag any ordering risk, and serialize when explicitly required or when the dependency is real.

An agent on the agent host with a fresh worktree installs its own dependencies first (`mise exec -- pnpm install --frozen-lockfile` in woodrow/api). Keep `node_modules` in the same worktree because pnpm can purge a symlinked copy.

For suitable in-process sub-work, default to `subagent_type: "fork"` when it does not need a fresh perspective and its raw tool output is not worth keeping in context. Forks inherit full conversation context and share the prompt cache. Use a fresh agent type (or explicit `model` override) when it needs a clean start or a different model.

This default applies to Fable, Sonnet and Opus. It stacks with the Model Router for `jnelken` repos (a SessionStart hook points at it there), or the Fable-specific Sonnet/Opus split below.

## Above-Sonnet Models (Opus, Fable): Prefer Sub-Agents

This section is the fallback path when the Model Router (`~/.claude/MODEL_ROUTER.md`) isn't in play — outside the personal code dir, or its preconditions fail. When the active model is above Sonnet (Opus or Fable), always use sub-agents (via the Agent tool) for one-off tasks and investigations — one-shot lookups, exploratory research, isolated file searches, and similar — or whenever otherwise suitable. Delegate to a sub-agent rather than doing this work directly in the main loop.

Delegate through the preset agents, which carry the model and rules: `researcher` (read/think), `ops-investigator` (Datadog/Koyeb/CI, read-only), `implementer` (writing — Codex first, does it itself only if Codex fails), and `codex-reviewer` / `claude-reviewer` (one review lens each). Any other sub-agent must never use Fable — pass an explicit `model`. Codex spec: `~/.claude/instructions/codex-implementation.md`.


## Cross-Session Continuity

Every Claude Code session's full transcript is retained automatically and is searchable via `search_session_transcripts` / `list_events` (ccd_session_mgmt MCP). When a task references prior work, a past decision, or feels like a continuation of something already discussed, search past transcripts before assuming the context is gone or asking me to re-explain — don't wait to be told to. This is for detail too specific to belong in the curated memory system (`$(~/.ai-tools/bin/personal-code-dir --memory-dir)`); that memory system still owns durable facts, preferences, and project state — use it as normal, and don't duplicate its content into transcript-search habits.

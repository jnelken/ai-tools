# 0010. Guard Claude subscription usage on work Macs

- **Status:** Accepted
- **Decision date:** 2026-12-17

## Context

Jake wants to reserve the final 15% of weekly Claude subscription usage and keep work moving on Codex without approving each handoff. The change applies only to jake1 and jake2.

## Decision

Use the existing OAuth usage probe and its account-matched cache. The guard activates at 85% of the all-model seven-day window, uses observations up to 15 minutes old, and expires at the provider's reset. API-key, gateway and third-party inference credentials are ineligible. A missing or stale reading is unknown. The statusline's display cache has no account identity and cannot independently activate this guard.

Interactive Claude shows an advisory and hands off actionable work at a safe checkpoint on a supported Paradev workspace. The existing handoff skill owns the brief, destination and succession. Use the planned Claude model first, then the current Claude family, then the task tier. Opus goes to Sol, Sonnet to Terra and Haiku to Luna. Resolve the latest supported model on the destination host with the existing Codex app-server catalog lookup. Keep the source tab open until the successor takes the brief in the same workspace.

Each verified Claude-to-Codex handoff records the old Claude session, new Codex session, and Paradev host, workspace, and terminal in the existing private launch receipt. A pane ID is optional because a terminal can run without a desktop pane. The short confirmation repeats the IDs so an orchestrator can record them in its worker roster. The on-disk receipt survives closing the source tab and distinguishes verified handoffs from launches that may have started but could not be verified.

Managed headless starts defer at the guard and follow existing routing or queue behavior. The five-hour limits and Codex budget remain independent. Running headless jobs retain their leases and complete normally.

## Alternatives considered

A global budget cap would affect personal machines and other providers. Blocking Claude startup would prevent the interactive warning and interrupt sessions that need to finish handoff. Polling on a schedule would add another process. The existing shared probe and event hooks cover active work without a separate poller.

## Consequences

A long tool call yields when a supported hook can run. An idle session reaches the guard on its next Claude event. A manual Anthropic-hosted cloud session cannot launch a successor on the Mac through local hooks. If Codex startup, model lookup, or workspace verification fails, the handoff brief remains on disk and the original session remains available.

## References

- [Agent budget runbook](../docs/agent-budget.md)
- [Handoff skill](../skills/handoff/SKILL.md)

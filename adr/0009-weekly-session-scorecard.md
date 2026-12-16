# Weekly session scorecard

- **Status:** Accepted
- **Decision date:** 2026-12-16

## Context

Delegation creates apparent human turns. Time between turns includes unattended work and sleep. Neither identifies the effort Jake spent on a task.

## Decision

Use the existing audit collector on each Mac and share aggregate counts only. Keep Monday snapshots and reviewed opportunity records local to jake1. Separate observed delivery and active time from independently verified task outcomes. Use stable anonymous review keys and explicit denominators.

## Alternatives considered

Centralizing transcripts adds unnecessary exposure. Counting agent completion messages would reward unsupported claims. Combining host totals could double-count delegated work.

## Consequences

The automatic report is useful before review. Task rates require evidence from the audit, and gaps in ActivityWatch limit longitudinal comparisons. The scheduled run cannot change instructions or throttle work.

## References

[Operations and schema](../automations/session-scorecard/README.md) · [Session audit](../skills/session-audit/SKILL.md)

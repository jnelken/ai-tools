# Architecture decision records

Accepted decisions explain intent, alternatives, and consequences. Operational instructions remain in the linked runbooks.

| ADR | Status | Decision date |
|---|---|---|
| [0001: Compose instructions by role and target repository](0001-compose-instructions-by-role-and-repository.md) | Accepted | 2026-10-19 |
| [0002: Machine layer for development instructions](0002-machine-layer.md) | Accepted | 2026-11-13 |
| [0003: One `.in-progress/` folder per repository, one file per list](0003-in-progress-folder.md) | Accepted | 2026-12-10 |
| [0004: sswt board keeps its page state on the server](0004-sswt-board-server-state.md) | Accepted | 2026-12-10 |
| [0005: Plan docs declare which machines can act on them](0005-machine-scoped-plan-threads.md) | Accepted | 2026-12-11 |
| [0006: Read mapped scratch secrets from 1Password Environments](0006-scratch-1password-environments.md) | Accepted | 2026-12-11 |
| [0007: The main session creates Paradev workspaces, not plain worktrees](0007-no-plain-worktrees-in-the-main-session.md) | Accepted | 2026-12-11 |
| [0008: Sleep-disabling helpers go through sleep-guard](0008-sleep-guard.md) | Accepted | 2026-12-14 |
| [0009: Weekly session scorecard](0009-weekly-session-scorecard.md) | Accepted | 2026-12-16 |
| [0010: Guard Claude subscription usage on work Macs](0010-work-machine-claude-weekly-guard.md) | Accepted | 2026-12-17 |
| [0011: Memory-aware fan-out placement](0011-memory-aware-fan-out-placement.md) | Accepted | 2026-12-17 |
| [0012: Cross-machine advance-roadmap claims on GitHub](0012-cross-machine-roadmap-claims.md) | Accepted | 2026-12-22 |
| [0013: Spoken session status through a Stop hook and local Voicebox](0013-voice-announce.md) | Accepted | 2026-12-29 |
| [0014: dotfiles blocks token commits with its own pre-commit hook](0014-dotfiles-secret-scan-hook.md) | Accepted | 2026-12-31 |

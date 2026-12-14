# ADR 0006: Read mapped scratch secrets from 1Password Environments

- **Status:** Accepted
- **Decision date:** 2026-12-11

## Context

Jake stores migrated environment variables in 1Password Developer Environments.
The shared ENV vault still has entries whose replacements or audiences are pending.
Agent hosts receive short-lived values through the existing encrypted scratchpad.

## Decision

The dotfiles name map routes each migrated variable to its verified Environment.
Distinct sources under a single variable name require an explicit Environment.
Mapped pulls read only their selected Environment. During migration, an unmapped
name without an explicit Environment still uses the original ENV vault lookup.

The workstation reads the full requested batch before writing it. Agent hosts
continue to consume the encrypted scratch entry through the existing commands.

For API onboarding, the workstation can place the mapped local API values in
one short-lived scratch entry. The agent host injects the complete entry into a
single command over the normal API `.env` baseline. The entry carries its
Environment identity and expected names so a changed map fails before launch.

## Alternatives considered

- Switch every name at once after the remaining imports. This would delay
  making the verified local Environments authoritative.
- Retry a mapped name from ENV when an Environment read fails. This could
  silently use an outdated or differently scoped credential.

## Consequences

Add a name to the map after confirming the destination and its value. Remove the
temporary ENV lookup after the remaining routes and consumers have moved. Archive
an original only after verifying its replacement, required access, and consumers.

## References

- Dotfiles `docs/agent-host.md`, Scratchpad
- [Secrets and .env files](../instructions/reference/secrets-env.md)

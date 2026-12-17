# 0011. Memory-aware fan-out placement

- **Status:** Accepted
- **Decision date:** 2026-12-17

## Context

Three agents ran dependency installation, typechecks and tests on the 18 GiB work laptop at once. The laptop froze for about five minutes. The composed development profile included the placement rule, but the session read only the first 40 lines. The loader's full stdout can also exceed a harness's output limit.

## Decision

Use `agent-profile resolve --brief` in the Claude and Codex bootstraps. It writes the full instructions atomically and points the session to that file. `--text` still emits the profile for programmatic consumers. The work-Mac fragment owns agent placement and both fan-out sections point to it.

On jake1, PreToolUse hooks apply the policy to in-process agent requests and Superset workspace creation. Local memory pressure holds new agents at 90% used or a macOS warning. Heavy roles and briefs go to jake2. A readable justification permits the offline fallback when jake1 has headroom. Codex can expose an encrypted brief to the hook. Only explicitly read-only roles can proceed in-process with opaque briefs.

A jake2 dispatch requires a memory sample less than two minutes old. The sample enters a hold at 90% used and clears below 80%. Size each wave from free memory after the reserve, then sample again before the next wave. Unknown samples permit a dispatch with a warning. An offline jake2 gets a wake attempt before a single-agent local fallback.

## Alternatives considered

Moving the rule higher in the composed profile would help short reads of that section alone. A compact manifest with a file path gives the session access to all selected guidance. The hooks cover launch-time decisions even when instruction loading fails.

A central scheduler could reserve memory for concurrent dispatchers. The current design uses machine-local samples and per-wave sizing. Each probe cleans up its own terminal or pane.

## Consequences

The hooks apply only on jake1 with the work-Mac profile. Codex requires review of the new hook registrations. Operators can tune thresholds and the per-agent allowance without editing the hooks. Reserve and slot counts estimate usable headroom from a momentary reading. A Woodrow build on jake2 peaked at 1.00 GiB for install, 3.01 GiB for typecheck and 2.22 GiB during a serial unit-test sample, measured as aggregate process-group RSS. The 4 GiB per-agent allowance rounds up from those observations. The host guard checks explicit workspace command targets, so use a literal host ID for memory-gated dispatch.

## References

- [Work Mac placement instructions](../instructions/machine/work-mac.md)
- [Hook configuration and memory probe](../hooks/README.md#fanout-host-guardpy)
- [Instruction profile runbook](../docs/instruction-profiles.md)

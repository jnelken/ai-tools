# Agent roles in Codex

`researcher`, `ui-hygiene`, and `implementer` have native definitions in this directory. They inherit the parent session's tool access, sandbox, and approval policy. The read-only roles have instructions to avoid writes.

The following Claude roles have no runnable Codex definition. When Jake asks to bring one over, use its maintained source and check the provider-specific dependencies before installing an adapter.

| Role | Maintained source | Porting work |
|---|---|---|
| `claude-reviewer` | [Claude reviewer](../claude-reviewer.md) | Keep the independently launched Claude review and its existing structured findings contract. |
| `codex-reviewer` | [Codex reviewer wrapper](../codex-reviewer.md) | Preserve the single independent Codex review pass and normalized output. Avoid recursive agent launches. |
| `ops-investigator` | [Operations investigator](../ops-investigator.md) | Verify an equivalent to its Claude read-only hook and the inherited Datadog, Koyeb, and GitHub access before exposing it. |
| `prod-reader` | [Production reader](../prod-reader.md) | Verify the audited read-only query entry point, tenant scoping and aggregation requirements before exposing it. |

Use the [profile maintenance procedure](../../skills/instruction-profile-maintenance/SKILL.md) for any future installer or runtime change. These entries describe porting work; they confer no production or delegation authorization.

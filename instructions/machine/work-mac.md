# Work Mac

Concentro repositories are checked out under `~/code`; the Superset/sswt rules above apply there. Reserved for work-Mac-only facts; permissions still come from the target repository's classification.

### Offload agent work to jake2

**Applies on jake1** (`hostname -s`). On jake2, run assigned work locally and skip further remote dispatch.

jake1 is for human-led work. jake2 is the agent host. Keep light read-only lookups on jake1 and send heavy agents to jake2 through Superset. Heavy work includes installing dependencies, running typechecks or tests, adding a worktree, running a dev server, and using a browser.

- Check `superset hosts list` for jake2 `online: yes`. Check that `superset projects list --host 5f5aff3dec6113da62545abf567f8d10` includes the repo.
- Pass `--host 5f5aff3dec6113da62545abf567f8d10` on every jake2 create. Use one workspace per agent. See `~/.claude/instructions/superset-workspaces.md` (“Remote Host (jake2)”) for branches, briefs and watching.
- If jake2 is offline, try `superset hosts wake jake2 --yes`. If the host remains unavailable or the repo is missing there, report the reason, check local headroom and run at most one heavy agent at a time on jake1. For a local workspace pass `--host 896a8c9f35f5ec59973774b4262feb71`.

#### Memory guardrails

- Before each jake2 wave, run `host-mem check --host jake2`. Launch up to the reported `slots` and re-probe between waves. The create hook requires a reading under two minutes old. A known reading with zero slots means wait for capacity. An unknown reading passes with a warning. In that case use a single agent and recheck before dispatching more.
- jake2 enters a hold at 90% used. Use `host-mem wait --host jake2` under a Monitor until it falls below 80%, then size the next wave from a fresh reading. Keep queued heavy work on jake2 during the hold.
- On jake1, stop launching new agents at 90% used or macOS warning or critical pressure. Use `host-mem check --host local` to check headroom before trying again.
- Claude Agent and Workflow and Codex spawn hooks deny heavy in-process work. For an approved local fallback with headroom, put `fanout-local-ok: <reason>` on its own line in the readable brief. For an opaque Codex brief, use a single local Superset workspace with an explicit host. A Bash command can bypass the workspace check with `# sswt-host-ok`.

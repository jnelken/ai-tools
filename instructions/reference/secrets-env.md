Loaded on demand from `instructions/development/work.md` — read before pulling, rotating, moving or writing an env-var secret.

## Secrets and `.env` files

1Password Environments are authoritative for migrated variables. The Concentro `ENV` vault still holds unmigrated entries. Page logins stay in `Engineering`.

- **Worktrees and agent hosts use local, git-ignored `.env` files.** Put each value in the `.env` of the repo that reads it. Company-wide scripts and automations use `internal-tools/.env`, or `folio-platform/.env` for platform and observability tooling.
- **API onboarding on an agent host:** retain the normal API `.env` baseline. Jake runs `api-env-onboard prepare` on his workstation to sync the mapped `[local] api` values for one hour. Run an API command as `api-env-onboard run -- <command>` to inject those values over the baseline. Refresh from the workstation when they expire.
- **On Jake's workstation**, use `op run --environment <local-jake-id>,<local-api-id> -- pnpm dev` for API, or `mise exec -- op run --environment <local-jake-id>,<local-woodrow-id> -- pnpm dev` for Woodrow. Running mise first keeps Woodrow's pnpm shim from overriding injected values. The last Environment supplies overlapping names.
- **On an agent host (jake2, any Mac driven remotely), never run `op`.** The approval needs Touch ID at the keyboard and an unlocked screen, so the call only times out, and asking Jake to approve it there cannot work. `dotfiles-role` says whether a Mac is an agent host; a `bin/op` shim on `PATH` blocks the call there and prints these steps. Instead:
  1. On Jake's workstation, run `zsh-secrets scratch pull <NAME> [<NAME>...]`. It reads mapped names from 1Password Environments (CLI 2.42.0 or newer), and unmapped names from `ENV` during migration. Add `--environment '<name-or-id>'` for names with distinct sources. A failed read leaves the whole batch unstored. `--ttl` changes the 7d default. Jake approves any desktop prompt.
  2. The agent, on the host, once `zsh-secrets scratch ls` shows `<NAME>`: `zsh-secrets scratch put <repo>/.env <NAME>`, or `zsh-secrets scratch exec --only <NAME> -- <cmd>` to inject it into one command without a file.
  If the value is not in scratch yet (`put` and `exec` say so and print the `pull` command), stop and ask Jake to run step 1 with the exact names. Do not retry `op` or loop on a timeout.
- **Between Macs:** use `scratch pull NAME` for a 1Password value or `scratch set NAME` for a value already in hand. Use `scratch put` or `scratch exec` on the receiving Mac. Shell-wide keys live in `~/.zsh_secrets`, synced by `zsh-secrets push` and `pull`.

# ADR 0008: Sleep-disabling helpers go through sleep-guard

- **Status:** Accepted
- **Decision date:** 2026-12-14

## Context

`agenton` and dotfiles' `keepawake` run `sudo pmset -a disablesleep 1` so agents keep working with the lid closed. That flag greys out Apple menu → Sleep, ignores lid-close, and survives reboots. Both helpers restored it from the caller's own shell: `agenton` only on Ctrl+C or timer end, `keepawake` from a background subshell. A closed terminal, a `kill`, a crash, or a sudo ticket that expired before the final restore left the flag on. On 2026-12-14 the Mac had `SleepDisabled 1` with no helper running, and Sleep was unclickable until Jake cleared it by hand.

## Decision

`bin/sleep-guard` is the only way the helpers turn the flag on or off.

- `sudo sleep-guard arm N` sets the flag, writes a root-owned deadline file under `/var/db/sleep-guard`, and starts a detached root watcher that restores sleep at the deadline, independent of the caller's terminal and sudo ticket. `off` stops the watcher and restores now.
- `sudo sleep-guard install` adds a root-owned copy at `/usr/local/libexec/jake-agents/sleep-guard.sh`, a root-owned named Mach-O trampoline `sleep-guard` beside it (compiled from dotfiles' `libexec/jake-agents/spawnwait.c`, per the named-trampoline rule of 2026-12-15, so Login Items shows "sleep-guard" instead of "sh"), and a LaunchDaemon that runs `tick` at boot and every 30 minutes. `tick` clears an expired deadline, and clears a flag with no deadline once it has been seen for 4 hours (the catch-all for a flag set by hand or by an old helper; with a 30-minute interval that is 4h to 4h30m after it first appears).
- `agenton` also traps HUP and TERM, refreshes its sudo ticket each minute, and ends early when no agent has been busy for `AGENTON_IDLE_MINUTES` (default 1): it restores sleep and runs `pmset sleepnow`.

## Alternatives considered

- **Keep per-helper reverts and just add traps.** Fixes closed tabs but not an expired ticket or a crash, and the two helpers keep drifting apart.
- **Run the LaunchDaemon from `~/.ai-tools`.** The daemon runs as root with no password, and that directory is writable by Jake's user, so a script there is a root-escalation path. The installed copy is root-owned instead. It is a copy, an exception to the symlink rule, and re-running `install` refreshes it.
- **`caffeinate -s` instead of `disablesleep`.** Does not hold the Mac awake with the lid closed on battery, which is the point of `agenton`.
- **A daemon only, no per-call deadline.** Clears a stuck flag only after the fallback window, so a closed tab would still cost hours of unwanted wake time.

## Consequences

- The deadline-based timer works without the daemon; the daemon only covers reboot and power loss during a window, and a flag nothing owns.
- Install needs `clang` and dotfiles' `spawnwait.c`; without them it falls back to running the script directly and warns that Login Items will say "sh". The trampoline is compiled at install time from a user-editable source, so the trust boundary is the explicit `sudo install`.
- The root-owned copy does not update with ai-tools: re-run `sudo ~/.ai-tools/bin/sleep-guard install` after changing `bin/sleep-guard`'s `tick` logic.
- Idle auto-sleep trusts the busy counts. It is skipped without `jq`, and Superset-only agents are invisible when the Superset host service is down.

## References

- `bin/sleep-guard`, `skills/agenton/agenton.zsh`, `skills/agenton/tests/sleep-guard.test.sh`
- dotfiles `zsh/lib/40-functions.zsh` (`keepawake`)

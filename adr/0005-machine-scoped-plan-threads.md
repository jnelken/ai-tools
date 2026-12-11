# ADR 0005: Plan docs declare which machines can act on them

- **Status:** Accepted; implemented
- **Decision date:** 2026-12-11

## Context

`/pick-up` presents two kinds of item: entries in the gitignored `.in-progress/open.md`, and unchecked `## Open threads` items in committed `docs/plans/*.md`. ai-tools and dotfiles are checked out on both work Macs (jake1, jake2) and personal machines (JMIV, OMEN). Their plan docs therefore reach every machine.

On 2026-12-11 a `/pick-up` on jake1 offered five ai-tools plans as decisions: restart Slackagent, watch a live advance-roadmap run, check the roadmap rollout, and others. None of these can run on a work Mac. advance-roadmap, unblock-roadmap and jnelken-linear are in `install.sh`'s `PERSONAL_ONLY` list, and Slackagent lives in the personal code dir.

The same plans hold threads that do apply on work Macs. `quota-attuned-fanout.md` mixes advance-roadmap batch threads with agent-budget ledger threads, and the `agent-budget-gate.py` hook runs on jake1.

## Decision

- **Plan line.** A plan names the machines that can act on it with a preamble line: `> **Machines:** personal — <why>`.
- **Thread tag.** A single thread can override that line with a leading tag: `[work]`, `[personal]` or `[on <host>]`.
- **Values.** `work` matches `work-mac`. `personal` matches any `personal-*` machine. Any other value matches the short hostname or the ADR 0002 machine id. Untagged means every machine.
- **ai-tools and dotfiles only.** They are the only repos checked out on both kinds of machine. The script filters only when the repo's origin is `jnelken/ai-tools` or `jnelken/dotfiles`; plans in other repos and harness plans (`~/.claude/plans`, already per-machine) are listed whole, tags or not.
- **Filtering in code.** `skills/pick-up/scripts/plan_threads.py` collects the threads and drops those scoped elsewhere. `/pick-up` and its sweep take this list as the complete set and never mention the threads it omits, following ADR 0003's principle that code does the filtering, not prose.
- **Machine identity.** It comes from `agent_profiles.machine()` (ADR 0002). An unconfigured Mac falls back to dotfiles' `is-personal-machine`, the same predicate that gates `PERSONAL_ONLY` installs. A machine that still can't be classified sees everything.
- **First tags (same change).** The advance-roadmap and Slackagent plans are scoped `personal`, the internal-tools PR-review plan `work`, and quota-attuned-fanout's batch threads OA1–OA5 `[personal]`.

## Alternatives considered

- **Move personal plans into `docs/plans/personal/`.** A folder boundary, like ADR 0003, would need no parser. It was rejected because the scheduler archives `docs/plans/roadmap-next-iteration.md` by its path, and briefs link plan paths. Mixed plans also need scope on individual threads.
- **Scope by hostname only.** Rejected because personal Mac hostnames are unreliable ("Mac" or "JMIV"), and `work`/`personal` covers most cases.
- **Leave plans alone and tag only `.in-progress/open.md` items.** That folder is per-machine and uncommitted, so an item hidden there never reaches the machine that can act on it. Jake deferred that case. If it comes up, the answer is a committed inbox for ai-tools/dotfiles, not personal Linear: work Macs have no jnelken Linear credential.

## Consequences

- A misspelled scope value hides a plan or thread on every machine. A tag written in another repo is inert, so a fork or a new dual-machine repo needs the origin pattern widened. Writers are told to leave anything uncertain untagged.
- The scheduler's archive edit of `roadmap-next-iteration.md` still matches, because the Machines line sits before `## Status` and those threads carry no tag.
- Close-out's accounting of threads this session touched is unchanged. A session only touches threads it can act on.
- `skills/pick-up/public/SKILL.md`, the portable kit copy, is unchanged. It has no machine identity to filter on.

## References

- `skills/pick-up/scripts/plan_threads.py` and `test_plan_threads.py`
- `skills/pick-up/SKILL.md`, step 2 and Sweep mode
- `instructions/reference/plan-files.md`, "Running planning docs"
- ADR 0002 (machine layer), ADR 0003 (`.in-progress/` folder)

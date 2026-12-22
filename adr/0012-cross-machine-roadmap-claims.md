# 0012. Cross-machine advance-roadmap claims on GitHub

- **Status:** Accepted
- **Decision date:** 2026-12-22

## Context

advance-roadmap ran on one machine (JMIV, the personal Mac). Its scheduler, work queue, leases, inflight
pids and run folders all live on that machine's disk. When the Mac was in for repair (Dec 15 to 20),
nothing shipped. Jake wants OMEN (the personal PC, under WSL) to run roadmap work too, independently of
JMIV, as the first step toward spreading the work across more machines.

## Decision

Each personal machine runs its own scheduler on its own clock (10:30 and 15:30 entry points). Workers
never leave the machine that planned them: Paradev workspaces stay `--local`, and every existing lock and
lease stays machine-local.

The only shared state is one claim per repo, the ref `refs/roadmap/claim` in that repo's GitHub origin
(`automations/advance-roadmap/lib/claims.py`):

- **Claim:** before creating a workspace, `run.sh` pushes a parentless commit with an empty tree whose
  message carries JSON (host, item, branch, stamp, start and heartbeat times, ai-tools commit, format
  version). A plain push cannot overwrite an existing ref, so when two machines race, GitHub accepts one.
  The loser records `skipped-claimed` and keeps its plan.
- **Heartbeat:** every 15 minutes while the worker runs, a child commit (a fast-forward).
- **Release:** delete the ref with `--force-with-lease` against the commit this host holds, once the item
  is settled. A timeout or interrupted worker keeps the claim, so only its machine resumes it.
- **Takeover:** a claim with no heartbeat for 48 hours may be replaced, again with `--force-with-lease`
  against that exact stale commit, so only one machine wins.
- **Format:** a scheduler that reads a newer claim format than it knows stops instead of guessing.

One machine per repo: the batch skips any repo another host holds a live claim on. With claims on
(`ADVANCE_ROADMAP_CLAIMS=1`), a machine runs one thread at a time and releases at most
`ADVANCE_ROADMAP_CLAIMS_DAILY_CAP` work items a day (1 for the pilot). Both machines spend the same
provider accounts freely; a run that hits a quota limit resumes from its checkpoint. Every run record
names its `host`.

Piloting rule (Jake, Dec 22): a significant change to the advance-roadmap workflow starts at a hard cap of
one item per machine per day, and moves to a quota-based daily amount only once the pilot has proven out.

## Alternatives considered

**One scheduler on JMIV driving OMEN as a remote worker** (`--host` workspaces, host-tagged inflight
leases, results pulled back over the tailnet). Less shared state, but a Mac outage still stops every run,
and pids, logs and settlement have to cross machines. It doesn't extend past two machines cleanly.

**A lease service on JMIV over the tailnet.** Puts the Mac back on the critical path for OMEN.

**A hosted key-value store.** Atomic, but adds a service, credentials and a dependency outside GitHub,
which both machines already reach for every PR.

**Linear as the claim store.** Its updates aren't compare-and-swap, so two machines could both win.

## Consequences

- Each machine keeps its own dashboard, work queue and Slack summary (through its own verified
  Slackagent client; SAFETY.md is unchanged). A combined view is later work.
- A repo held by a machine that died stays blocked for up to 48 hours.
- Two machines double the work in flight against the same provider quotas.
- GitHub must accept pushes to `refs/roadmap/*`; a ruleset that blocks them makes every claim fail
  closed (`skipped-claimed`, plan kept).
- Claims are off by default. A machine turns them on with `ADVANCE_ROADMAP_CLAIMS=1` or the switch file
  `~/.claude/automations/advance-roadmap/claims.on`. Every scheduler that shares a repo set must have
  them on, or it will ignore the other machines' claims.
- OMEN runs the batch from a systemd user timer (`automations/advance-roadmap/systemd/`), installed by
  `install-linux.sh`, which resolves the CLIs and always turns claims on. The scripts fall back to the
  CLIs on PATH when the macOS defaults don't exist.
- A newer machine starts with few checkouts. With `ADVANCE_ROADMAP_REPO_SYNC=1` (set by
  `install-linux.sh`), `lib/repo_sync.py` clones, before each batch, every jnelken repo that isn't
  archived or a fork, has ROADMAP.md or docs/plans/ (or is listed in `ADVANCE_ROADMAP_SYNC_REPOS`), and is
  missing locally. It then runs the repo's `.roadmap/setup`, or the setup its lockfile implies. Existing
  checkouts are never touched; failures land in `repo-sync.json` and don't stop the batch.

## References

- Plan: "OMEN as an advance-roadmap worker: plan" (Claude Doc, Dec 22)
- `automations/advance-roadmap/lib/claims.py`, `tests/test_claims.py`
- `skills/advance-roadmap/SKILL.md`

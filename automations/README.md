# Automations

Private automations `paradev` and `tailnet-index` live in the private dotfiles repo under `automations/`, not here.

Scheduled headless `claude -p` runs, launched by macOS `launchd` on my machines.
`install.sh` symlinks each automation's script(s) into `~/.claude/automations/<name>/`,
but **launchd plists are not auto-loaded** — paths/usernames can differ
per machine, and you don't want a stray automation running immediately on a fresh
checkout. Wire it up manually per machine:

```bash
ln -s ~/.ai-tools/automations/<name>/<plist>.plist ~/Library/LaunchAgents/
# Preserve an existing local plist before replacing it; customize paths in maintained source.
launchctl load ~/Library/LaunchAgents/<plist>.plist
```

**Named trampoline (hard rule):** `ProgramArguments[0]` must be
`~/.local/libexec/jake-agents/<short-name>`, never `python3`/`bash`/`node`/`uv`.
Add the agent to `dotfiles/libexec/jake-agents/manifest.json`, run
`sync-jake-agents.sh`, then point the plist at the trampoline. See
`~/.claude/instructions/launchd-named-agents.md`.

Each automation keeps its own `logs/` locally under `~/.claude/automations/<name>/logs/`
— a real directory outside the deploy clone, which is why it's runtime output and never
makes the deploy clone dirty.

## Running the tests (POSIX only)

The automations are macOS/Linux software: they use `launchd`, `fcntl`/`os.killpg` and POSIX shell.
Their test suites (`automations/*/tests`) are POSIX-only and run on the Mac. **On native Windows
(OMEN) the launchd automations are intentionally off, so do not run these suites there**: most of
`advance-roadmap`'s fail for platform reasons, not regressions. Only `punchin.py` (and its
`test_punchin.py`) is expected to work on Windows. Don't port or skip tests to make them pass there.

## Skill-backed automations

An automation is a schedule plus a skill name; nothing else. The procedure lives in
`skills/<name>/` so the same work runs on demand (`/<name>`) and unattended, and a scheduler is
interchangeable. `bin/skill-automation <skill> [--once-per day|week|month] [--force]` is the shared
runner: it runs `claude -p "/<skill> unattended" --permission-mode dontAsk` from a neutral directory.

- **Permissions** come from the skill's `allowed-tools` frontmatter. `dontAsk` denies everything that
  list does not cover, so a report-only skill lists only reads and its one script. (Frontmatter alone
  only adds approvals: without `dontAsk` the default `auto` mode lets other tools through.)
- **Success** is a line `AUTOMATION_RESULT: ok ...` in the skill's output, written under its
  "Unattended contract" section. Anything else leaves no marker, so the next trigger retries.
- **Runtime files** live in `~/.claude/automations/<skill>/{logs,state,cwd}`, outside the deploy clone.
- **Skill-backed so far:** `downloads-desktop-cleanup` (Mondays 11:56 AM; `touch ~/.claude/automations/downloads-desktop-cleanup/state/dry-run` for a no-move run), `instruction-audit`, `wrapup-repos`, `weekly-standup` (Mondays 6:54 AM and Wednesdays 1:54 PM ET (posts near 7:00 AM and 2:00 PM), `--once-per day`, posts the two 15-second bullet lists to `#sandbox-jake`; install the plist on one Mac only: `ln -sf ~/.ai-tools/automations/weekly-standup/com.jake.weekly-standup.plist ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.weekly-standup.plist`).
- **Prompt-backed, no skill:** `decisions-audit` (weekly audit of Jake's replies to Decisions blocks, run per Mac because memex only sees local sessions). Its `run.sh` runs `claude -p` with an explicit `dontAsk` allowlist, sets `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0` so the Workflow can outlast headless's 10-minute background cap, and saves stdout as the report (headless `Write`/`Edit` rules did not apply).
- **Script-backed (no model), for work that is not a skill:** the code stays in `automations/<name>/` and
  the plist runs `bin/script-automation <name> <script>`, which sets the PATH launchd lacks, logs to
  `~/.claude/automations/<name>/logs/<script>.log` (or prints when stdout is a terminal) and runs the
  script with `python3 -I`. `pr-review-batch`, `reap-sswts` and `sparky-repins` are script-backed; their `run.sh` is a
  one-line wrapper around the runner, kept as the stable entry point that `post-pr` and
  `pr-review-gaps` call. A 5-minute flusher stays out of `claude -p` on purpose: that would be a
  model session per run.
- **Neither yet:** `machine-status` and `sswt-board` (servers) and `advance-roadmap` (a scheduler with its own queue).
- **A skill's `allowed-tools` also applies when it runs on demand.** It only adds approvals, so a broad
  list (`wrapup-repos` allows all of `Bash`) pre-approves those tools for the whole interactive run too.

## `advance-roadmap`

The orchestrator and worker share the [owner defaults for unattended roadmap work](../skills/advance-roadmap/SAFETY.md#owner-defaults-for-unattended-roadmap-work).
They cover when automated checks are sufficient, when a check needs a person, how to stage a
rollout, and how to handle existing uncommitted work. Update the defaults there when Jake
adopts guidance from a weekly Slackagent blocker review.

### Daily scheduler health check

`com.jake.advance-roadmap-health` audits the previous local calendar day at **8:15 AM**
and on load. It runs only on `personal-mac` (the agent-profiles machine name, or
`is-personal-machine` on an unconfigured Mac) and exits without a report or post anywhere else. It summarizes dated scheduler log events and recorded attempt outcomes with
Opus, falling back to GPT-6.2 Sol. Models receive counts and the outcome of the recovery
check. The audit probes current Linear snapshot or workspace service failures and requests
an early normal scheduler tick when the input recovers. It preserves holds, quota checks,
and concurrent scheduler changes. Other failures go in the report for follow-up.

Open `~/.claude/automations/advance-roadmap/health/` for dated reports. The file named for
the audit date doubles as the once-a-day completion marker. Scheduler logs written before
timestamps were added cannot reliably be attributed to a day. Run
`python3 ~/.claude/automations/advance-roadmap/health_audit.py --dry-run` to see yesterday's
counts without a model call or recovery action.

After writing the report, the audit posts a short summary (counts, the recovery check and the
model's review) to the roadmap Slack channel (`#eng` by default) through the same verified
personal Slackagent client as the batch summaries (`lib/post_health_audit.mjs`). The outcome is
saved as `slack` in the day's report. Set `ADVANCE_ROADMAP_HEALTH_SLACK_CHANNEL` to post
elsewhere, `ADVANCE_ROADMAP_HEALTH_SLACK=0` or `--no-slack` to skip the post. A failed post never
fails the audit. A daily Claude routine reads this post with `#eng` and `#agent-blockers`.

To enable it after installing ai-tools:

```sh
ln -s ~/.ai-tools/automations/advance-roadmap/com.jake.advance-roadmap-health.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.advance-roadmap-health.plist
```

### Roadmap batches

Two finite batches every day at **10:30 and 15:30 local time** (Eastern on Jake's Mac), starting
with `daily_batch.py`. It queues direct-child personal repos, excluding `.noroadmap`,
non-`jnelken` origins, aliases, and repos with a worker still in flight. Each repo gets
its own read-only planner, scoped to **one actionable ticket/roadmap item**, with one thread
per repo by default. Extra threads require an explicit override.
The existing clean-tree, live-session, directive, dependency, and review gates still apply.
When a repo has no actionable item, its planner reports that and stops (Step 2d). There is no
code-health or hygiene fallback; `run.sh` refuses a `code_health` plan.

All planners finish before implementation begins. Ready plans are persisted and wait at
a disk barrier; the controller releases workers together, up to the concurrency limit.
Each worker uses the existing Superset workspace, verification, cross-model review, and
PR merge flow. A repo's finished slot never queues another ticket from that repo.

### Durable recovery and dynamic scheduling rollout

`lib/workqueue.py` keeps stable work identities, attempts and bounded phase checkpoints in
`~/.claude/automations/advance-roadmap/workqueue.sqlite3` (SQLite WAL, full synchronous commits).
The existing pending-plan files remain compatibility projections and migration sources. Only
existing pending assignments authorize recovery during migration; an old failed log does not
revive deliberately parked work. Historical attempts retain assigned and reported repo separately.

Saved work no longer disappears after 36 hours or two retries. Those thresholds request revalidation
of the ticket, branch and existing PR/merge instead. Unsafe repos are held without losing their plan.
Checkpoints preserve next actions, session IDs and artifact pointers across providers; a changed
HEAD marks test/review evidence invalid while retaining findings for rechecking. Workers currently
use checkpoint-based continuation; native CLI session reattachment is not assumed to work.

The dashboard's **Work queue and continuation** panel shows phases, waiting reasons, eligibility
decisions and unrouted Linear issues. Relevant human replies/directives reopen a held assignment
for revalidation; an explicit release is also available without an agent:

```sh
python3 ~/.claude/automations/advance-roadmap/lib/workqueue.py status
python3 ~/.claude/automations/advance-roadmap/lib/workqueue.py unblock <work-id> --reason 'What changed'
```

`com.jake.advance-roadmap-shadow.plist` invokes `scheduler.py` every 15 minutes. **Default mode is
shadow:** it makes no model calls and dispatches no workers. It imports completed records,
reconciles surviving workers using PID birth times, refreshes a cached Linear snapshot at most
once per 15 minutes and records proposed eligibility decisions. An idle tick never launches a model.
No-work caches depend on launch-time inputs, so late completions cannot make newer inputs look
already triaged. Unrouted tickets remain on the dashboard instead of invalidating every repo;
explicit repo directives and cross-repo dependencies are preserved.

The active 10:30 / 15:30 job retains live authority during the seven-day shadow period. Trial and
expansion commands are gated by actual saved observations, not just a configuration switch:

```sh
python3 ~/.claude/automations/advance-roadmap/scheduler.py --status
# After seven days of fresh shadow observations without false skips/errors:
python3 ~/.claude/automations/advance-roadmap/scheduler.py --promote <repo-one> [repo-two]
# After a measured seven-day trial meets the efficiency/completion checks:
python3 ~/.claude/automations/advance-roadmap/scheduler.py --expand
# Restore legacy dispatch while preserving queue/checkpoints:
python3 ~/.claude/automations/advance-roadmap/scheduler.py --rollback
# Begin a new observation period after fixing a shadow failure:
python3 ~/.claude/automations/advance-roadmap/scheduler.py --restart-shadow
```

In trial/dynamic mode, the scheduled job excludes those repos. The new controller shares its kernel
lock and budget leases; it never runs beside the legacy controller. It streams one item per repo
without a global planning barrier, caps all active phases at five, reserves full implementation plus
review capacity before planning, and admits at most two model attempts per repo per day, including resumptions. More frequent
ticks cannot multiply retry spending; repeated failures back off up to six hours.
Quota waits have a `not_before`; unchanged no-work inputs wait for a change or the 72-hour safety
audit. Checkpoints are updated at phase transitions and worker milestones. Dynamic attempts are
folded into the existing scheduled summary, not posted per tick. Rollback preserves all work history.

The approved rollout is enabled with `scheduler.py --enable-rollout <ai-tools-dev-checkout>`.
It automatically selects up to two eligible pilot repos with the largest measured no-work cost in the recent week
after the shadow gate passes. Expansion requires a full measured trial week with token
coverage, at least 50% fewer no-work planning tokens, no lost ships and no increased errors.
`--status` reports the baseline/trial totals and limitations; token totals are not quota percentages
or cross-provider dollar costs. Do not report the rollout complete before these observation periods
have actually passed. The execution plan stays active until then. After rollout completion, the controller moves it to
`docs/plans/archive/`, commits and pushes the move from the configured dev checkout. A dirty tree,
non-main branch or unpublished commits defer archival without touching other work. A failed push
is retried using the recorded archive commit. Rollback disables automatic promotion.

Install the shadow agent by symlinking the maintained deploy-clone plist into `~/Library/LaunchAgents/`,
then `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.advance-roadmap-shadow.plist`.
It has `RunAtLoad=false`; a bootstrap does not start a model or force a roadmap batch.
A local `session-hold.json` under the automation root pauses live dispatch and promotion without
claiming a scheduled slot; shadow observations may continue. Remove it when the implementation
session finishes, or give it an ISO-8601 `"until"` (e.g. `"2026-12-08T00:00:00-05:00"` to pause for
today): the first check after that time renames it to `session-hold.released-<stamp>.json` and work
resumes on its own. Prefer this to `quota_scheduler.py --disable`, which leaves the shadow job free to
auto-promote while the quota scheduler is off. An unloaded/disabled LaunchAgent must also be enabled and bootstrapped again.

### Schedule, concurrency, and recovery

`com.jake.advance-roadmap.plist` has two `StartCalendarInterval` entries: **10:30 AM and
3:30 PM local time**, with `RunAtLoad=false`. macOS may deliver a missed tick after waking;
a slot-specific manifest prevents starting the same slot twice. A running batch can finish
past the next scheduled time; the shared kernel lock prevents overlapping schedulers.

Carried dispatch/resume plans run first, without planning new work or expanding to extra
threads. New work starts only after those workers ship and their pending plans are cleared.
Interrupted work is resumed automatically. If a worker explicitly needs an owner decision or
access, it is parked with one question while unrelated repos continue. Test failures and merge
conflicts remain agent-owned. Existing repo/in-flight locks and worker freshness checks remain.

`ADVANCE_ROADMAP_LANES=5` caps the total number of active agents in a batch. Planning, approval,
and implementation run in sequence, so no more than **five agents at once** can be active across
those phases, including worker reviews. The controller enforces the cap for command-line and
environment overrides; use 1–5 to lower concurrency (`0`/unlimited and values over five are
rejected). Ready planners consume no model resources and free their planning slot, so a queue
larger than five still reaches the barrier. Run records are cumulative across the batch and can
contain more than five calls.
Planning times out after 30 minutes (`ADVANCE_ROADMAP_PLAN_TIMEOUT_S`); an individual
failed or skipped planner does not block the rest. Worker timeouts remain in `run.sh`.

The shared kernel lock prevents overlapping schedulers. The durable queue and selected
ticket IDs are in `~/.claude/automations/advance-roadmap/batches/YYYY-MM-DD-HHMM/batch.json`;
that directory also holds the batch's immutable Linear snapshot. Logs and lane run records
remain in the usual `logs/`, `runs/`, and `runs.jsonl` paths. Plans not implemented remain
in the existing per-repo pending-plan files for the next scheduled batch.

Quota is checked before each implementation wave. Exhaustion defers the remaining plans
and finishes the batch; there is **no 30-minute quota retry loop, refilling, chaining, or
second batch in the same scheduled slot**. A crashed controller is not automatically rerun in the same slot either:
waiting lanes exit when it disappears, while already dispatched workers can finish and
remain protected by the existing repo/in-flight locks. A failed preflight does not claim a slot; the next invocation can retry it. Legacy cadence/backoff calculations apply
only to manual `run.sh` use, not this twice-daily schedule.

Install the maintained source after committing/pushing and running `~/.ai-tools/install.sh`.
Preserve any existing local plist before replacing it, then symlink the maintained plist
and reload launchd (do this after an active legacy supervisor has finished):

```sh
ln -s ~/.ai-tools/automations/advance-roadmap/com.jake.advance-roadmap.plist ~/Library/LaunchAgents/com.jake.advance-roadmap.plist
launchctl bootout gui/$(id -u)/com.jake.advance-roadmap
launchctl enable gui/$(id -u)/com.jake.advance-roadmap
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.advance-roadmap.plist
python3 ~/.claude/automations/advance-roadmap/daily_batch.py --dry-run
```

`--dry-run` only lists candidate repos and the cap; it does not create a batch, call a
provider, or launch implementation. Test with fake providers:
`python3 -m unittest discover -s automations/advance-roadmap/tests` and
`zsh automations/advance-roadmap/tests/test-run-record.sh`.

### Slack summary

Advance-roadmap is personal only. Run and batch summaries go through the personal
Slackagent in the Forest Fam Slack workspace. If the sender or destination cannot
be verified, delivery is skipped and the run outcome stays available locally.
Work Slack accounts, Sparky, and incoming webhooks are ineligible for roadmap
notifications, including failure and fallback notices.

### Orchestrator / worker split

`run.sh` no longer runs a single write-capable Claude Opus session. It:

1. Refreshes `providers-usage.json` (`lib/usage.py` — Claude, Codex and Cursor quota probes ∪
   prior limit hits; see [Provider usage sources](#provider-usage-sources)).
2. Launches a **read-only orchestrator**: **Codex Sol high** by default, Claude Sonnet medium if Sol
   is over its gate. Sandbox / tool deny-list — triage only, no edits. A planner that prints a
   limit banner instead of a plan is recorded and the tick fails over to the next planner still
   under its gate.
3. Parses `ORCHESTRATOR_RESULT_JSON`, then dispatches `worker.sh` along
   **Codex Luna (high) → Claude Sonnet (high)**, skipping any provider over its usage
   gate and failing over on a limit banner within the same tick. Cursor remains in usage telemetry
   and reviewer routing, but is no longer routed as a worker. Worker models and efforts are
   `*_WORKER_*_DEFAULT` in `lib/models.sh`; override with `ADVANCE_ROADMAP_{CLAUDE,CODEX}_WORKER_MODEL`
   and `_WORKER_EFFORT`.
4. Records provider limits so the **next** run routes differently.

**A failed plan dispatches nothing.** When no planner returns a valid `ORCHESTRATOR_RESULT_JSON`
(every one limited, or output that isn't a plan), `run.sh` writes a `planner_error` into the
orchestrator result — `kind: quota` with the provider, its limit text and reset, or
`kind: invalid_output` with the parse error — and stops: no worker, no batch-ready signal, no
bookkeeping, no pending plan and no carried-forward verdict. A valid `blocked-no-item` /
`nothing-qualified` plan still keeps its bookkeeping.

**A refused dispatch is a failed check, not "no work".** When `run.sh` refuses a planner's
assignment (invalid or busy repo, wrong ticket, retired code-health pass, changed decision), the
result's `outcome_token` is `dispatch-rejected`. The run records that outcome with the reason as its
detail, counts it toward the error alert, and never saves it as a carried-forward no-work verdict.

Skill sources of truth: [`SKILL.md`](../skills/advance-roadmap/SKILL.md) (router),
[`ORCHESTRATOR.md`](../skills/conductor/ORCHESTRATOR.md),
[`WORKER.md`](../skills/advance-roadmap/WORKER.md),
[`SAFETY.md`](../skills/advance-roadmap/SAFETY.md).

Skip the tick only when **no orchestrator** remains (both Codex and Claude hot). Worker
exhaustion alone still lets the orchestrator report `blocked-no-item` / `nothing-qualified`.

These tokens describe selection, not an empty backlog. No-work run records include a
`backlog` assessment for the targeted repo, based on the run's complete Linear snapshot:
`unfinished`, `empty`, or `unknown`. Counts cover unfinished `repo/<name>`-labeled DEV
tickets only; missing, failed, truncated, malformed, or unscoped snapshots are unknown.
The no-work record's Slack summary includes that assessment and the planner's considered items
and blockers. The webhook fallback stays static for redaction. A second thread's no-item result
only means no independent second item qualified.

Guardrails (personal `jnelken` repos only, clean tree, no force, all-or-nothing verification)
live in `SAFETY.md`. `daily_batch.py` and `run.sh` share the single-instance lock.

### QA gate (DEV-83)

A worker's branch reaches `main` only after an independent `/code-review low` passes. The gate
sits between two worker passes, so its wait never runs inside an agent's command timeout.

1. **Build pass.** For `dispatch_worker` and `resume_worker`, `run.sh` adds `qa_gate: true` to the
   request. The worker runs Steps 3–6 (Step 5b's cross-provider review included), pushes only
   `roadmap/<slug>`, never forced, and stops at [WORKER.md](../skills/advance-roadmap/WORKER.md)
   Step 6b with outcome `ready-for-qa` plus `branch` and `head_sha`. It does not merge.
2. **Gate.** [`qa-handoff.sh`](advance-roadmap/qa-handoff.sh) runs
   [`lib/qa_gate.py`](advance-roadmap/lib/qa_gate.py) against `origin/<branch>`. The gate
   fetches the branch, requires its tip to equal `head_sha`, then runs `claude -p "/code-review low
   origin/<branch>"` headless in plan mode with `Edit,Write,NotebookEdit` disallowed. The review
   ends with a `CODE_REVIEW_VERDICT_JSON` fence. Zero findings, or nits only (`severity: "nit"`,
   recorded but not blocking), is `pass`. Any other finding is `fail`. When the final message has
   no readable fence, the gate looks for one in the review's last turn in its transcript (an
   earlier message, or a plan-mode tool call), then resumes the session once to ask for the fence
   alone (`ADVANCE_ROADMAP_QA_FENCE_FOLLOWUP=0` skips that ask). A fence found either way is
   marked `recovered_from` and judged like any other. The fence may sit on the line under its
   label, be indented, or use `~~~`.
3. **Finalize pass.** `qa-handoff.sh` reruns `worker.sh` with `mode: "finalize"` and the verdict in
   `qa`. On `pass` the worker confirms the branch is still at `head_sha`, then runs Step 7 (PR +
   merge), 7b, 7c and 8 and records `shipped`. On `fail` it posts the QA report to the ticket,
   leaves the branch on origin and the ticket's state unchanged, and records `blocked-branch-left`.
4. **Next run.** The orchestrator resumes a QA-failed branch with the latest QA report as its
   `worker_brief` (conductor [ORCHESTRATOR.md](../skills/conductor/ORCHESTRATOR.md), *A branch the
   QA gate failed*). The resume gets a fresh gate.

Both dispatch paths call the handoff: the direct `worker.sh` path right after the worker returns,
and the Superset launcher before it writes `worker.exit`, so `run.sh` waits for finalize either
way. `ready-for-qa` never reaches the ledger: if finalize leaves no valid result, the handoff
records `blocked-branch-left` itself. Outcome tokens are the existing ones, so the dashboard needs
no change.

**Fail closed.** Only an exact `pass` with `source: code_review` merges. A CLI error, a timeout, a
gate crash, or a branch that moved off the reviewed SHA is `fail` with
`source: none`. A missing or malformed fence, an expired login or a usage limit is `inconclusive` with `source: none`: no judgement was
reached, so it isn't a code failure. The verdict file keeps `review_diag` (session id, turn count,
tail of the result) to show why. Finalize also refuses to merge if Step 7 has to merge
the default branch into the reviewed code; the next run re-reviews.

**Modes** (`ADVANCE_ROADMAP_QA`):

| Value | Behavior |
|---|---|
| `off` (default) | the old single pass: the worker merges at Step 7 with no gate |
| `review` | the gate above, set with `ADVANCE_ROADMAP_QA=review` |

Any other value runs the review gate and logs that the mode isn't implemented. GrokBot was
planned as a first reviewer and has been dropped.

**Round cap.** The third failed review of the same branch (`ADVANCE_ROADMAP_QA_ROUND_CAP`, default
3) becomes a `pass` with `round_cap: true`: finalize merges and files the blocking findings as
follow-up tickets, unless one is a security or data-loss risk. Gate errors (`source: none`) never
count toward the cap.

**Other env vars:** `ADVANCE_ROADMAP_QA_REVIEW_TIMEOUT_S` (review timeout, default 1200),
`ADVANCE_ROADMAP_CLAUDE_REVIEW_MODEL` and `ADVANCE_ROADMAP_REVIEW_EFFORT` (shared with
`review.sh`; defaults `claude-opus-5`, `low`), `ADVANCE_ROADMAP_CLAUDE_BIN`.

**Where to look:**

- Run log: `=== qa verdict=<pass|fail|inconclusive> source=<code_review|none> ===` and
  `=== qa finalize exit=… outcome=… ===`.
- `$ROOT/qa/<stamp>.json`: the verdict (repo, branch, head_sha, linear_id, findings, reason).
- `$ROOT/runs/<stamp>/`: `qa-verdict.json`, `qa-gate.log`, `worker-result-ready-for-qa.json`,
  `worker-request-finalize.json`.

Tests: `tests/test_qa_gate.py`, `tests/test-qa-handoff.sh`, `tests/test-review-log.sh`,
`tests/test-worker-gate.sh`.

### Run memory

One file per repo in the Claude memory dir's `advance-roadmap-runs/` (ledger of each repo's last 10 runs
plus notes), written only through [`lib/runmemory.py`](advance-roadmap/lib/runmemory.py), which locks the
directory and rewrites atomically so concurrent runs can't lose each other's rows. `has-stamp` is what
Step 0 uses to tell a finished run from a killed one.

### Follow-ups (report + tickets + repair + analyst — DEV-242)

[`followup.py`](advance-roadmap/followup.py) reports what a finished run's records prove went wrong
(deterministic recognition tests in [`lib/followscan.py`](advance-roadmap/lib/followscan.py)).
Slice 3a added Linear ticket **recovery, dedupe, deferral helpers and close** via
[`lib/followticket.py`](advance-roadmap/lib/followticket.py) (CLI only, never MCP). Slice 3b wires
**repair** through [`lib/followrepair.py`](advance-roadmap/lib/followrepair.py): a delegated builder
(`worker.sh` in its own workspace), independent cross-provider review (`review.sh`), PR checks,
merge at the reviewed HEAD, deploy verification (fail-closed; a skipped deploy is not success), and
ai-tools install via the deploy clone's `install.sh`. `ADVANCE_ROADMAP_FOLLOWUP_REPAIR=1` enables
the loop; without it, open findings stay parked. Quota stops call `defer()` (ticket create/update).
Slice 3c adds an optional read-only **model analyst** ([`lib/followanalyst.py`](advance-roadmap/lib/followanalyst.py))
over each stage's bounded corpus: Codex then Claude, usage-gated, process-group deadlines. The
corpus is inlined into the prompt under opaque `corpus/NNN-…` labels (UTF-8 byte-capped;
`runs.jsonl` stamp-filtered; oversized rows skipped before parse) and mirrored into a stage-local
sandbox that contains only those labeled files. `run_analyst` owns provider isolation: Codex runs
read-only in that sandbox with shell/exec/browser/apps features disabled; Claude is invoked with
`--tools ""`, `--strict-mcp-config`, and an expanded denylist (no Read/Bash/WebFetch/Task/MCP).
Findings are accepted only from a successful final answer and only when every cited quote verifies
in an allowed corpus file (labels remapped to real paths for verification); rejected or unavailable
analyst output never drops deterministic findings. `ADVANCE_ROADMAP_FOLLOWUP_ANALYST=0` disables it.

| Stage | Trigger | Corpus |
| --- | --- | --- |
| **project-cleanup** | item `shipped` / `shipped-deploy-failed`, repo quiescent | run dir + review markers in the repo |
| **tooling-hardening** | batch / lone run / conductor session, after every child + cleanup finishes | those runs' rows, orch results, review logs, worker output, verdicts, follow-up blockers |

Non-shipped outcomes are never cleanup triggers. Scans are pure reads of the original files
(stamp-scoped validation for `runs.jsonl`). Tooling waits indefinitely; `status` shows age + reason.
Repo identity on tickets is the `repo/*` label (or metadata.repo), never title/body prose. Deploy
evidence for close is structured (`validation.deploy` in `{success, none}`); a skipped deploy is
never treated as success.

**Hooks.** `daily_batch.py` queues cleanup on ship, drains per repo once its threads stop, then
queues/drains the batch tooling pass (isolated: raise/hang/kill cannot change batch outcomes).
`run.sh` EXIT trap does the same for a lone chain. Conductor: see its SKILL.md. Idempotent hooks,
kernel stage claims, interrupted `running` stages resume. `ADVANCE_ROADMAP_FOLLOWUPS=0` disables;
`ADVANCE_ROADMAP_FOLLOWUP_LINEAR=0` disables Linear reads/writes.

```sh
F=~/.claude/automations/advance-roadmap/followup.py
python3 $F status [--origin batch-2026-10-14] [--json]
python3 $F drain [--repo R] [--wait-s 600]
python3 $F scan --stage tooling --origin batch-2026-10-13 --stamp 20261013-103004   # dry run
```

Tests: `tests/test_followup.py` (Oct 13 replay in `tests/fixtures/oct13`).

### Run record and failure alert

Every run — shipped, blocked, skipped, crashed — appends exactly one row to `runs.jsonl`. `run.sh`
writes it (`lib/runrecord.py append`) from exit codes it observed and two result files: the
orchestrator's and the worker's, which the agent writes to `runs/<stamp>/worker-result.json`. Both
are read only from a provider's final answer — Codex's `exec -o` file, or the `result` field of
Claude's or Cursor's JSON — never from the transcript, which echoes the prompt and the docs' valid
example fences. A planner with no final answer produced no plan, even when it printed a fence. If the
worker skips its file, `worker.sh` recovers it from a fence in that final answer and labels it
`stdout-fence`. An EXIT trap records aborts. **Nothing reads the run log to decide an outcome**; the dashboard,
`state.json` and the Slack summary all read the record, and fall back to log parsing only for
runs from before 2026-09-24.

Two consecutive `error` / `failed` / `incomplete` runs post a separate `<!here>` Slack alert and a
macOS notification, then again every 4 failures. A recovery notice requires a shipped worker
with observed exit 0 for the same repository and item (ticket, branch, or item name), and names
that work specifically. Unrelated/no-work planner results never confirm recovery; other
outstanding failures are called out. (A routine "error" summary line went unnoticed for 4.5 days
in Sep 2026.)

A run stopped by usage — the planner hit its limit, or every worker provider was over its gate or
limited — is recorded as **`quota-paused`**, not `error`. Its row carries a `quota` field (provider,
reset and cause); it neither counts toward nor breaks an error streak, and the batch supervisor
pauses that lane instead of alerting. A run that never started because its providers were already
gated (`skipped-quota`: no planner under its gate, the daily batch deferring saved plans for lack
of worker quota, or a plan approver that ran out) carries the same field. Every one of them —
planner, worker, approver, skip — comes from `usage.py quota-record --role R`, which lists every
provider in the role's full preference list with its gate state and reset, not only the providers
that lane tried, so a provider filtered out of a quota-filtered chain still shows up. The daily
batch's quota summary counts every provider a row lists as over its gate or limited, so a limit
one lane hit is reported for every repo it held back.

**Carried-forward verdicts are checked for contamination.** `lib/verdict.py` refuses to save a
no-work verdict from a run whose planner failed or whose worker hit a limit, and `verdict.py check`
discards an existing one whose source run shows a planner error, a limit banner, or an
`error` / `incomplete` / `quota-paused` outcome in `runs.jsonl`, forcing full triage. Bad verdicts
written before this check heal on the next check of that repo.

The live folder links each file individually, so a new `lib/` module needs its own link:

```sh
ln -s ~/.ai-tools/automations/advance-roadmap/lib/runrecord.py ~/.claude/automations/advance-roadmap/lib/
```

End-to-end test with fake providers: `zsh automations/advance-roadmap/tests/test-run-record.sh`.

`run.sh` regenerates `dashboard.html` after every run (including skips). The quota card shows
Claude windows plus the multi-provider routing line from `providers-usage.json`.

**Live dashboard with one-click refresh.** `serve.py` serves the page at
<http://127.0.0.1:8421/> (localhost only). Its **↻ refresh** button runs `usage.py refresh`,
takes a fresh Linear snapshot into `live-snapshot.json`, and rebuilds the page — about 15s. It
skips the usage and Linear steps while a run holds `run.lock`, since the run refreshes both
itself. Opened as `file://`, the button just points you at the server. Install it once:

```sh
cp ~/.ai-tools/automations/advance-roadmap/com.jake.advance-roadmap-dashboard.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.advance-roadmap-dashboard.plist
```

Server log: `~/.claude/automations/advance-roadmap/logs/dashboard-server.log`.

**Phone access over Tailscale.** The dashboard is reachable from any device on this Mac's
tailnet at `https://<this-mac>.<tailnet>.ts.net/roadmap` while the Mac is awake — private to
the tailnet; do **not** use Tailscale Funnel. `serve.py` stays bound to loopback and Tailscale
Serve proxies to it, so the server is never itself exposed:

```sh
tailscale serve --bg --set-path /roadmap http://127.0.0.1:8421
```

↻ refresh works from the phone too. Two things make that true, and both look removable until
you try it on a phone: `_allowed()` accepts a `*.ts.net` Host/Origin (loopback-only would 403
every tailnet request), and the button resolves `refresh` against `document.baseURI` rather
than posting to an absolute `/refresh`, which the `/roadmap` prefix would otherwise miss.

Turn tailnet access off with `tailscale serve reset`. That leaves the local server running on
`127.0.0.1:8421`.

The 10:30 and 15:30 batches stay separate from the Sunday 02:45 `wrapup-repos` schedule.

### Token accounting

Every model call a run makes appends a line to `runs/<stamp>/model-usage.jsonl` (`lib/tokens.py`):
the orchestrator (`run.sh`), the worker (`worker.sh`) and each reviewer (`review.sh`, tagged with its
review round). `runrecord.py` folds them into the `tokens` field of the run's `runs.jsonl` row — one
entry per (step, review round, model) — and the dashboard shows them per run (drawer) and per model
over 24h / 7d / all tracked runs. Nothing here gates routing.

| Provider | Source |
| --- | --- |
| Claude | `--output-format json` → `modelUsage` (per model, subagents included, plus list-price cost); `tokens.py` turns the JSON back into plain text so the limit-banner grep and fence extraction are unchanged |
| Codex | the rollout under `~/.codex/sessions` matching the `session id:` header (full in / cached / out split); falls back to the closing `tokens used` total |
| Cursor | `--output-format json` → `usage`. Reports the Auto pool, not the model it routed to |

`total` = new input + cache writes + output; cache reads are kept apart (they dwarf the rest and bill far
lower). Runs before this was added have no token data. Codex subagent rollouts are not summed.

### Provider usage sources

`lib/usage.py refresh` reads live quota for every provider before routing, so a hot provider is
skipped *before* a run hits its limit. Every probe is best-effort and returns nothing on failure;
the observed-limit-hit path (`record-limit`, parsed from CLI output) stays as the fallback, and a
provider with no reading at all is available with gate state `unknown` until it hits a limit.

The same gate applies to **every role**: the planner (`run.sh`, `planapproval.py`), the worker
(`worker.sh` checks each provider before trying it, an explicit `--providers` list included, and
exits 3 when none remain) and the reviewer (`review.sh`). Check one by hand with
`usage.py gate --role orchestrator|worker|reviewer|approver --provider P` (exit 0 available, 3 gated; any other code is a usage.py failure, which never blocks).

| Provider | Source (in order) | Gate |
| --- | --- | --- |
| Claude | `~/.claude/state/claude-usage.json` (statusline) | 5h ≥ 70% or 7d ≥ 90% while that window is unexpired, or an observed limit hit until its reset |
| Codex | 1. short-lived `codex app-server` → `account/rateLimits/read` (fresh, ~1s) · 2. newest `token_count.rate_limits` in `~/.codex/sessions/**/rollout-*.jsonl` (as fresh as the last Codex turn; never overwrites a newer stored reading) | 5h ≥ 70%, 7d ≥ 90%, or `rateLimitReachedType` set while a window is unexpired |
| Cursor | `POST api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage` with the Agent CLI's Keychain token (`cursor-access-token` / `cursor-user`) — the RPC behind the CLI's own `/usage` | the pool the role draws from ≥ 100%: `autoPercentUsed` when that role's model (`ADVANCE_ROADMAP_CURSOR_WORKER_MODEL` / `ADVANCE_ROADMAP_CURSOR_REVIEW_MODEL`) is `auto` (default), `apiPercentUsed` otherwise; clears at `billingCycleEnd` |

Thresholds are env-overridable: `ADVANCE_ROADMAP_MAX_FIVE_HOUR_PCT` (70),
`ADVANCE_ROADMAP_MAX_WEEKLY_PCT` (90) and `ADVANCE_ROADMAP_MAX_CURSOR_PCT` (100).

Only the `codex` limit id is read (the separate `base_model_inference` / gpt-reserve pool is
ignored). A window whose reset time has passed counts as 0% even without a fresh probe.

Limit banners carry their reset as relative time ("in 2h 13m") or a clock time ("5pm",
"11:50 AM (America/New_York)"); a clock time already past rolls over to the next day.

Reproduce (read-only, writes nothing, exit 1 if any provider returned no data):

```sh
python3 ~/.claude/automations/advance-roadmap/lib/usage.py probe --provider all
python3 ~/.claude/automations/advance-roadmap/lib/usage.py show   # stored state + history
ADVANCE_ROADMAP_USAGE_PROBES=0 …/usage.py refresh                 # limit-hit fallback only
```

Tests: `python3 -m unittest discover -s automations/advance-roadmap/tests`.

Nothing sensitive is persisted: the Cursor token lives only in memory for one request, and only
whitelisted numeric/timestamp fields reach `providers-usage.json` (no email, no reset-credit ids).

Tried and rejected: `codex /status` (interactive TUI only); `agent about|status --format json`
(plan tier and auth state, no usage).

Limitations:

- **The Cursor RPC is internal and undocumented.** It can change with any Agent CLI update; the
  probe then returns nothing and routing falls back to limit hits.
- **Ignore Cursor's dollar fields.** `includedSpend`/`limit`, `noUsageBasedAllowed` and a
  `displayMessage` of "You've hit your usage limit" describe the extra-usage (on-demand) budget,
  which is deliberately set to $0 with no balance. These runs live only on the subscription quota,
  which is what the `*PercentUsed` fields measure. The dollar fields are neither stored nor gated on.
- **Keychain under launchd.** The `security` lookup has a 5s timeout, so an access prompt can't
  hang a scheduled run; it just skips the Cursor probe.
- The Keychain token is the Agent CLI's; if it expires the probe gets a 401 until the next `agent`
  run refreshes it.

## `instruction-audit`

Skill-backed (see "Skill-backed automations" above): the plist runs
`skill-automation instruction-audit --once-per month` and the work lives in
[`skills/instruction-audit`](../skills/instruction-audit). Monthly, report-only audit of instruction
overhead. The plist fires at 3:15 am on days 1–7 of each month; `skill-automation` skips once the
month has succeeded, so days 2–7 only cover a Mac that was off on the 1st or a failed run. On demand:
`/instruction-audit` (shows this month's report) or `/instruction-audit refresh`.

The skill's `scripts/audit.py measure` does the measuring deterministically: estimated tokens
(chars/4) for the global `CLAUDE.md`, each resolved profile fragment per target repo, the skill
listing and the memory indexes; settings counts; and a real end-to-end `claude -p` probe from a
neutral directory and from `~/code/ai-tools`, which captures what files cannot (connector tools,
plugin skills, hook context). It diffs against the previous month's snapshot. The model then ranks
duplicate, stale, situational and bloated instructions (`references/analysis.md`) and `audit.py save`
writes the report. Its tool allowlist is `Read, Grep, Glob` plus that one script, so nothing else is
edited or run.

Output lives in `~/.claude/automations/instruction-audit/`: `reports/YYYY-MM.md` (measurements plus
analysis), `snapshots/YYYY-MM.json`, `logs/`. Env: `INSTRUCTION_AUDIT_TARGETS` (colon-separated repos
to resolve), `INSTRUCTION_AUDIT_PROBE_TARGETS` (repos to probe from; work repos are not probed by
default because a headless run fires their hooks), `SKILL_AUTOMATION_MODEL`.

## `machine-status`

A read-only page of this Mac's health at `http://127.0.0.1:8423/`, mounted at `/status` on the
tailnet. Each card is one check, with its own timeout, run in parallel and cached 30 s:

- **Daemons:** `claude-rc-daemon`, `superset-host-daemon` and `crash-session-check` `status`
  (from `~/dotfiles/bin`), parsed to ok / problem / not installed, raw output collapsed.
- **Tailscale** (online, name, addresses, served pages) and **Superset** (CLI and host answering).
- **This Mac:** disk free (warns under 10%), uptime, load, power and battery, last sleep and wake,
  and what's holding the Mac awake.
- **AI providers:** each gate and usage window from advance-roadmap's `providers-usage.json`.

```sh
ln -sf ~/.ai-tools/automations/machine-status/com.jake.machine-status.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.machine-status.plist
tailscale serve --bg --set-path /status http://127.0.0.1:8423
```

Tests: `python3 -m unittest discover -s automations/machine-status/tests`.

## `sswt-board`

A read-only-by-default board at `http://127.0.0.1:8425/` (`serve.py`, stdlib only): every Superset
worktree workspace (sswt) on every online host is a card in its lifecycle column. Open it in the
Superset right-sidebar browser pane beside the orchestrator session. Root checkouts are left off.

- **Columns** come from the ordered `RULES` table in `stages.py` (first match wins): Merged, Posted +
  auto-merge (📣 badge or auto-merge), Queued for #pr-review (`<!-- pr-review-queued -->`, or
  internal-tools' `merge-queued` label), /post-pr running (`post-pr-marks` in the git dir), PR open,
  Pre-PR (a remote host's no-PR workspace), Implementing (net-new vs main or dirty), Planning.
  Sub-PRs into a trunk skip the #pr-review columns. An internal-tools PR reaches Posted
  when it has the Slack badge; its merge-queued label alone remains in Queued.
- **Needs Jake** (any column): 🙏 or 🤷 (or the retired 🛑) in the tab title, a blocked agent, a host.db permission prompt, an
  `AskUserQuestion` dialog, changes requested, or a pending `❖ Decisions` block.
- **Data:** per host `paradev snapshot`, `workspaces list` and `projects list`; per repo two `gh pr
  list` calls (open PRs with body and checks, all states without; one call with everything 502s),
  cached 60 s; local host.db, git and transcript tails; remote screen reads (`terminals read`) for
  Decisions. Recomputed in the background every 15 s; a failing host or repo is a banner and its last
  good data is reused.
- **Detail pane:** click a card or use ↑/↓ (←/→ between columns in Columns layout). It holds the full
  Decisions with letter picks (type the letter), `go` (every recommended option) and Send (Enter),
  the card's facts and its actions.
- **Actions** (`POST /api/action`, per-launch token, exact Host and Origin, refused via `*.ts.net`):
  Focus (`open superset://v2-workspace/<id>`), /post-pr and Send (`paradev terminals send` text, then
  `--keys enter`, each under a 30 s timer; refused while the agent works or once the Decisions block
  changed), Reap (`reap.py --workspace`, gates previewed first; this Mac only), Release (`release.py
  <url>`; this Mac's queue only) and Clear hold. `SSWT_BOARD_DRY_RUN=1` logs each command instead of
  running it. Actions are logged to `~/.claude/automations/sswt-board/actions.log`.
- **Overrides:** `sswt-board set <workspace|branch> <column> [--reason …] [--ttl 24h]`, `clear`,
  `list`. An override shows ✋ until the derived stage moves off what it was when set, or the TTL
  passes (`~/.claude/state/sswt-board/overrides.json`).
- **Priority stars:** the pane's Priority button (or `sswt-board star <CON-123 | owner/repo#12 |
  branch | session:<terminal id>>`, `unstar`, `stars`) stars a session, worktree, PR or ticket.
  Every card carrying it shows ★, leads its lane and tops the Priority sort; "N starred" filters to
  them. A star clears itself once its cards merge (if seen open) or are gone for 10 minutes on
  fresh host data (`marks.json`).
- **Star alerts:** when a starred card starts needing Jake, the server posts a macOS notification
  (`notify.py`, via `osascript`), once per transition; `notified.json` keeps the last poll's set so a
  restart doesn't re-alert. Dry run logs instead.
- **Snooze:** the pane's Snooze button hides a card for 1 h, 4 h, until tomorrow 9 AM, or until its
  stage changes (`snooze.py`, `POST /api/snooze`); Wake undoes it. A snoozed card wakes by itself
  when it starts needing Jake. ⋯ "Show snoozed cards" shows them dimmed with 💤.
- **Page prefs:** the last-set filters, the pill order and the display prefs (theme, Rows/Columns
  per width class, Rows sort, the ⋯ toggles) live on the server (`prefs.json`, via
  `POST /api/prefs`), not in the browser; the page gets them inlined at load. Stars, snoozes and
  prefs sit in `~/.claude/state/sswt-board/` (`$SSWT_BOARD_STATE_DIR`); dry run uses
  `*.dry-run.json`. See [ADR 0004](../adr/0004-sswt-board-server-state.md).

```sh
ln -sf ~/.ai-tools/automations/sswt-board/com.jake.sswt-board.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.sswt-board.plist
tailscale serve --bg --set-path /board http://127.0.0.1:8425   # optional, read-only
```

### Chat tab (`/chat`)

The same page with the lanes replaced by a rail of every session (**Up next** in the agent's order,
**Later**, **Everything else**) and a small chat that picks what to look at next. It opens that
session's pane; you answer there. The chat has no send path: a model turn only reorders the queue,
picks the pane and edits its own memory. The rail ignores the board's filters.

- **What it surfaces:** every card that needs you, plus idle sessions waiting on `go`/`next` (a Next
  tail or a ⬜ title). Snoozed, offline-host, working and finished cards are never surfaced. An
  answered card stays out until it asks something new.
- **No model call** for opening a pane, the next card after an answer, **Skip** (end of the queue),
  **Later** (until it asks something new) or a "which first?" pick. The model runs on a new session,
  a typed message, **Re-rank**, and when 3 or more new cards are unranked.
- **Engine** (`engine.py`): headless `claude -p --model haiku` on the signed-in session, with no
  tools, settings or transcript, in an empty temp directory, with an allowlisted environment (no API
  key). Card text is passed as untrusted data and every id in the reply is schema-constrained and
  re-checked. A failed or slow (90 s) turn says so and falls back to the board's own order.
  `SSWT_BOARD_CHAT_ENGINE=haiku|fake` forces one; dry run defaults to `fake`.
  `SSWT_BOARD_CHAT_CLAUDE_BIN` and `SSWT_BOARD_CHAT_TIMEOUT_S` override the binary and timeout.
- **"Which first?":** the model may ask it, but the small one rarely does, so the server asks when it
  doesn't. After a successful model turn during which you changed nothing, it offers the top two
  unskipped cards if they rank the same: same star, same tier, and both stopped on a dialog or failed
  turn, both needing you otherwise, or both waiting on `go`/`next`. Never once a focus is set, never a
  pair you already picked between (and no pair further down instead), and only until 20 picks are
  logged (`ASK_UNTIL_PICKS` in `chat.py`). It doesn't block the open pane.
- **Memory:** "which first?" picks are logged (`chat-choices.jsonl`), and every 10 are distilled into
  dated bullets (`chat-memory.json`, up to 40). The **Memory** fold lists them; × forgets one.
- **Local only:** `GET` and `POST /api/chat` need the page token and are refused over `*.ts.net`.

Tests: `python3 -m unittest discover -s automations/sswt-board/tests`. The browser checks
(`tests/check_ui.cjs`, which includes `check_chat.cjs`) run against a dry-run server.

## `sparky-repins`

folio-platform's pin-drift job (the Sparky Read/Write GitHub App) opens one repin PR per
consumer repo on branch `folio-platform-repin`. Before this job, nothing ran `/post-pr` on them,
so they sat unposted (folio-platform #103 waited four days). `dispatch.py` lists open PRs by
`app/sparky-read-write` in api, woodrow, folio-platform and internal-tools. It skips any PR
that is already queued (`<!-- pr-review-queued -->`), posted (the Slack badge) or labeled
`merge-queued`. For each remaining PR it opens a jake2 Paradev workspace on the branch and starts
`/post-pr <n>` there. Each PR head is dispatched once
(`~/.claude/automations/sparky-repins/state/dispatched.json`). The drift job force-resets the
branch when folio-platform `main` moves, which makes the new head due again.

post-pr step 3.4's "Sparky repin PRs" rule decides the batching: the PR stacks into the repo's
4 PM bundle when there is one, and otherwise waits as its own deferred entry. It never becomes
the bundle, because the next force-reset would wipe anything stacked onto it.

It runs hourly at :35 from 9:35 to 14:35 on weekdays (the script skips weekends), so the last
dispatch leaves time for review before 4 PM. No model runs in the job itself. **Install it on
jake1 only**: the trampoline is `sparky-repins` in `dotfiles/libexec/jake-agents/manifest.json`.

```sh
~/.claude/automations/sparky-repins/run.sh --dry-run --force   # what would be dispatched
ln -sf ~/.ai-tools/automations/sparky-repins/com.jake.sparky-repins.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.sparky-repins.plist
```

## `pr-review-batch`

The team's `#pr-review` capacity is limited, so `/post-pr` no longer posts a finished PR
the moment review and CI pass. It appends one line to `~/.claude/state/pr-review-queue.jsonl`
(`url`, `repo`, `pr`, the finished Slack `text`, `headSha`, `autoMerge`, `queuedAt`) and the
PR **stays draft and unbadged**. `flush.py` releases the queue on window boundaries: each PR
still gets its own message (`<url|[api][hygiene] title>`, unfurl off, never a second PR link),
all of a window's messages go out together, and only after a real post does it append
`pr-review-posted.jsonl`, badge the body, `gh pr ready` and `gh pr merge --auto`. No model calls.

`Concentro-Inc/internal-tools` PRs no longer use this queue: `/post-pr` undrafts them and
enqueues them straight into the merge queue (below), and `merge_batch.py` posts each one to
`#pr-review` **after** it merges, with `flush.py --post-merged <PR_URL> [--note TEXT]
[--landed]`. That mode posts one message immediately (`<url|[tools] title>`) and, when there is
a note (`Merged in rollup <url|#N>` for a rollup member), posts it as a thread reply, records the PR in `pr-review-posted.jsonl`
(`mergedPost: true`, which is also its dedup) and does not badge, undraft or touch the queue.
Exit 0 means posted or already posted, 1 means retry later (not merged yet, gh or Slack
failed), 2 means refused for good (not an internal-tools PR, base not `main`). `--landed`
also accepts a CLOSED PR, which is how rollup members look once merge_batch has verified
their commits are on `main`. The old path (`internalToolsMergeQueue: true` entries and
`pr-review-merge-handoff.jsonl`) still completes entries that were queued before this change.
Unrequested Claudio drafts and non-default-branch PRs retain their existing treatment.

Before posting it re-checks each entry and drops (with the reason in the log) any PR that is no
longer OPEN, no longer targets the default branch (except a native-stack sequel with an open parent; never `feature/*`), is already in `pr-review-posted.jsonl`, or
whose head moved past the queued `headSha` (that push's own `/post-pr` run re-enqueues it). A gh
error or a failed post requeues the entry for the next window; a failed badge, undraft or
auto-merge is logged and never undoes the post. The queue is claimed by renaming it under a
`flock`, so concurrent `>>` appends land in a fresh file, and a leftover `.flushing.*` file
from a crash is merged back on the next run.

A sequel PR (base is another open PR's branch, linked into a native GitHub stack with `gh stack link`)
posts like any other, but the flusher never calls `gh pr merge --auto` on a stack member (GitHub
refuses it). The posted record carries `stackHold`, and every tick `reconcile_stack_holds` releases it:
once the parent has merged and the PR is the only open member of its stack, it runs `gh stack unstack`
and then enables the entry's auto-merge method, recording `done` in `pr-review-stack-holds.jsonl` (also
holds the reason a PR is still held). A stack-lookup failure other than a missing schema field is
retried next tick; a missing schema field means "not a stack member". A bottom layer with open sequels
above it stays held (auto-merge is unsupported there; merge with `gh stack merge`).

**The window is a runtime setting, not the plist schedule.** launchd ticks every 5 minutes;
`flush.py` reads `windowMin` from `~/.claude/state/pr-review-batch.json` (default 30 when the
file or key is missing), records `lastFlushAt` there, and flushes only when
`floor(now / window) > floor(lastFlushAt / window)` — so posts land within 5 minutes after
`:00` and `:30`. A tick that crosses no boundary exits silently without calling gh unless an
internal-tools post has a pending merge handoff; an empty queue with no handoff logs nothing.

```sh
# Turn batching off (post within ~5 min of /post-pr), or change the window, without reloading launchd:
python3 -c 'import json,os;p=os.path.expanduser("~/.claude/state/pr-review-batch.json");d=json.load(open(p)) if os.path.exists(p) else {};d["windowMin"]=0;json.dump(d,open(p,"w"))'
```

`windowMin: 0` flushes on every tick, which turns batching off. Keep the queue even then: it
still holds cross-repo siblings so they are announced together.

**Grace period after a boundary.** A PR that finishes review a minute after `:00` or `:30`
would otherwise wait a whole window. `graceMin` (same file, default 5, `0` disables) keeps the
queue open for that long: an entry queued within `graceMin` minutes after the latest boundary is
flushed on the next tick, so it posts within 5 minutes of being queued. The check reads each
entry's `queuedAt`, and a tick stops counting one tick (5 minutes) after the grace period ends,
so a held or failed entry is retried at most twice before it waits for the next boundary.
Deferred entries are exempt (they release at `releaseAt`), and a grace flush leaves
`lastFlushAt` alone.

**Cross-repo siblings.** When one CON ticket needs a PR in api and another in woodrow (or
folio-platform), reviewers should see them together and know the merge order. For a queued
entry in one of those three repos whose text carries `(CON-N)`, the flusher looks up Jake's open
PRs into the default branch of the other two (`gh pr list --search "CON-N in:title" --author
@me`, then an exact `(CON-N)` match on the title, so CON-44 never matches CON-441). A sibling's
state comes from its body on GitHub, so both machines see the same thing:

- **posted** — has the `📣 **Posted to Slack**` badge (wins over a stale marker)
- **queued** — has `<!-- pr-review-queued -->`, which `/post-pr` adds at enqueue and the flusher
  removes when it badges (or is in this machine's queue)
- **in progress** — neither

A queued PR with an in-progress sibling is **held**: it stays queued and the log says
`<repo>#N held for sibling woodrow#M (until HH:MM)`. The hold ends when the sibling is queued or
posted, or `siblingHoldMin` minutes (default 60, in `pr-review-batch.json` next to `windowMin`)
after the entry's `queuedAt`; then it posts alone. A sibling queued on the other machine posts
in the same window, since both flushers fire at the same boundary. `--only` skips the hold;
`--force` keeps it. A failed sibling lookup requeues the entry until its hold would have run out,
then posts it without the sibling line.

**One PR per Slack message, dependents in the thread** (Jake, 2026-12-15: two PRs in one message
confused reviewers). The message body is only the PR's own link. A PR that depends on a sibling
replies in the thread of the sibling it must be approved and merged after, so the thread reads
in merge order: api first (top-level), then woodrow, then folio-platform (then PR number). The log
gets a `paired …` line. Within one flush a ticket's PRs post together in that order:

```
<api url|[api] Let workspace admins archive record-type memory rules (CON-4458)>
  └─ thread: <woodrow url|[ui] Show edit and archive on record-type memory rules for admins (CON-4458)>
```

The flusher records each message's `ts` in `pr-review-posted.jsonl` (`slackTs`, plus `threadTs`
for a reply), so a sibling posted in a later window still replies in the first one's thread. A
sibling with no recorded `ts` (posted before this change, or still only queued on the other
machine) can't be threaded: the PR posts top-level. A native-stack sequel replies in its
parent's thread the same way. internal-tools and personal repos are never paired.

**Deferred PRs.** `#pr-review` is over capacity, so a PR that fixes no bug and ships no feature
(docs, tests, refactors, lint, CI, dependencies, copy) waits for the 4 PM ET weekday release,
and a repo's deferrable PRs for the day ride in one bundle. `/post-pr` classifies the PR (step
3.4). The first deferrable PR of the day in a repo becomes the bundle: its body gets
`<!-- pr-review-deferred -->` and its queue line gets `"defer": true` and `"releaseAt"` (UTC).
Later deferrable PRs in that repo are retargeted onto the bundle's branch and merged into it as
sub-PRs, each adding a `## Stacked follow-ups` line to its body. `/post-pr` finds the bundle on
GitHub, not in a queue, so jake1 and jake2 share it (`flush.py --defer-plan <url>`, read-only).

The flusher holds a deferred entry, without calling gh, until `releaseAt`: the next weekday
`deferReleaseAt` (default `"16:00"`) in `deferTz` (default `"America/New_York"`), both in
`pr-review-batch.json`. After 4 PM it is the next day; Friday after 4 PM is Monday; the time is
wall-clock, so it stays 4 PM across DST (`flush.py --release-at [ISO]` prints it). From then on
it goes out on the next window like any other entry, with these differences:

- Its head moves each time a sub-PR merges in, so a moved head **never drops** it. Instead
  `gh pr checks` must be all green (pass or skipped, or no checks at all) on the current head:
  pending holds it to the next window; failing holds it and logs
  `!!! <repo>#N deferred bundle held at release: CHECKS FAILING (…)`.
- The sibling hold still applies, counted from `releaseAt` rather than `queuedAt`.
- Its message stays just its link. Each sub-PR merged into its branch gets its own thread reply
  (`Includes <url|#N>`), oldest first, so no message links two PRs.
- The badge edit removes `<!-- pr-review-deferred -->` along with `<!-- pr-review-queued -->`.

`--force` keeps the release hold; `--only` skips it (the checks gate still applies).
`/post-pr --now` never defers. Entries without `defer` behave exactly as before.

**Queues are per machine.** `/post-pr` runs on jake1 and jake2, and each machine's queue is
drained only by its own flusher, so load the plist on **every machine that runs `/post-pr`**.
`/post-pr` checks `launchctl print gui/$(id -u)/com.jake.pr-review-batch` before enqueueing and
posts immediately (`run.sh --only`) when it isn't loaded, so an unloaded machine never strands a PR.

Flags (`~/.claude/automations/pr-review-batch/run.sh …`):

- `--dry-run` — claims and writes nothing; logs a preflight line (resolved `gh` and `security`,
  whether the Keychain token is readable, `gh auth`) and what each entry would do.
- `--only <url>` — flush just that URL now, ignoring the window and any sibling hold, and leave the rest queued
  (`/post-pr --now` for hotfixes). Exits nonzero unless that URL was posted.
- `--channel <id>` (or env `PR_REVIEW_BATCH_CHANNEL`) — post somewhere other than `#pr-review`;
  use Jake's own DM for testing, never a real channel.
- `--force` — flush the whole queue now, ignoring the window (sibling holds still apply).
- `--siblings <url>` — print that PR's siblings with their state and the message it would get.
  Read-only; `/post-pr` uses it for its report. Call `flush.py` directly
  (`python3 -I ~/.claude/automations/pr-review-batch/flush.py --siblings <url>`): through `run.sh`
  from a non-terminal the output goes to `flush.log`.
- `--release-at [ISO]` — print the next deferred release after ISO (default now), as UTC. Read-only.
- `--defer-plan <url>` — print, as JSON, the release time and today's bundle for that PR's repo
  (`self` is true when the PR already is a bundle). Read-only; `/post-pr` step 3.4 uses it.

Logs: `~/.claude/automations/pr-review-batch/logs/flush.log` (output goes there whenever stdout
isn't a terminal, including from the Bash tool). Tests: `python3 -m pytest automations/pr-review-batch/tests`.

```sh
ln -s ~/.ai-tools/automations/pr-review-batch/com.jake.pr-review-batch.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.pr-review-batch.plist
```

## `reap-sswts`

Explicit self-destruct and verified PR completion submit one exact workspace to
`jobs.py`. The owning host runs the same eligibility checks as the board and sweep.
The job records its outcome in `~/.claude/state/reap-jobs/`. Use `jobs.py status JOB_ID`
on that host to read it. A forwarded job's status includes the job ID on the owning
host. `reap.py --workspace ID --check` previews the gates. `run.sh --dry-run` previews
the daily fallback.

`com.jake.reap-jobs` checks tracked PR merges and retries transient failures every five
minutes. `com.jake.reap-sswts` is the 10 a.m. fallback for untracked workspaces.
Automatic cleanup waits for the configured idle grace and a clean worktree whose
exact HEAD is carried by a confirmed merge. The handoff marker can close just the old
tab. A root checkout or an unknown state never authorizes workspace removal.

Every agent tab must otherwise end on a reapable sign-off (⛏️). The one exception is a
merge watch submitted with `--current`: it records its tab, and after the merge a 🟢, ⏳ or 🏁
sign-off on that tab no longer holds it, if the reply has no `❖ Decisions` block and
nothing was typed into it since the watch was registered. It
still needs a finished turn, the idle grace and an empty prompt, and sibling tabs get no
exemption.

A plain shell tab, such as the one Paradev's setup script (`just install`) leaves behind,
never holds a reap while it sits at an empty prompt, even after a failed install. A tab
an agent renamed keeps that name after the agent exits, which hides the shell's own title.
It passes only at the shell's own idle prompt with its right-aligned clock. Typed input,
a pager or program output still holds it.

Enable both on each owning Mac after installing ai-tools:

```sh
for agent in com.jake.reap-sswts com.jake.reap-jobs; do
  ln -s "$HOME/.ai-tools/automations/reap-sswts/$agent.plist" "$HOME/Library/LaunchAgents/"
  launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$agent.plist"
done
```

The scheduled logs are in `~/.claude/automations/reap-sswts/logs/`. Successful removal
and its recovery ref are recorded in `~/.claude/state/reap-recovery.jsonl`.
Tests: `python3 -m unittest discover -s automations/reap-sswts/tests`.

## `wrapup-repos`

Off-peak, weekly (Sunday 2:45am local time), picks the dirtiest/most-recently
touched repo under the personal code dir, finishes obvious low-risk loose ends, commits a WIP,
and reconciles its decisions, ticket candidates, and code-state notes into that repo's
`.in-progress/open.md`. Single source of truth for the actual workflow is the
[`wrapup-repos`](../skills/wrapup-repos/SKILL.md) skill. Skill-backed: the plist runs
`skill-automation wrapup-repos --once-per week --add-dir <personal code dir>`, so editing the skill
changes both the on-demand `/wrapup-repos` and this scheduled job. `run.sh` here is only a shim for
plists loaded before the migration (an old plist still runs it); delete it once OMEN and JXIV have
re-bootstrapped the plist (`launchctl bootout` then `bootstrap`).

After each unattended run, the skill regenerates `~/.claude/automations/wrapup-repos/dashboard.html`
via `skills/wrapup-repos/scripts/gen-dashboard.py` — a self-contained (file://-safe) status page covering run history,
open `.in-progress/open.md` items, `(auto)` commits, and disabled repos across the personal code dir.
Open it directly in a browser to check the automation's state without digging through logs.

## `internal-tools-merge-batch`

Every push to `Concentro-Inc/internal-tools` `main` redeploys all Koyeb services.
`merge_batch.py` groups ready PRs into locked 15-minute slots (`:00/:15/:30/:45`):
several PRs land through one rollup merge, one main push, one deploy. A slot with
just one eligible PR merges it directly. No model calls.

**The queue lives on GitHub.** `enqueue` adds the `merge-queued` label and a hidden
body marker, `<!-- merge-queued sha=<headSha> queuedAt=<UTC ISO timestamp> -->`.
It writes the marker before the label and preserves the rest of the body. Repeating
enqueue for the same labeled head does nothing and keeps its original `queuedAt`;
enqueue after a push records the new head and restarts the settle window. The PR
must be OPEN, non-draft and target `main`.

```sh
# Once, in internal-tools (the job does not create labels):
gh label create merge-queued -R Concentro-Inc/internal-tools

~/.claude/automations/internal-tools-merge-batch/run.sh enqueue 12
~/.claude/automations/internal-tools-merge-batch/run.sh enqueue https://github.com/Concentro-Inc/internal-tools/pull/12
~/.claude/automations/internal-tools-merge-batch/run.sh --dry-run
```

CLI (`run.sh …`; output is visible even from a non-terminal caller):

- `enqueue <number or URL>` — queue the current head and print the next slot in local time.
  No local lock; usable on jake2 as well as jake1.
- No args — process pending rollup CI, then run a due slot if pending did not merge or
  block it. launchd ticks every five minutes.
- `--dry-run` — only GitHub PR list/view/checks and delivery-compare reads; no lock, state writes, comments,
  labels, merges, clones or pushes. Shows a slot plan even when timing says it is not due;
  still honors settle. It cannot predict actual merge conflicts or combined-tree test results.
- `--now` — run immediately, skipping slot timing and its settle cutoff. Still requires green CI,
  including the age gate for empty checks, and waits behind any pending rollup.
  May be combined with `--dry-run`.
- `--status` — read-only config, queued PRs (title, marker SHA, `queuedAt`, settle wait),
  pending rollup and age, and next slot time.

**Slot procedure.** At a boundary, entries must have been queued at least three minutes
before that boundary (`settleMin`, default 3). A tick running late still uses the boundary,
not its own start time, for settle. Oldest `queuedAt` goes first, then PR number. A PR labeled
by hand is adopted: the job writes a marker for its current head and lets it settle.

Each survivor gets a fresh PR lookup and CI check. Draft, wrong base, moved head,
`CHANGES_REQUESTED`, or any failed/cancelled check dequeues it with a `merge-queue:` comment;
merged/closed PRs just lose their label. Pending checks and transient gh/JSON errors hold
it without comments. **No checks reported counts as green only after `settleMin`**
(default 3 minutes) since the member's `queuedAt` or the rollup's `createdAt`, because
GitHub would have registered checks by then. Both an empty check list and the
`no checks reported` response follow this rule: younger PRs hold; older ones log
`no checks reported (no CI applies)` and can merge. Docs-only PRs outside `ci.yml`'s
path filters therefore merge. Any failing or pending check still blocks.
After a moved head, run enqueue again once CI is green on the new head.

For two or more eligible PRs, the job makes a temporary full clone, branches from fresh
`origin/main` at `rollup/YYYYMMDD-HHMM` (UTC boundary, suffix if occupied), and merges each
validated SHA with `--no-ff`. A fetched SHA mismatch stays queued. Conflicts are aborted
and skipped, with one comment per PR/head (a `git merge` that fails with no conflicted paths, such as a
missing git identity, is logged `!!!` and fails the rollup instead of blaming the PR); zero clean members
stops, one falls back to a direct merge. For several clean members it runs `pnpm install --frozen-lockfile`,
`pnpm --recursive --workspace-concurrency=1 --if-present test` and `pnpm run build` once on the combined tree.
The test step is serial because the repo's root `pnpm test` runs every service's vitest suite at once, and that CPU
contention trips vitest's 5 s timeout on healthy tests (the suites pass alone). It gets one retry: the first failure
logs `!!! pnpm test failed once; retrying`, and the rollup fails only if the retry fails too. Install and build are not
retried. When a step fails for good, its full combined stdout/stderr (every failed attempt) is saved to
`~/.claude/automations/internal-tools-merge-batch/logs/pnpm-<step>-<UTC slot>.log` (`MERGE_BATCH_LOG_DIR` overrides the
directory; only the newest 10 `pnpm-*.log` files are kept), and the `!!! rollup failed` line names that file plus the
last ~300 characters of output with ANSI escapes stripped. Members stay queued without pushing, and the next slot
retries them from scratch, a several-minute local build each time, so read the saved log before leaving a
failing rollup to loop. Before pushing, it saves a creation intent as
`pending.state: "creating"`, with a null `rollupPr` and the branch, rollup head and member SHAs.
Success pushes the branch and creates `Rollup: #a, #b`
with a `<!-- merge-batch-rollup -->` body marker. The temporary clone is always removed.
pnpm subprocesses prepend `~/.local/share/mise/shims` and `/opt/homebrew/bin` to launchd's PATH.

After PR creation, the intent becomes `pending.state: "open"` with its PR number.
On the next real tick, under the same lock, a surviving `creating` intent belongs to a dead
process. Recovery lists all PR states for that branch and adopts an existing PR, then processes
it normally on that tick. If no PR exists, recovery deletes the remote branch (missing is fine)
and clears the intent. Lookup errors or other deletion failures retain it for the next tick.
A failed push or PR creation uses this same recovery path immediately, so a failed
`gh pr create` without a created PR deletes the pushed branch and clears pending.
Dry-run only reports the creating intent and blocks the slot preview; status can display it.

**Pending rollups run before slot timing on every tick.** No new slot starts while one
is pending. Once rollup CI is green, the rollup must still target `main` on its saved head.
Every OPEN member must still be non-draft, target `main`, have no `CHANGES_REQUESTED` review,
carry `merge-queued`, and match its saved SHA. A MERGED member only needs the saved SHA;
CLOSED or unknown states reject the rollup. Any transient member lookup error holds it.
Rejection names the member and reason, closes/deletes the rollup and leaves members queued.
A successful `--merge --delete-branch` is the one main push: that tick records `lastSlotAt`
and consumes the slot, even with `--now`. Newly eligible PRs wait for the next boundary.
Dry-run reports the consumed slot and stops without previewing a second merge.

**Reconciliation verifies delivery before changing any member.** Both an automatic merge
and a hand-merged rollup must have base `main`, and each saved member SHA must be contained
in main: `gh api repos/Concentro-Inc/internal-tools/compare/main...<sha> --jq .status` must
return `behind` or `identical`. The comparison order matters: `main...<sha>`, not the reverse.
A gh error or timeout holds pending and changes no members until a later tick retries.
If delivery fails, the job logs one `!!!` line, comments once on the rollup, leaves every
member queued and clears pending. This rare merged-rollup case leaves the rollup branch
alone and stops that tick. Dry-run only describes these actions.

After verified delivery, members lose the label; still-open members on the saved head are
closed with `Merged via #R`, while already-merged members need no close. A newer body marker
(a marker SHA different from the saved member SHA) wins for an OPEN member: it stays queued
without label removal, closing or commenting, even if its head still matches the saved SHA.
If the head moved with an old or absent marker, it stays open, loses the label and gets one
comment that new commits require re-enqueue. A hand-merged rollup uses the same verification
and reconciliation, then may fall through to a due slot as before.

A red rollup or one at least 30 minutes old is commented, closed and its branch deleted;
members stay queued for a later slot. A rollup closed by hand is cleared and its branch
deleted too. There are **no automatic individual merges after a failed rollup**. A transient
merge failure keeps the pending entry and retries next tick, bounded by the timeout.
Failed close commands retain pending so an open rollup is not forgotten.

**State and timing.** `~/.claude/state/merge-batch.json` holds `slotMin` (default 15;
`0` means every tick), `settleMin` (default 3), `lastSlotAt` (UTC ISO), `pending`, `postMerged` and
`notified`. `postMerged` lists landed PRs whose `#pr-review` post is still owed
(`number`, `via` rollup PR or null, `attempts`): merge_batch adds a PR right after a direct
merge or a verified rollup reconcile (never a member that gained new commits), and every
real tick drains the list, even one that crosses no slot boundary, by calling
`flush.py --post-merged`. A failed post stays with `attempts + 1` and gives up with a `!!!`
line after 12 attempts (about an hour) or on exit 2. Override the flusher path with
`MERGE_BATCH_FLUSH`. `pending` contains `state` (`creating` or `open`; absent means `open` for older
files), `rollupPr` (null during creation), `rollupBranch`, `headSha`, `members`,
`memberShas` (number strings to SHAs), and `createdAt`. `notified` maps `<pr>:<sha>`
to `conflict` or `merge-failed` for comment deduplication; temporary reconciliation/dequeue
notices and `new-generation` log deduplication use the same map. Notices are dropped after
merge or dequeue. Unknown keys survive atomic tempfile/replace writes. Real ticks hold a
blocking `merge-batch.lock` for the full run.
`MERGE_BATCH_STATE_DIR` overrides the directory; `MERGE_BATCH_NOW` supplies epoch seconds for tests.

A failed `gh pr list` does not consume the slot: `lastSlotAt` is restored so the next tick retries.
The first tick records `lastSlotAt` without merging. Later ticks run only when
`floor(now / slot) > floor(lastSlotAt / slot)`; ticks within a slot are silent and make no
gh calls unless a rollup is pending. Slot/settle settings live in the state file, so changing
them needs no plist reload. When jake1 sleeps, the slot slips to the first tick after wake.
A stale pending rollup older than 30 minutes is closed and members re-rolled at the next
available slot, potentially on that wake tick if a boundary was missed.

**Install on jake1 ONLY.** `install.sh` symlinks `*.py`/`*.sh` into the automation directory,
but does not install plists. After the source has been deployed to `~/.ai-tools`, on jake1:

```sh
ln -s ~/.ai-tools/automations/internal-tools-merge-batch/com.jake.internal-tools-merge-batch.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jake.internal-tools-merge-batch.plist
```

Never load it on jake2: two Macs would double-run slots; flock protects only one machine.
jake2 can only enqueue (the marker and label live on GitHub). For an immediate slot from
jake2, run `--now` through a Superset terminal **on jake1**, never as a local jake2 tick.
`enqueue <PR_URL> --expected-head <FULL_SHA>` refuses a changed head before writing the queue
marker. `/post-pr` uses this form after it undrafts a reviewed PR.
Logs: `~/.claude/automations/internal-tools-merge-batch/logs/` (`merge_batch.log` when stdout
is not a terminal). No-argument scheduled ticks use `script-automation`, which redirects
non-terminal output to that log (the launchd plist calls it directly). With CLI arguments,
`run.sh` prints output to its caller: in a non-terminal it runs the adjacent script with
`python3 -I` and tees stdout/stderr to the log in append mode, preserving Python's exit code.
Terminal calls still use `script-automation` and print directly.

Troubleshooting:

- **Stuck `pending`:** inspect `--status`, the rollup PR and logs. Closing the rollup on
  GitHub lets the next tick clear it safely. To clear state by hand, first boot out the
  LaunchAgent, close the rollup and delete its branch on GitHub, remove only `pending` from
  `merge-batch.json` (preserving the other keys), then bootstrap again. Never forget an open rollup.
- **Red rollup:** inspect its CI and the local combined-tree test log, fix the member PRs,
  then enqueue their new heads. Members remain queued; they are not individually auto-merged.
- **PR waiting with no checks:** it holds until at least `settleMin` (default 3 minutes)
  since `queuedAt` (members) or `createdAt` (rollups). After that, an empty check list or
  `no checks reported` counts as green (`no CI applies`), allowing docs-only PRs outside
  `ci.yml`'s path filters to merge. `--now` cannot bypass this age gate; failing or pending
  checks still block.
- **PR labeled by hand:** it gets a timestamp on the next slot and waits for settle;
  explicit enqueue records the timestamp immediately.
- **Unclear decision:** run `--dry-run` for timing, settle, CI and planned actions without
  changing GitHub or local state; `--dry-run --now` previews without slot timing holds,
  while still honoring the CI age gate for empty checks.

Tests: `python3 -m unittest discover -s automations/internal-tools-merge-batch/tests`.
The automated wrapper test copies `run.sh` beside a temporary Python stub that prints its
argv/stderr and exits 7. With piped stdout it verifies visible output, appended logs and exit
code 7; a no-argument call must reach a temporary `script-automation` stub. It also checks
`sh -n` syntax, without invoking the installed automation.

**Known gaps**

- Failure to delete a rejected/closed rollup branch is only logged; a stray `rollup/*` branch
  may need manual deletion with
  `gh api -X DELETE repos/Concentro-Inc/internal-tools/git/refs/heads/rollup/...`.
  Creation recovery retains its intent on deletion failure so the next tick retries.
- Delivery failures on an already-merged rollup need investigation; clearing pending keeps
  members queued but deliberately leaves that merged rollup's branch alone.

# ai-tools

Personal AI coding tools — Claude Code, Codex, and Cursor skills, slash commands, hooks, automations, and statusline I author and use across machines.

## What's here

### Menu bar apps (`apps/`)

[Active agents](apps/agent-count) shows the number of working Claude/Codex and
Superset terminal sessions across hosts using SwiftBar. The dropdown separates
working, waiting, and open sessions; local updates run every 5 seconds and remote
host updates every 30 seconds. Install with `python3 ~/.ai-tools/apps/agent-count/install.py`
after installing SwiftBar (`brew install --cask swiftbar`).

### Skills (`skills/`)

| Skill | Purpose |
|---|---|
| [`advance-roadmap`](skills/advance-roadmap) | Ship planned `ROADMAP.md` items (or `docs/plans/` docs, if no roadmap) in personal repos end-to-end, one per run, chaining runs for up to 40 min — branch, build, verify, mark shipped, merge + push `main`. With nothing to ship, reports that and stops; logs structured hygiene observations after each ship |
| [`agenton`](skills/agenton) | zsh `agenton`/`agentoff`: keep the Mac awake with the lid closed for N minutes and log one line per minute — Wi-Fi network (named by gateway IP; 📱 marks a phone hotspot), ping latency, and Claude/Codex busy/total session counts. Sleeps early once no agent is busy for 3 minutes, and restores sleep through `bin/sleep-guard` (deadline + root timer + optional LaunchDaemon) so it can't get stuck off. Sourced from `~/dotfiles/zsh/lib/45-agenton.zsh`; the skill teaches Claude to read the log and edit the script, never to run it |
| [`conductor`](skills/conductor) | Human-driven "ship one item" that never implements in-process: the Claude session conducts Cursor (`agent`) as builder and Codex (`codex exec`, read-only) as reviewer via `worker.sh` / `review.sh`; owns the shared triage doc `ORCHESTRATOR.md` that `advance-roadmap`'s scheduler also reads |
| [`babysit-pr`](skills/babysit-pr) | Iteratively address automated reviewer threads (Codex, CodeRabbit, etc.) on the current PR |
| [`session-audit`](skills/session-audit) | Audit recent Claude and Codex conversations for repeated steering and execution gaps, then track redacted weekly findings in dotfiles |
| [`peer-resume`](skills/peer-resume) | Find a past session by ID or name, read its Memex transcript, and continue unfinished work or cleanup in the current conversation |
| [`close-out`](skills/close-out) | Sweep the conversation and machine for orphaned work, account for touched running-plan threads, and offer to copy recent harness plans into the repo |
| [`logo-gestalt`](skills/logo-gestalt) | Gestalt logo design: symbol inventory, shared-vector matching, SVG + raster preview board, vision critique |
| [`cleanup-local-branches`](skills/cleanup-local-branches) | Phased cross-repo cleanup of stale branches + worktrees with reflog-recovery log |
| [`datadog-error-sweep`](skills/datadog-error-sweep) | Sweep Datadog Error Tracking, Logs and RUM for spiking or easily fixed folio-api errors, verified against source; report-only |
| [`datadog-tool-selection`](skills/datadog-tool-selection) | Guide for picking the right Datadog tool for an observability question |
| [`datadog-add-log-facets`](skills/datadog-add-log-facets) | Create Datadog Logs facets from a path list via Claude in Chrome, leaving display names empty |
| [`deploy-koyeb`](skills/deploy-koyeb) | Deploy a local service directory to a Koyeb app/service from a worktree or branch |
| [`handoff`](skills/handoff) | Close out the session, spawn and verify a successor, then mark the old tab reapable without disturbing the successor; `--cloud` targets a claude.ai cloud session instead |
| [`self-destruct`](skills/self-destruct) | End a session with guarded workspace cleanup, or a non-destructive artwork sign-off for root checkouts and verified handoffs. Handoff marks only the old tab as reapable. |
| [`ascii-replace`](skills/ascii-replace) | Replace an unwanted self-destruct illustration while preserving the artwork rotation. |
| [`ascii-fix`](skills/ascii-fix) | Visually audit and repair ASCII illustrations, including the self-destruct rotation. |
| [`clean-sswts`](skills/clean-sswts) | Sweep Superset workspaces from a project's root checkout. Classify by PR state, dirtiness and liveness, use the shared reaper for finished worktrees, rename drifted ones, and surface the rest. |
| [`reap-adv-roadmap-sswts`](skills/reap-adv-roadmap-sswts) | Survey and safely reap finished advance-roadmap workspaces using terminal and merge evidence |
| [`revive`](skills/revive) | Revive a dead session (claude.ai Remote Control link, `session_` id, UUID, or none to find unarchived dead ones across this Mac and the OMEN): map it to its transcript, autopsy why it died (power, reboot, CLI update, OAuth, WSL), propose a guardrail, then reattach the original thread or, failing that, resume it in a new thread |
| [`find`](skills/find) | Find a past session by topic with memex, then deeplink to its Superset workspace if it is still running or resume it in a new tab in the current workspace; hands lost or dead transcripts to `move-session` / `revive`; on request also scans other Paradev hosts (jake2, JMIV, the OMEN) through a throwaway terminal |
| [`tana-find`](skills/tana-find) | Find a Tana node by tag or name through the Local API and show it with its children; read only, opens Tana if it is closed (personal machines only) |
| [`song-idea-notation`](skills/song-idea-notation) | Read Jake's song-idea text notation (x/o drum grids, scale-degree melodies, chords), including Tana notes tagged `song-idea`; asks about anything unclear instead of guessing |
| [`kosha-triage`](skills/kosha-triage) | Migrate stale ClickUp captures into the markdown vault, then delete the originals |
| [`jnelken-linear`](skills/jnelken-linear) | File or relabel a personal-workspace (DEV-*) Linear issue — refuses to create one without the `repo/<directory>` label advance-roadmap routes on |
| [`linear-cli`](skills/linear-cli) | Read/write Linear from the shell with the `linear` CLI — the fallback when MCP is logged out or expired, plus the default filters that make `issue list` hide issues that exist |
| [`lunchmoney-hygiene`](skills/lunchmoney-hygiene) | Audit Lunch Money integrity and grouping opportunities; verify cache coverage, compare runs, and surface actionable changes without live financial edits |
| [`weekly-standup`](skills/weekly-standup) | Jake's first-person weekly update (default `short`: two 15-second bullet lists plus an open-sessions line; posts to #sandbox-jake on schedule; `full`: Slack update) for Slack and the Monday all-hands: his commits and PRs across four repos plus his Slack messages and work-profile browser time (ActivityWatch, or Chrome history as a fallback), so untracked work shows up and each theme is weighted by time spent |
| [`downloads-desktop-cleanup`](skills/downloads-desktop-cleanup) | Sort top-level files in ~/Downloads and ~/Desktop into per-location category folders (Emojis, Receipts, Installers, Images, Older, ...) without deleting or merging locations; runs weekly from launchd |
| [`monthly-retro`](skills/monthly-retro) | Generate a stakeholder-readable monthly retrospective from commit history |
| [`monthly-retro-commits`](skills/monthly-retro-commits) | Export commit-level effort data (TSV, lines-changed sorted) for the retro skill |
| [`move-diff`](skills/move-diff) | Relocate uncommitted changes to a different branch/worktree |
| [`fix-stale-docs`](skills/fix-stale-docs) | Scan for dead doc references, fix or delete them, push to an open (preferably approved) branch |
| [`peer-review`](skills/peer-review) | Review with Claude for Codex-authored changes, Codex otherwise |
| [`pick-up`](skills/pick-up) | Resume open work from `.in-progress/open.md`, running plan docs, and recent harness plans, each open item put to the user as a Zen-format decision (no plan mode), then `/compact` before the work; offer to copy harness plans into the repo; `sweep` flags only evidence-backed done/tracked plan threads |
| [`post-pr`](skills/post-pr) | Take a finished PR the rest of the way: review until clean, watch CI, queue for the next `#pr-review` window (the `pr-review-batch` flusher posts, badges, undrafts, enables auto-merge) |
| [`release`](skills/release) | Release the `/post-pr` queue early: run the `pr-review-batch` flusher now on this Mac and the other one (via a Superset terminal); `all` or PR URLs also skip sibling and 4 PM deferral holds |
| [`pr-review-gaps`](skills/pr-review-gaps) | Find sswt PRs never posted to `#pr-review`, with a hold-list for deliberately parked ones |
| [`prod-query`](skills/prod-query) | Read-only production customer-tenant data questions via the api repo's audited `query:prod-readonly` script — CLI contract, RUM id → tenant mapping, safe query cookbook, PII rules |
| [`rebase-after-squash`](skills/rebase-after-squash) | Resolve rebase-after-squash-merge conflicts cleanly |
| [`rum-review`](skills/rum-review) | Query Datadog RUM data, synthesize findings into categorized issues |
| [`scoutmail`](skills/scoutmail) | Monitor all Spark email accounts and surface only new messages that genuinely require attention |
| [`instruction-audit`](skills/instruction-audit) | Report-only audit of instruction overhead: measures CLAUDE.md, resolved profile fragments, skill listing and memory indexes plus a real token probe (connectors, plugins, hooks), ranks the wins, diffs against last month. Backs the monthly `instruction-audit` automation |
| [`instruction-profile-maintenance`](skills/instruction-profile-maintenance) | Maintain instruction recipes and loading behavior while preserving profile boundaries, hook contracts, and runtime isolation |
| [`machine-setup`](skills/machine-setup) | Set or verify the ai-tools machine layer on a machine: update, set the `machine` key, and check profile resolution |
| [`session-hardening`](skills/session-hardening) | Session retrospective: turn friction and gaps hit during a session (wrong docs, misfiring hooks, missing skills, repeated manual steps, newly-dead mechanisms) into concrete tooling fixes |
| [`screenshot-pr`](skills/screenshot-pr) | Capture one signature screenshot (deploy preview, or localhost for a sub-PR), upload it via Claude-in-Chrome into the PR description |
| [`slack-gif-creator`](skills/slack-gif-creator) | Build animated GIFs optimized for Slack |
| [`superset-config`](skills/superset-config) | Configure superset.sh (agentic IDE) project scripts — setup/run/teardown |
| [`tab-triage`](skills/tab-triage) | Flush open Chrome tabs through chrome-tab-org, then triage the JSON log into vault notes and ClickUp tasks |
| [`unblock-roadmap`](skills/unblock-roadmap) | Interactive sweep of the repos `advance-roadmap` is blocked on — asks how to resolve each, records answers as directives for a later run |
| [`ui-hygiene`](skills/ui-hygiene) | Measure changed UI for rendered inconsistencies (sibling rows with different fonts, spacing or markup; one-off style values) with `style-census.mjs` on Storybook or a preview, then have the `ui-hygiene` agent return each as a "purposeful or oversight?" question. Runs in `/peer-review` step 2.6 and before a conductor reports a preview ready |
| [`unblock-sessions`](skills/unblock-sessions) | Walk every Claude session in a Superset tab on any online host (or one via `--host`) one at a time, ask Jake (with full context) about whatever each is waiting on, relay the answer or `reap`, and rescan for follow-ups; Skip for now / Skip forever on every prompt |
| [`weekly-product-changelog-and-announcement`](skills/weekly-product-changelog-and-announcement) | Generate + post a weekly per-engineer changelog (internal) and a customer-facing product announcement (external) from cross-repo git history; also adds the week to the team demo checklist artifact |
| [`wrapup-repos`](skills/wrapup-repos) | Wrap up in-progress work in one repo unattended — commit + record decisions in `.in-progress/open.md` |

Each skill is a directory with a `SKILL.md` (required) plus optional `scripts/`, `references/`, `assets/`.

### Codex setup

Normal `install.sh` runs link the Codex bootstrap, skills, and native agent definitions into `$HOME/.codex`
from the deploy clone (`${AI_TOOLS_HOME:-$HOME/.ai-tools}`):

| Codex skill | Maintained source |
|---|---|
| `self-destruct` | [`skills/self-destruct/codex`](skills/self-destruct/codex), a small adapter that reads the canonical instructions and uses the canonical scripts live |
| `ascii-replace` | [`skills/ascii-replace`](skills/ascii-replace), for replacing a named self-destruct illustration |
| `ascii-fix` | [`skills/ascii-fix`](skills/ascii-fix), for visually auditing and fixing ASCII artwork |
| `handoff` | [`skills/handoff`](skills/handoff), which still creates a **Claude** successor |
| `close-out` | [`skills/close-out/public`](skills/close-out/public) |
| `pick-up` | [`skills/pick-up/public`](skills/pick-up/public) |
| `peer-resume` | [`skills/peer-resume`](skills/peer-resume), using the [find workflow](skills/find) and Memex |
| `instruction-profile-maintenance`, `post-pr` | [Profile maintenance](skills/instruction-profile-maintenance), [PR workflow](skills/post-pr) |
| `resolve-conflict`, `tighten`, `validate` | Explicit Codex skills using the shared [command procedures](commands) |

The [Codex bootstrap](instructions/bootstrap/AGENTS.md) uses [Zen](output-styles/zen.md)
for interactive development replies. Explicit runtime profiles stay isolated. The
[agent catalog](agents/codex/README.md) describes the native roles and the
Claude roles available for future ports. Dotfiles owns Codex settings defaults and
the native hook registrations. After installing ai-tools, run the dotfiles
`bin/seed-codex-defaults` command to register the linked `ux-reviewer` role with
Codex. It preserves an existing local role of the same name. Start a fresh
session to pick up new role registrations.

The public subdirectories expose one skill each, avoiding discovery of both personal
and public entrypoints with the same name. This installation does not build or publish
the public plugin. Self-destruct's adapter sets `policy.allow_implicit_invocation: false`
in `agents/openai.yaml`; Claude's `disable-model-invocation` frontmatter alone does not
set Codex's invocation policy. Invoke it explicitly with `$self-destruct`, or say `done?`
when no questions or tasks remain.
See [OpenAI's skill documentation](https://learn.chatgpt.com/docs/build-skills).

To install the Codex skills and roles from an existing deploy clone, without updating it
or configuring Claude, run:

```bash
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/bin/install-codex-skills"
```

The helper honors `AI_TOOLS_HOME`, always defaults to the deploy clone
even when launched from a dev checkout, and needs only Python 3. Repeated installs
leave correct links untouched. Existing files, directories, and different symlinks
(including dangling links) are preserved: the helper reports all occupied destinations
and exits nonzero before creating any Codex links. Review and move a conflicting local
adapter or link outside the scanned directory, then rerun. This includes the
temporary self-destruct adapter previously installed by hand. There is no force option.

Normal installation reports a Codex failure after finishing the other installation
steps and relocking the deploy clone. `install.sh --dev` passes its checkout as the
helper's source for temporary testing; switching between deploy and dev links requires
moving the old links aside explicitly. Start a fresh Codex session after installation
to verify discovery. The helper validates source files and installed links; it never
executes the skill workflows.

Focused checks (temporary homes and local Git remotes; no skill execution):
`python3 -m unittest discover -s lib -p 'test_codex_skills.py'` and
`python3 -m unittest discover -s lib -p 'test_installer.py'`.

### Public plugin

**[Developer Workflow Kit](plugins/unblock-roadmap/README.md)** generalizes eight of these
workflows for other developers: roadmap unblocking and implementation, moving diffs,
rebasing after squash merges, stale-doc repairs, session close-out/resumption, and session
hardening. Public editions live at `skills/<name>/public/SKILL.md`; the personal entrypoints
above keep their existing behavior. Build the skills-only archive with
`python3 bin/build-developer-workflow-kit /tmp/developer-workflow-kit.zip`.
Public submission requirements and excluded candidates are tracked with the plugin source.

### Ticket retention and hygiene data

Personal DEV tickets represent explicitly requested tickets or concrete future work outside the
current branch; PRs do not require retrospective tickets. Work CON PR backfill is unchanged.
`bin/linear-pr-archive` exports completed tickets to verified comments on their merged PRs,
with private local snapshots and repeat-safe markers. It retains planning tickets and only
deletes proven legacy create-pr backfills when explicitly run with `--delete` and reviewed
`backfill_evidence`. Issues without PRs or unexported documents/assets are retained.
`bin/hygiene-log` records structured observations in the personal memory directory's
`hygiene.jsonl`; no automatic hygiene tickets are filed.

### Slash commands (`commands/`)

| Command | Purpose |
|---|---|
| [`/resolve-conflict`](commands/resolve-conflict.md) | Guide Claude through git merge/rebase conflict resolution with step-by-step reporting |

### Agents (`agents/`)

| Agent | Purpose |
|---|---|
| [`codex-reviewer`](agents/codex-reviewer.md) | Run one Codex review pass and return faithful normalized findings for caller triage |
| [`claude-reviewer`](agents/claude-reviewer.md) | Independently review Codex-authored changes or a named review angle with code evidence |
| [`implementer`](agents/implementer.md) | Implement one scoped task with Codex-first routing, Claude fallback, checks, and local checkpoints |
| [`researcher`](agents/researcher.md) | Investigate code, prior decisions, documentation, branches, and PRs read-only with source evidence |
| [`ops-investigator`](agents/ops-investigator.md) | Investigate Datadog, Koyeb, and GitHub Actions read-only with reproducible evidence and observability gaps |
| [`prod-reader`](agents/prod-reader.md) | Answer read-only production tenant-data questions through the audited api query script — aggregate/anonymized results, exact SQL in the report, never raw PII |
| [`ui-hygiene`](agents/ui-hygiene.md) | Measure changed UI surfaces read-only and return each visual inconsistency as a question for the caller, plus a count of distinct styles |

### Hooks (`hooks/`)

| Hook | When | Purpose |
|---|---|---|
| [`ai-tools-sync.sh`](hooks/ai-tools-sync.sh) | SessionStart | Keep the deploy clone (`~/.ai-tools`) synced with `origin/main`, re-link on change, and nudge about a dirty deploy clone or leftover `--dev` links |
| [`ai-tools-deploy-guard.sh`](hooks/ai-tools-deploy-guard.sh) | PreToolUse (Edit\|Write\|MultiEdit\|NotebookEdit) | Block edits into the deploy clone, including through installed symlinks; allow gitignored runtime files; wired by `install.sh` |
| [`post-yesterdays-ccusage.sh`](hooks/post-yesterdays-ccusage.sh) | SessionStart | Post daily Claude + Codex token-usage summaries to Slack, catching up missed days |
| [`pick-up-nudge.sh`](hooks/pick-up-nudge.sh) | SessionStart | Syncs the repo's `.in-progress/` folder (migrates a legacy `IN_PROGRESS.md`, reaps dead leases and punch-ins, files items into open/scheduled/claimed/owners) and nudges `/pick-up` when `open.md` has open items; asks for a background `/pick-up sweep` once per ISO week; resets `open.md` to the empty template when nothing is left |
| [`block-push-to-main.sh`](hooks/block-push-to-main.sh) | PreToolUse (Bash) | Block a Claude-issued `git push` that would target `main`, with a per-repo allowlist |
| [`readonly-ops-guard.sh`](hooks/readonly-ops-guard.sh) | PreToolUse (ops-investigator frontmatter) | Block known mutating ops commands with a deliberately text-based, fail-open guardrail |
| [`zsh-word-split-guard.sh`](hooks/zsh-word-split-guard.sh) | PreToolUse (Bash) | Block Bash commands that hit zsh traps: unquoted `$VAR` in `set --`/`for … in` (no word-split) and bare `===` words (`=` expansion); bypass with `# zsh-ok` |
| [`enforce-claude-symlinks.sh`](hooks/enforce-claude-symlinks.sh) | git `pre-commit` hook (not a `settings.json` hook — runs only from the dev checkout) | Reject a commit that adds an unsymlinked regular file under `~/.claude/` |
| [`claude-symlink-hygiene.sh`](hooks/claude-symlink-hygiene.sh) | SessionStart | Nudge about new unsymlinked files in `~/.claude/{hooks,commands,agents}/` before they become a blocker |
| [`personal-repo-hygiene-check.sh`](hooks/personal-repo-hygiene-check.sh) | SessionStart | Nudge personal-repo conventions — misplaced plan files, malformed ADRs, missing `PRODUCT.md`/`DESIGN.md`, missing `.superset/config.json` |
| [`session-doc-start.sh`](hooks/session-doc-start.sh) | SessionStart | Create/refresh the live `.claude/.sessions/<id>.md` presence doc for the worktree, plus its durable global mirror |
| [`session-doc-stop.sh`](hooks/session-doc-stop.sh) | Stop | Mechanically refresh the session doc's timestamp and `git diff --stat` summary |
| [`voice-announce.sh`](hooks/voice-announce.sh) | Stop | Speak the session's sign-off status through a local Voicebox; off unless `~/.claude/voice/enabled` exists |
| [`session-doc-end.sh`](hooks/session-doc-end.sh) | SessionEnd | Delete the local session doc on clean exit; mark its global mirror `ended_cleanly` |
| [`hygiene-scan-all.sh`](hooks/hygiene-scan-all.sh) | SessionStart (async) | Regenerate the cross-repo `~/.claude/HYGIENE.md` hygiene report cache |

Hooks need extra wiring in `~/.claude/settings.json` — see [`hooks/README.md`](hooks/README.md).

### Automations (`automations/`)

| Automation | Schedule | Purpose |
|---|---|---|
| [`advance-roadmap`](automations/advance-roadmap) | Daily at 10:30 (launchd) | Headlessly ship planned roadmap / Linear items in a parallel batch, one per repo, each as a merged PR from its own Superset workspace |
| [`machine-status`](automations/machine-status) | Always on (launchd) | A read-only page of this Mac's health — the dotfiles daemons, Tailscale, Superset, disk, uptime, power, sleep and AI provider gates — at `/status` on the tailnet |
| [`pr-review-batch`](automations/pr-review-batch) | Every 5 min (launchd), posts on :00/:30 | Release PRs queued by `/post-pr` to `#pr-review` in batches, one message per PR, then badge, undraft and enable auto-merge; no model calls |
| [`reap-sswts`](automations/reap-sswts) | Immediate jobs, 5-minute retries, 10:00 fallback | Reap verified merged workspaces with clean worktrees and finished sessions. Handle tab-only handoffs and report exact cleanup gates. |
| [`sswt-board`](automations/sswt-board) | Always on (launchd) | A Trello-style board of every Superset workspace on every host in its lifecycle column (Planning → Merged), with Needs-Jake badges, Decisions answered from the card, and one-click Focus, /post-pr, Release and Reap, at `127.0.0.1:8425` |
| [`wrapup-repos`](automations/wrapup-repos) | Sunday 2:45am, weekly (launchd) | Headlessly wrap up in-progress work in one repo via the `wrapup-repos` skill |

Scheduling (the launchd plist) needs manual per-machine setup — see [`automations/README.md`](automations/README.md).

### Statusline (`statusline/`)

| Script | Purpose |
|---|---|
| [`awesome-statusline.sh`](statusline/awesome-statusline.sh) | Bash statusline for Claude Code — context/usage-limit bars with a momentum-based color gradient, blink at high-risk pace, cost/session time, Node.js version |

Unlike the other categories, installing this also patches `~/.claude/settings.json` (`statusLine.command`, with a timestamped backup) so Claude Code actually runs it — see [Install](#install) below. Requires `jq` (auto-installed by `install.sh` if missing).

Line 1 shows model, session id, git, node, and a `📌 N in progress` count of open `.in-progress/open.md` items (hidden at zero) in place of the output style. Choose what to hide with the `AWESOME_STATUSLINE_HIDE` environment variable (comma-separated: `style`, `inprogress`, `session`, `git`, `env`; default `style`). Set it to an empty string to show the output style next to the count, or `inprogress` to get the old line back; set it under `env` in `settings.json` to make it stick.

### Docs (`docs/`)

| Doc | Purpose |
|---|---|
| [`session-retrospectives.md`](docs/session-retrospectives.md) | The session-retrospective class — field schema, action tiers, self-start rules, and the registry of retros that live here or as `~/.claude/CLAUDE.md` sections |

### Tools (`bin/`)

| Tool | Purpose |
|---|---|
| [`ai-tools-clone-lock`](bin/ai-tools-clone-lock) | Keep the deploy working tree read-only; `run --` opens a brief update window and re-locks afterward |
| [`main-push-wait`](bin/main-push-wait) | Sleeps until a Koyeb app's last deploy is 15 min old before a direct push to an auto-deploying main (manual check; normal internal-tools PRs go through the merge queue; `--check` to just report) |

## Install

**Deploy model:** `~/code/ai-tools` (this checkout) is for *development only*. What actually lands in `~/.claude/*` is symlinked from a separate **deploy clone** at `~/.ai-tools`, which tracks `origin/main` and is never hand-edited. `git push` to `main` from the dev checkout *is* the deploy step — every machine and cloud environment then picks it up the same way, without needing a `~/code/ai-tools` checkout of its own.

One-liner bootstrap (no checkout needed — clones `~/.ai-tools` and links everything from it):

```bash
curl -fsSL https://raw.githubusercontent.com/jnelken/ai-tools/main/install.sh | bash
```

Environment variables (all optional):

| Variable | Default | Purpose |
|---|---|---|
| `AI_TOOLS_HOME` | `~/.ai-tools` | Where the deploy clone lives |
| `AI_TOOLS_REPO` | `https://github.com/jnelken/ai-tools.git` | Remote to clone/update from |
| `AI_TOOLS_REF` | `main` | Branch/ref to track |

`install.sh` works identically in three invocation modes:

1. **Piped from GitHub** (above) — no local checkout at all.
2. **Run from the deploy clone**: `~/.ai-tools/install.sh` — same behavior as piped.
3. **Run from the dev checkout**: `~/code/ai-tools/install.sh` — default behavior is *still* the hosted install (update + link from `~/.ai-tools`). The dev checkout itself is **not** linked unless `--dev` is passed.

Flags: `--dev` (link from the checkout you're running instead of `~/.ai-tools` — temporary, for testing an unpushed change; a plain `./install.sh` afterward flips back), `--no-update` (skip the fetch/merge, just re-link), `--quiet` (only print changes and warnings), `-h`/`--help`.

The installer creates symlinks at:
- `~/.claude/skills/<name>` → `~/.ai-tools/skills/<name>` (per skill)
- `~/.claude/commands/<name>.md` → `~/.ai-tools/commands/<name>.md` (per slash command)
- `~/.claude/output-styles/<name>.md` → `~/.ai-tools/output-styles/<name>.md` (per output style; select with `outputStyle` in settings.json)
- `~/.claude/agents/<name>.md` → `~/.ai-tools/agents/<name>.md` (per agent)
- `~/.claude/hooks/<name>` → `~/.ai-tools/hooks/<name>` (per hook)
- `~/.claude/automations/<name>/<script>` → `~/.ai-tools/automations/<name>/<script>` (per automation script; scheduling itself is separate, see [`automations/README.md`](automations/README.md))
- `~/.claude/awesome-statusline.sh` → `~/.ai-tools/statusline/awesome-statusline.sh`, plus `~/.claude/settings.json`'s `statusLine.command` is set to run it

It also prunes dangling `~/.claude/*` symlinks left behind by renamed or removed ai-tools content — only links whose target was inside an ai-tools checkout are touched; anything else is left alone.

It also wires a `SessionStart` hook (`ai-tools-sync.sh`) into `~/.claude/settings.json` that keeps `~/.ai-tools` synced with `origin/main` automatically on future sessions — see [`hooks/README.md`](hooks/README.md#ai-tools-syncsh) — and a `PreToolUse` hook (`ai-tools-deploy-guard.sh`) that blocks Claude's file tools from editing the deploy clone while allowing gitignored runtime files.

Safety: it **refuses to overwrite** existing non-symlink files/directories — manually `rm -rf` the conflicting path first if you want this repo's version. If `~/.ai-tools` has been edited in place (uncommitted changes), the update step warns and skips the fetch/merge rather than resetting it — no local edit is ever silently dropped.

`~/.ai-tools` is **read-only on purpose**: `EACCES` / permission denied there (including through installed symlinks) means an edit targeted the deploy clone. The fix is always to edit `~/code/ai-tools`. Updates use `bin/ai-tools-clone-lock run -- <command>` and re-lock even on failure; `.git/` stays writable for fetches and hooks. Existing gitignored runtime files stay owner-writable, including session-hardening's `memory.md` (created on first lock) and existing Python cache directories; their parents stay locked.

For an emergency repair, run `~/.ai-tools/bin/ai-tools-clone-lock unlock`, perform the repair, then `~/.ai-tools/bin/ai-tools-clone-lock lock`. Check with `~/.ai-tools/bin/ai-tools-clone-lock status`. Removing the clone with `rm -rf ~/.ai-tools` also needs `unlock` first. These commands honor `AI_TOOLS_HOME` when the clone lives elsewhere; `install.sh --dev` leaves the dev checkout writable.

### Cloud environments

Any environment without a persistent `~/code/ai-tools` checkout (Claude Code on the web, Cursor cloud agents, Superset workspaces, CI) just needs the one-liner bootstrap run as its setup step:

```bash
curl -fsSL https://raw.githubusercontent.com/jnelken/ai-tools/main/install.sh | bash
```

- **Claude Code on the web**: put it in the environment's setup script.
- **Cursor cloud agents**: put it in `.cursor/environment.json`'s `install` command.
- **Superset workspaces**: put it in `.superset/config.json`'s `setup` command.

What the bootstrap does **not** carry: `~/.claude/settings.json` is machine-local and not versioned, so beyond `statusLine`, the `ai-tools-sync.sh` `SessionStart` entry, and the `ai-tools-deploy-guard.sh` `PreToolUse` entry that `install.sh` writes, every other hook still needs wiring per [`hooks/README.md`](hooks/README.md) on each new environment. Secrets (webhook URLs, API keys) arrive via environment variables set on the environment itself — never from the repo.

### Windows

`install.sh` runs under Git Bash (it sets `MSYS=winsymlinks:nativestrict` so links are real NTFS symlinks, never silent copies). One-time prerequisites:

- **Developer Mode** on (Settings → System → For developers) so symlinks work without elevation — `install.sh` checks this first and exits with instructions if not.
- `jq` on `PATH` (`scoop install jq`).
- `CLAUDE_CODE_GIT_BASH_PATH` pointing at Git Bash's `bash.exe` (e.g. `~\scoop\apps\git\current\bin\bash.exe`) when Claude Code can't find it on its own — hooks and the statusline run through it.

Run from PowerShell:

```powershell
& "$env:USERPROFILE\scoop\apps\git\current\bin\bash.exe" -lc '~/.ai-tools/install.sh'
```

Launchd automations don't apply on Windows.

## Dev workflow

```
edit in ~/code/ai-tools → commit → push   # push IS the deploy step
~/.ai-tools/install.sh                    # picks it up on this machine now
                                           # (or just wait — the next session's
                                           # ai-tools-sync hook does this automatically)
```

To test an unpushed change before it's live everywhere else:

```bash
cd ~/code/ai-tools
./install.sh --dev     # ~/.claude/* now points at THIS checkout — loud warning printed
# ... test the unpushed change ...
./install.sh            # flips back to the deployed copy (~/.ai-tools)
```

**The trap:** editing through `~/.claude/...` (instead of `~/code/ai-tools/...`) targets the *deployed copy* and fails with permission denied while it's locked. The fix is always to edit `~/code/ai-tools`, commit, and push. Edits left after an emergency unlock still trigger the dirty-clone checks and block updates.

## Sharing with coworkers

These are personal tools and may reference my specific workflows/repos. The one-liner installs *my* config into your `~/.claude` and keeps tracking my `origin/main` automatically via the `ai-tools-sync` hook — running it as-is means my future edits land in your config too. If that's not what you want, fork the repo and point `AI_TOOLS_REPO` at your fork before bootstrapping, or just copy the individual skills/commands you find useful and adapt them locally.

## Instruction profiles

[Profile selection, runtime isolation, installation and rollback](docs/instruction-profiles.md). [ADR 0001](adr/0001-compose-instructions-by-role-and-repository.md) records the intent, alternatives, and adopted implementation plan. Maintained recipes live in `instructions/`; `agent-profile` explains selection and `agent-run` composes CLI launches.

### Installer self-updates and deploy drift

A successful clone or fast-forward restarts into the deployed installer once, preserving flags and skipping another update. This avoids mixing old parsed functions with newly deployed scripts. `--dev`, `--no-update`, and unchanged revisions do not restart.

Dirty deploy clones still skip updates. Executable-bit drift gets a specific diagnostic, a command to preserve tracked changes in a patch, and shell-escaped permission repair commands through `ai-tools-clone-lock`. Repairs remain explicit; untracked files require separate preservation, and staged changes require separate review. No local edits are automatically discarded.

Regression checks (temporary local Git remotes; no network): `python3 -m unittest discover -s lib -p test_installer.py`.

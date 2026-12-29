# Hooks

Symlinked into `~/.claude/hooks/` by `install.sh`. Each hook needs to be **wired up** in `~/.claude/settings.json` to actually fire — symlinking the script alone does nothing.

## agent_tree.py

A **Claude and Codex `SessionStart` + `PostToolUse` (Bash) hook** that keeps one global log of who started each agent session: `~/.claude/state/agent-tree/events.jsonl` (`AGENT_TREE_LOG` overrides). `SessionStart` appends a `boot` record (session id, source, cwd, machine, and the Paradev terminal/workspace ids from `PARADEV_*`/`SUPERSET_*`). `PostToolUse` appends a `spawn` record when a Bash call ran `paradev|superset workspaces create --agent`, `agents create`, `sessions create` or `terminals create --command claude|codex`, with the parent session/terminal and the child workspace and terminal ids parsed from the output. `Tree.origin()` resolves a session to `jake` (booted by hand, no spawn), `agent` (parent ids), or `unknown`. Automations without a hook call `agent_tree.record_spawn(label, command, output)`. `backfill [--days N]` replays recent Claude and Codex transcripts once (size:mtime index). Errors are swallowed; always exits 0. Used by `skills/session-report`. Tests: `skills/session-report/tests/`.

```json
"SessionStart": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/agent_tree.py\" hook --harness claude", "timeout": 5 }] }],
"PostToolUse":  [{ "matcher": "Bash", "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/agent_tree.py\" hook --harness claude", "timeout": 5 }] }]
```

Codex: the same two events in `~/dotfiles/codex/hooks.json` with `--harness codex` (matcher `^Bash$`).

## codex-turn-activity.py

A **Codex `UserPromptSubmit`, `Stop`, `Interrupt`, and `SessionEnd` hook** that writes one JSON object per lifecycle event to `~/.codex/turn-activity.jsonl` and keeps the latest status for each session in `~/.codex/turn-state/<session_id>.json`. Status is `active` after prompt submission, `idle` after a stop or session end, and `interrupted` after an interruption. `SessionEnd` is load-bearing: `codex exec review` (and the `codex review` alias) fires `UserPromptSubmit` and `SessionEnd` but never `Stop` (Codex 0.167.0), so review runs would otherwise stay `active` forever. `SessionEnd` carries no `turn_id`. Records include timestamps, event, status, session ID, turn ID, and working directory; prompt and response text are never logged.

Add these groups to `~/.codex/hooks.json`, preserving existing entries:

```json
{
  "hooks": {
    "UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/codex-turn-activity.py\"" }] }],
    "Stop": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/codex-turn-activity.py\"" }] }],
    "Interrupt": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/codex-turn-activity.py\"" }] }],
    "SessionEnd": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/codex-turn-activity.py\"" }] }]
  }
}
```

Codex hook entries need trust approval in the Hooks UI. To inspect all session states, read `~/.codex/turn-state/*.json`; to follow event history, use `tail -f ~/.codex/turn-activity.jsonl`. `CODEX_TURN_LOG_PATH` and `CODEX_TURN_STATE_DIR` can override the output paths.

## ai-tools-sync.sh

A **SessionStart hook** that keeps the deploy clone (`$AI_TOOLS_HOME`, default `~/.ai-tools`) in sync with `origin/main` on every machine, so a pushed change from `~/code/ai-tools` (the dev checkout) reaches `~/.claude/*` without waiting for someone to remember to re-run `install.sh` by hand. It's the runtime counterpart to `install.sh`'s one-time bootstrap.

### Requirements

- `git`, `jq` on `PATH`
- `timeout`/`gtimeout` if present bound the network calls; otherwise git's own `http.lowSpeedLimit`/`http.lowSpeedTime` (10s) are used so a stalled fetch still can't hang session start.

### settings.json wiring

`install.sh` wires this in automatically (idempotently, via jq) — see its **hooks** section. If wiring it by hand:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          { "type": "command", "command": "bash \"$HOME/.claude/hooks/ai-tools-sync.sh\"", "timeout": 30 }
        ]
      }
    ]
  }
}
```

If you already have a `hooks.SessionStart` array, append the new entry rather than replacing.

### Behavior

Three independent checks, each best-effort and non-blocking:

1. **Dirty deploy clone.** If `$AI_TOOLS_HOME` has uncommitted changes (`git status --porcelain`), it was edited in place — that's a mistake, since `install.sh` treats it as disposable and it isn't the source of truth. Nudges to move the edit to `~/code/ai-tools`, commit, and push there instead, and explicitly does **not** fetch/merge while dirty (so it never clobbers the local edit). Checked only when the 24h sync cooldown is due, so edits made mid-cooldown are noticed within 24h. Nudges have their own 24h cooldown keyed by a hash of the dirty status; a changed dirty state re-nudges on the next due check.
2. **Sync (only when clean).** With a 24h cooldown, runs a `timeout`-guarded `git fetch` + `git merge --ff-only` against `origin/$AI_TOOLS_REF` (default `main`). If HEAD moved, re-runs `install.sh --no-update --quiet` so newly added skills/commands/hooks/agents get linked immediately, and emits a short context line (`ai-tools deployed: <old>..<new>, N files`). If the fast-forward fails (local history diverged), emits a warning instead. A plain fetch failure (offline, etc.) is silent — never worth nudging about.
3. **Dev mode left on / stale link.** Scans every symlink under `~/.claude/{skills,commands,hooks,agents,automations}/` and `~/.claude/awesome-statusline.sh`, ignoring any link that resolves inside `$AI_TOOLS_HOME`. What's left is bucketed:
   - A target that resolves into some *other* ai-tools checkout — detected by the checkout's shape (a parent directory containing both `install.sh` and `skills/`, so a Superset worktree of the repo counts even though its path never contains the literal string "ai-tools") — is **dev mode left on**: nudges to run `~/.ai-tools/install.sh` to flip back.
   - A dangling target (the path no longer exists) that lies under `$AI_TOOLS_HOME` or contains `ai-tools` is a **stale link**: same fix, since `install.sh` now prunes those.
   - Anything else (e.g. third-party skills linked from `~/.agents/skills`) is ignored.

   Cooldown: 24h, same hash-based re-nudge-on-change pattern as the dirty check. The scan itself also runs at most once per 24h (it forks several processes per link, ~2s), so a newly left-on `--dev` can take up to a day to be noticed.

Every failure mode — missing deps, `$AI_TOOLS_HOME` not existing or not a git repo, network errors — exits 0 silently; this hook must never block a session.

### Disabling

Remove the entry from `settings.json`.

## ui-hygiene-check.sh

A **Stop hook** that turns the "any other style cleanup in the same vein?" question into a habit. When a turn did UI styling work, it sends Claude back **once** to run a short, read-only design-consistency pass over what it changed (radius scale, border/shadow/elevation, spacing constants, colour tokens, hover/active/focus parity, light/dark, collapsed/narrow variants, hand-rolled one-offs, stale class assertions) and to **offer, not apply**, a follow-up that unifies whatever it finds, either as a `ridealong` commit on the PR or as a separate PR.

"UI work" means: after the last real user prompt the assistant edited or wrote a `.tsx/.jsx/.css/.scss/.vue/.svelte` file, or any tailwind config, and the edited text contains styling tokens (className/tailwind utilities, CSS vars, `hover:`/`dark:` variants, ...). Logic-only edits, tests, stories and generated files don't trigger it, and subagent (sidechain) edits are ignored. Work delegated to a subagent therefore only counts if the parent edits UI files itself.

It fires at most once per user prompt (marker files under `~/.claude/state/ui-hygiene/`, pruned after 7 days), so the review turn never loops, and it fails open on any parse problem.

### Per-repo hints

Drop a `.claude/ui-hygiene-hints.md` in a repo (first 2KB is appended to the review prompt), e.g. woodrow's radius scale, the shared card treatment, or "gutters come from `--pane-gap`".

### Env

`UI_HYGIENE_DISABLE=1` turns it off; `UI_HYGIENE_MIN_FILES=N` requires N distinct UI files (default 1); `UI_HYGIENE_STATE_DIR` moves the markers.

### settings.json wiring

Add its own `Stop` group. In `~/dotfiles/claude/settings.base.json`:

```json
{ "hooks": [ { "type": "command", "command": "bash \"$HOME/.claude/hooks/ui-hygiene-check.sh\"" } ] }
```

Tests: `bash hooks/tests/ui-hygiene-check.test.sh`.

## status-glyph-check.sh

A **Stop hook** that shows Jake a non-blocking `⏰` warning (`systemMessage`) while the session holds a pending session-only `CronCreate` / `ScheduleWakeup` job, since closing the session silently cancels it. It never blocks and fails open on any parse problem; headless advance-roadmap runs (`ADVANCE_ROADMAP_HEADLESS=1`) are skipped.

It no longer enforces the sign-off glyph. It used to block a turn whose last line lacked one and ask for a one-line re-reply, but that re-reply became the turn's final message, and focus view then showed only the glyph and hid the real reply. The rule now lives in the instructions only (`output-styles/zen.md`, `instructions/bootstrap/CLAUDE.md`, `instructions/providers/claude-development.md`). The filename is kept so the settings wiring doesn't churn.

### settings.json wiring

```json
{ "hooks": { "Stop": [ { "hooks": [ { "type": "command", "command": "bash \"$HOME/.claude/hooks/status-glyph-check.sh\"" } ] } ] } }
```

Tests: `bash hooks/tests/status-glyph-check.test.sh`.

## voice-announce.sh

A **Stop hook** that speaks the session's sign-off line through [Voicebox](https://github.com/jamiepine/voicebox) on this machine, e.g. "dubsketch. Blocked. Needs Vercel token." The label is the Superset workspace name, or the repository name outside Superset.

| Sign-off | Spoken as |
|---|---|
| 🙏 | Hands-on |
| 🤷 (retired 🛑) | Blocked |
| ⚠️ | Stopped short |
| ⬜ | Checkpoint |
| 🏁 (retired ✅) | Done |
| retired 💡 | Done with follow-ups |
| ⛏️ | Reapable |

🟡 🟢 ⏳ (still running), 💬 and any other last line are silent.

**Voice needed.** The hook names no voice, so set a default in Voicebox → Settings → MCP (or bind one to the client id `claude-code`). Without one `/speak` answers 400 and the hook stays silent.

**Opt in** (off by default), and opt out by removing the flag:

```bash
mkdir -p ~/.claude/voice && touch ~/.claude/voice/enabled
rm ~/.claude/voice/enabled
```

It sends only the status line to `POST http://127.0.0.1:17493/speak` with `X-Voicebox-Client-Id: claude-code`, from a detached process with `curl --max-time 5`, so the turn never waits. It prints nothing and always exits 0: flag off, `stop_hook_active`, malformed input or Voicebox not running are all silent no-ops. A kernel lock on `~/.claude/voice/speak.lock` (30s wait, released when the request's process exits, however it exits) serializes requests across sessions, and the flag is checked again after the wait, so nothing is sent while voice is off (turn it back on within the wait and a queued line still plays); audio can still overlap, because Voicebox answers as soon as generation starts.

### settings.json wiring

Add one `Stop` entry next to the Superset notify entry, keeping the existing ones. `install.sh` only links the script, so this is per machine:

```json
{ "hooks": { "Stop": [ { "hooks": [ { "type": "command", "command": "bash \"$HOME/.claude/hooks/voice-announce.sh\"" } ] } ] } }
```

Tests: `bash hooks/tests/voice-announce.test.sh` (stubs `curl` and `superset`; no audio).

## superset-tab-title.py

A **UserPromptSubmit + Stop hook** (Claude Code and Codex) that names the Superset terminal tab after the work in it. First prompt of a session → `<kebab-slug-of-the-prompt>` (stopwords stripped, ≤5 words, ≤32 chars; falls back to the git branch). Every later prompt clears the glyph, since Paradev's own tab spinner shows a running turn; every Stop puts the sign-off glyph from the final assistant line in front (the sign-off legend in `instructions/providers/claude-development.md`: 🙏 🤷 ⚠️ 🟡 🟢 ⬜ 🏁 ⛏️, one glyph). Retired glyphs from older sessions map to their successors (🛑 → 🤷, ⏳ → 🟢, 💡 ✅ 💬 → 🏁; a combo keeps its primary), and old `◐`/`○` marks are stripped. A turn ending on `AskUserQuestion`/`ExitPlanMode` gets 🤷; a stop with no glyph leaves the bare name. For Claude the base mirrors Claude Code's own session name (read from `~/.claude/sessions/<pid>.json`): a `/rename` (`nameSource: user`) always wins, so **`/rename <name>` renames both the Claude session and the Superset tab** — the prompt is honoured in the same turn, before Claude writes the file; Claude's `auto` first-prompt title replaces the slug but never a name typed in Superset's rename dialog; `derived` names (branch/cwd) are ignored. A name Jake typed in the app's dialog (or set with the host API) is otherwise kept as the base — only the glyph moves — and a new session in the same terminal re-slugs. `--set "<name>"` renames directly from a script or skill, keeping the current glyph.

It writes through the Superset host service's loopback tRPC `terminal.rename` (unsupported internal API, Superset ≥1.35): endpoint + bearer token are read at call time from `~/.superset/host/<orgId>/manifest.json`, trying the env's org first and every other org manifest after, 2s timeout. Visible only on tabs without a pane title override — sessions created from the CLI/MCP (`superset terminals create`, `agents create`) and adopted by the desktop, which is where Claude-spawned sessions live. Desktop-launched agent tabs keep their launch label (e.g. "Fable") until the in-app rename dialog retires it (upstream: superset-sh/superset#4934, #6846).

Gated on `SUPERSET_TERMINAL_ID` + `SUPERSET_WORKSPACE_ID`; always exits 0 and prints nothing (UserPromptSubmit stdout is injected into the agent's context). State per terminal in `~/.cache/superset-tab-title/`. `SUPERSET_TAB_TITLE_DEBUG=<file>` appends raw payloads + decisions; `SUPERSET_TAB_TITLE_DRY_RUN=1` prints the title instead of writing it (what the tests use). Tests: `bash hooks/tests/superset-tab-title.test.sh`.

### settings.json wiring (Claude)

```json
"UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/superset-tab-title.py\" --event prompt --harness claude", "timeout": 5 }] }],
"Stop":             [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/superset-tab-title.py\" --event stop --harness claude",   "timeout": 5 }] }]
```

### ~/.codex/hooks.json wiring (Codex)

Same two entries with `--harness codex`. Codex pins hook trust per entry in `~/.codex/config.toml` (`[hooks.state]`, hashed on the command string), so after editing `hooks.json` the new entries must be re-trusted in Codex's hooks UI before they run. Codex's payload matches Claude's (`session_id`, `turn_id`, `transcript_path`, `cwd`, `hook_event_name`, `model`, `prompt`), verified 2026-10-13. Codex sub-agents (spawned agents, the memory-writing agent) run these hooks inside the parent's terminal with their own `session_id`, so the hook pins the terminal to the first session it names and ignores prompts/stops from any other session while the tab has a name — which also means `/new` in a Codex tab keeps the old slug until the tab is renamed or the state file in `~/.cache/superset-tab-title/` is removed. A Codex stop without a sign-off glyph leaves the bare name.

## pr-session-title.py

A **Claude Code `PostToolUse` (matcher `Bash`) + `UserPromptSubmit` hook** that names the session after the PR it just opened, e.g. `woodrow#1345`, `api#5821`, `folio-platform#4567`. Claude Code only lets `UserPromptSubmit` set a session title (`hookSpecificOutput.sessionTitle`, same effect as `/rename`), so it is two-phase: the `PostToolUse` side notices a successful `gh pr create` / `pr:create` whose output carries a `github.com/<owner>/<repo>/pull/<n>` URL and stashes the title in `~/.cache/pr-session-title/<session_id>.json`; the next prompt emits it. The repo name comes from the URL, never the cwd. `gh pr view|edit|checks` print PR URLs too, so the command must be a create command as well. When one session opens several PRs the newest wins.

Overwrite rule (checked at both phases against `~/.claude/sessions/<pid>.json`): rename when the session has no name, only Claude's own `derived`/`auto` name, or a name that is itself `<repo>#<n>` (an older PR); keep any other `/rename` name, and skip when the session file can't be found or the prompt is itself `/rename`. Always exits 0; stdout is empty or one JSON object. `PR_SESSION_TITLE_DEBUG=<file>` logs decisions. Tests: `bash hooks/tests/pr-session-title.test.sh`.

```json
"PostToolUse":      [{ "matcher": "Bash", "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/pr-session-title.py\" --event posttool", "timeout": 5 }] }],
"UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "python3 \"$HOME/.claude/hooks/pr-session-title.py\" --event prompt", "timeout": 5 }] }]
```

## post-yesterdays-ccusage.sh

Posts daily ccusage summaries (Claude + Codex token usage) to a Slack channel via incoming webhook. Triggered on every Claude Code session start; catches up any days missed since the last successful post.

**One post for all machines.** Only the host whose `hostname -s` is `$CCUSAGE_POSTER` (default `jake1`) posts; elsewhere the SessionStart run is a no-op. Before posting a day, the poster collects that day from each Superset host in `$CCUSAGE_PEERS` (default `jake2`) and posts the sum. There is no SSH between the machines, so it opens a throwaway Superset terminal on the peer (`superset terminals create --command`, in any live workspace there), runs this script with `--collect START END`, and reads the result back off the screen: gzipped, base64'd JSON between marker lines with a sha256, so a clipped or garbled screen is rejected instead of misread. `lib/merge-usage.py` sums the ccusage numbers and weight-averages the effort split (dollars for Claude, token weight for Codex). A peer that is offline, has no Superset workspace, or fails **holds the day**: the marker stays, one notification fires, and the next session retries. `CCUSAGE_PEERS=` posts this machine alone; `CCUSAGE_POSTER=` restores one post per machine.

`--dry-run [YYYY-MM-DD]` prints the merged post for that day (default yesterday) without posting, locking or touching state — use it to check a change against real data, never the live webhook (sparky sums same-day posts, so a test post doubles that day).

### Requirements

- `$SLACK_CCUSAGE_WEBHOOK_URL` exported in your shell env (incoming webhook for the target Slack channel)
- `npx`, `jq`, `curl`, `python3` on `PATH`; on the poster, a logged-in `superset` CLI when it has peers
- `ccusage >= 20` for Codex usage data (older versions still post Claude-only data)
- State dir created on first run: `~/.claude/.ccusage-state/` (gitignored from anywhere)

### settings.json wiring

Add to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$HOME/.claude/hooks/post-yesterdays-ccusage.sh\"",
            "timeout": 300,
            "async": true
          }
        ]
      }
    ]
  }
}
```

Why these options:
- `async: true` — runs in the background so session start isn't blocked while ccusage runs + the Slack POST happens.
- `timeout: 300` — caps at 5 minutes so a stuck request can't linger.
- `bash "$HOME/..."` — more portable than relying on the executable bit + shebang.

If you already have a `hooks.SessionStart` array, append the new entry rather than replacing.

### Behavior

- Reads `~/.claude/.ccusage-state/last-posted` (one line, `YYYY-MM-DD`) to track the last successfully-posted day.
- When already posted through yesterday, exits after one `date` on macOS (GNU date uses a fallback), with no state-directory, lock, or git work.
- Posts one Slack message per missed day, from `last+1` through yesterday.
- Marker advances only after a successful POST, so transient Slack failures resume cleanly on the next session.
- Skips silently if any dependency (`npx` / `jq` / `curl`) is missing, or if the webhook env var is unset — never blocks a session.
- **Self-heals a half-installed ccusage.** npx reuses a cache entry that already matches `ccusage@latest`, so a partial install (empty `@ccusage/` native package, error `ccusage native binary is not available for darwin-arm64`) used to fail on every session start with no output — it cost the 2026-10-19 post. The hook now deletes the `ccusage@latest` entry under `$(npm config get cache)/_npx/` and retries once.
- **Failures are visible, never posted to Slack** (the webhook channel feeds sparky's leaderboard). A failed ccusage run or Slack POST appends to `~/.claude/.ccusage-state/errors.log` (last 200 lines, with the stderr excerpt) and raises one macOS notification per calendar day (`last-notified` holds the date). The marker still advances only on a successful POST, so the next healthy session catches the missed days up.

Tests: `bash hooks/tests/post-yesterdays-ccusage.test.sh` (stubs `npx`/`npm`/`curl`/`osascript`/`superset` on an isolated `HOME`).

**Rule for changing the post body:** test it in `#sandbox-jake` before deploying. Render with `CCUSAGE_PEERS= bash hooks/post-yesterdays-ccusage.sh --dry-run YYYY-MM-DD`, post that exact text to `#sandbox-jake` (Slack channel `C0BAK0N631R`), check it, then commit and push. Never point `SLACK_CCUSAGE_WEBHOOK_URL` at the sandbox to test: the webhook channel feeds sparky's leaderboard, so any test post there counts as real usage.

### Disabling

Remove the entry from `settings.json` OR `unset SLACK_CCUSAGE_WEBHOOK_URL` to no-op.

## block-push-to-main.sh

Prevents an accidental Claude-issued `git push` to `main` without breaking terminal-driven pushes. Wired into `.claude/settings.json` as a `PreToolUse` hook on Bash, it reads the arguments of each push segment (not the whole command string) and denies when the destination resolves to `main`. It is opt-in per repo: only repos named (one per line) in `~/.claude/hooks/block-push-to-main.denylist` are guarded, so personal repos where agents may push `main` freely are simply not listed. The canonical copy lives in `Concentro-Inc/folio-platform` at `.claude/hooks/block-push-to-main.sh`; this file is an installed copy written by `fp hooks:install --repo ~/code/ai-tools --dest ~/code/ai-tools/hooks`, with `block-push-to-main.installed` beside it recording the source commit and sha256. Never edit it here — change folio-platform, run its `tests/block-push-to-main.test.sh`, land it, then re-run the installer (`fp hooks:check … --dest hooks` reports drift).

See the script header for the full logic (handles `--all`, `--mirror`, explicit refspecs, and implicit main-branch pushes from the current branch).

## enforce-claude-symlinks.sh

A **pre-commit hook** (runs via `git hook-path` / `.git/hooks/pre-commit`) that enforces the symlink policy at commit time: all version-controlled files in `~/.claude/` must either be symlinks pointing into the deploy clone (`~/.ai-tools/`, kept in sync with this repo's `origin/main`), or be on a sensitive-data allowlist.

**Rationale:** `~/.claude/` should be a thin symlink layer into version-controlled content, not a source of truth. This keeps hooks, commands, and agent definitions in sync across devices while keeping sensitive local config (allowlists, tokens, session state) safely out of the repo.

It only runs from the **dev checkout** — it skips entirely when the repo root it's invoked from is the deploy clone itself, since the deploy clone is disposable output, not somewhere commits are meant to happen.

To activate:
```bash
cd /path/to/ai-tools
mkdir -p .git/hooks
ln -s ../../hooks/enforce-claude-symlinks.sh .git/hooks/pre-commit
```

The hook will reject a commit from `ai-tools` if any regular files (not symlinks) exist under `~/.claude/hooks/`, `~/.claude/commands/`, or `~/.claude/agents/` **except** those on the sensitive allowlist (currently: `block-push-to-main.allowlist` and `*.json` settings files). The fix: add/edit the file in `~/code/ai-tools` (the dev checkout), commit, push — then run `~/.ai-tools/install.sh` (or wait for the next session's `ai-tools-sync`) to symlink it into place from the deploy clone.

## pick-up-nudge.sh

A **SessionStart hook** that tidies the repo's `.in-progress/` folder and runs the weekly sweep. It no longer announces open items; the statusline carries the count. `pick-up-nudge.sh` is a thin wrapper (kept for the registered hook path) around `pick-up-nudge.py`, which uses the shared `automations/advance-roadmap/lib/inprogress.py`.

**The folder.** Each repo's primary checkout keeps a gitignored `.in-progress/` with one file per list, so the file an item sits in says its state: `open.md` (actionable items, context and close-out history), `scheduled.md` (items tagged `[not before YYYY-MM-DD]` or `[not before YYYY-MM-DDTHH:MMZ]` whose time hasn't come), `claimed.md` (items with a `- Lease:` sub-bullet) and `owners.md` (punch-in blocks). Only `open.md` counts, and only `open.md` is what `/pick-up` reads.

On every session start the hook runs `inprogress.sync --reap`:
- migrates a legacy `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` into the folder (backed up under `.git/`), and says so in its message;
- drops leases and punch-in blocks whose owner is verifiably not running on this machine (a Claude session with no live `~/.claude/sessions` record); other hosts' and other providers' owners count as held;
- leases each unleased item whose `Owner` anchor (`Owner: <session id>` or ``Owner: `<session name>` ``, in the item or its section's prose) names exactly one live local Claude session to that session, and says so in its message. Owned items therefore never count as open and never trigger a sweep;
- moves items to the file their tag and lease say: a scheduled item whose time has passed and a claimed item whose lease is gone return to `open.md` under their original `## Section` heading;
- resets `open.md` to the empty template (`# In Progress` / `_Nothing outstanding._`), wiping the `## Close-out sessions` history, once no item is left in `open.md`, `scheduled.md` or `claimed.md` and no `## Urgent, tracked elsewhere` pointer remains.

It also runs the **weekly sweep**: when `open.md` has open items but its `_Last updated:` date falls outside the current ISO week, it asks the session to run `/pick-up sweep` in a background agent. That re-verifies every open item and deletes only the ones with hard evidence they're done or now tracked, without starting any work. Every reconcile bumps `_Last updated:`, so the sweep runs at most once per repo per week, and only in repos you actually open.

**Worktrees.** The folder lives only in the primary checkout, so from a linked worktree the hook resolves the primary checkout from the worktree's `.git` file and syncs the folder there; the sweep it asks for names that checkout too.

### Requirements

- `python3` (3.9+) and `git`; no `jq`

### settings.json wiring

Add to `~/.claude/settings.json` (alongside any existing `SessionStart` entries — append, don't replace):

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          { "type": "command", "command": "bash \"$HOME/.claude/hooks/pick-up-nudge.sh\"" }
        ]
      }
    ]
  }
}
```

### Behavior

- Bails silently outside a git repo, or when there is neither a `.in-progress/` folder nor a legacy file.
- With open items in `open.md` reconciled this ISO week, stays silent: the count is shown in the statusline (`statusline/awesome-statusline.sh`, `📌 N in progress`, hidden at zero), so agents don't raise `/pick-up` unprompted. Run `/pick-up` yourself when the number is worth acting on.
- With open items last reconciled before this ISO week (or never dated), asks for a background `/pick-up sweep` and a one-line relay of its result (no `/pick-up` offer). `PICK_UP_NUDGE_TODAY=YYYY-MM-DD` overrides today's date for testing.
- Scheduled, claimed and owner records never count and never appear in the message.
- Tests: `bash hooks/tests/pick-up-nudge.test.sh`.

### Disabling

Remove the entry from `settings.json`.

## claude-symlink-hygiene.sh

A **SessionStart hook** (runs at the top of every Claude Code session) that nudges about unsymlinked files in `~/.claude/` before they become a blocker.

When it detects new regular files in `~/.claude/{hooks,commands,agents}/`, it emits a friendly message explaining they should be symlinks into the deploy clone (`~/.ai-tools/`, kept in sync with `origin/main`) and pointing to the fix: add/edit the file in `~/code/ai-tools` (the dev checkout) and never edit `~/.ai-tools` directly, commit and push from `~/code/ai-tools` — that *is* the deploy step — then run `~/.ai-tools/install.sh` (or wait for the next session's `ai-tools-sync`) to symlink it into place. Uses a 24-hour cooldown per file-set so it only nudges once a day even if you open the same repo multiple times (state in `~/.claude/state/claude-symlink-nudge.txt`: the offender list and the time it was last shown). It checks the three directories with plain bash globs, so a session with nothing out of place spawns no processes at all.

### settings.json wiring

Already wired in by default (added during initial setup). If missing, add:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$HOME/.claude/hooks/claude-symlink-hygiene.sh\""
          }
        ]
      }
    ]
  }
}
```

### Allowlist

Files that are OK to be local (not symlinked) are listed in the `allowlist` array at the top of the script. Add entries there if you have legitimate local-only files in `~/.claude/`.

## Personal-repo gate

`personal-repo-hygiene-check.sh` and all three `session-doc-*.sh` hooks share the same gate: they only run inside repos whose `origin` remote is owned by an allowed GitHub owner (default `jnelken`, override with `PERSONAL_REPO_OWNERS`, comma-separated). Concentro-Inc repos (`woodrow`, `api`, and anything cloned from that org) — or any other org — are silently skipped. A repo with **no** configured `origin` remote is treated as personal (assumed local-only scratch work, not a cloned company repo).

## personal-repo-hygiene-check.sh

Nudges repo conventions at session start, inside any directory with git history. Four best-effort checks, never blocking:

1. Plan-looking `*.md` files (filename matches `/plan/i`, or opens with a `**Suggested execution:**` line) sitting outside `docs/plans/`/`docs/plans/archive/` — nudge to relocate (in Concentro repos the target is the gitignored `.in-progress/plans/`, so agent-written plans never block `git pull`).
2. If a `docs/adr/`, `docs/decisions/`, or `adr/` dir already exists, flag entries that don't follow `NNNN-title.md` + a `Status:` field. Silent if no ADR dir exists at all — this doesn't force ADR adoption on every repo.
3. `PRODUCT.md` **and** `DESIGN.md` both missing from the repo root — suggest `/impeccable`.
4. `.superset/config.json` missing — suggest `/superset-config`.

### Requirements

- `jq` on `PATH` (standard on macOS)

### settings.json wiring

Add to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$HOME/.claude/hooks/personal-repo-hygiene-check.sh\""
          }
        ]
      }
    ]
  }
}
```

If you already have a `hooks.SessionStart` array, append the new entry rather than replacing.

### Behavior

- Bails silently (no output) outside a git repo, or if `jq` is missing.
- Cheap by construction (every fork costs ~16 ms on the work Mac): it reads stdin, finds the repo root (walks up for `.git`), and reads `origin`'s owner from the repo config with bash builtins, so a Concentro-Inc repo exits having spawned nothing. Only a personal repo pays for git (`fsck`, upstream track, `ls-files`), one `date`, and `jq` when there is something to say. Anything the config reader can't take at face value (`include`, `url.*.insteadOf`, `GIT_CONFIG_*`, a quoted URL, no origin) falls back to `git remote get-url`.
- The live check mirrors `dotfiles/bin/git-safe-to-autocommit` (mid-rebase/merge/cherry-pick/revert/bisect, detached HEAD) with file tests, and runs `git fsck --connectivity-only` with `core.commitGraph` and `core.multiPackIndex` off so git doesn't spawn `commit-graph verify` / `multi-pack-index verify` children; a clean fsck is not captured, only a failing one is re-run to read its messages.
- Findings are emitted via `hookSpecificOutput.additionalContext`, so they land as session-start context rather than a blocking prompt.
- State: `~/.claude/state/hygiene-nudges/<repo-path-slug>.json` (the repo path with every character outside `[A-Za-z0-9._-]` turned into `_`) tracks the last nudge time per repo. Re-nudges at most once every `HYGIENE_NUDGE_COOLDOWN_HOURS` (default `24`) so a repo you open repeatedly in a day isn't renudged every session.

### Disabling

Remove the entry from `settings.json`, or `export HYGIENE_NUDGE_COOLDOWN_HOURS=999999` to effectively silence it.

## session-doc-start.sh + session-doc-stop.sh + session-doc-end.sh

Gives every Claude Code session running inside a git worktree a small, live "what's happening here right now" doc at `.claude/.sessions/<session_id>.md` (under the worktree's `.claude/` dir) — so another device or agent glancing at the directory can see active work in flight, including a session ID, branch, host, and a handoff-oriented body. This local doc is a **live presence indicator**, not a durable log: it's created at session start, kept fresh through the session, and removed on clean exit — which means it's destroyed along with the worktree if the worktree is torn down before a clean exit (`close-sswt`, `git worktree remove`, `superset workspaces delete`).

To survive that, every write to the local doc is mirrored to a second, durable copy outside any worktree: `~/.claude/state/repo-sessions/<repo_key>/<session_id>.md`, where `repo_key` is derived from the repo's git-common-dir (`basename` + an 8-char sha256 of the full path) — the same value from any linked worktree of the repo or the main checkout. Same frontmatter/body as the local doc, plus `main_repo_root`, `worktree_path` (mirrors `cwd`, kept for clarity once read outside the worktree that wrote it), and `ended_cleanly`.

Origin ownership is read directly from the common git config when possible (including linked worktrees), with git as a fallback for complex config. The fast path checks the literal origin URL; `url.<base>.insteadOf` rewrites are not applied.

- **`session-doc-start.sh`** (`SessionStart`) — creates/refreshes `.claude/.sessions/<session_id>.md` (preserving `started_at` and the body across a resume) and its global mirror; sweeps every *other* local doc in the same dir whose `updated_at` is older than `SESSION_DOC_STALE_HOURS` (default `6`), and separately sweeps global docs already marked `ended_cleanly: true` whose `updated_at` is older than `SESSION_DOC_GLOBAL_STALE_DAYS` (default `30`) — an unresolved global doc is never swept by age alone. Injects a standing instruction via `additionalContext` telling the assistant to keep the body updated with 2–4 sentences on current work + next steps; if other global docs for this repo look orphaned (not `ended_cleanly`, and either their `worktree_path` no longer exists or they've gone quiet 15+ minutes), the count and path are appended to that same context as a discovery nudge — mention only, doesn't act.
  Cheap by construction (every fork costs ~16 ms on the work Mac): the stdin JSON, repo root, `origin` owner and branch are read with bash builtins (git is only a fallback), so a Concentro-Inc repo exits having spawned nothing; a personal repo pays for one `date`, one `shasum` and the `mkdir`s.
- **`session-doc-stop.sh`** (`Stop`, fires after every assistant turn) — mechanical-only refresh (no LLM call, since this fires every turn): bumps `updated_at` and records a one-line `git diff --stat` summary, on both the local doc and its global mirror. Keeps the staleness signal accurate between narrative updates.
- **`session-doc-end.sh`** (`SessionEnd`) — deletes this session's own local doc on clean exit. The global mirror is **not** deleted — it's rewritten with `ended_cleanly: true` instead, so retention depends on how the session actually ended rather than on an unverified assumption about whether `SessionEnd` fires cleanly when a workspace's terminals are killed out from under it.

Local-doc cleanup is **staleness-based, not liveness-based** — swept purely by `updated_at` age, never by checking whether the session that wrote it is still running. A crashed or `kill -9`'d session's local doc just ages out on the next `SessionStart` sweep in that worktree; its global mirror persists (without `ended_cleanly: true`) until something resolves it, since nothing here can distinguish "crashed" from "still running elsewhere" by age alone.

### Requirements

- `jq` on `PATH`
- A global git exclude for `.claude/.sessions/` — these docs are never meant to be committed. `~/.config/git/ignore` (git's default when `core.excludesFile` is unset) is tracked in dotfiles as `git/ignore` and linked by its `install.sh`; the rule lives there, not in each repo's `.gitignore`.

### settings.json wiring

Add to `~/.claude/settings.json` (alongside any existing `SessionStart` entries — append, don't replace):

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          { "type": "command", "command": "bash \"$HOME/.claude/hooks/session-doc-start.sh\"" }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "bash \"$HOME/.claude/hooks/session-doc-stop.sh\"" }
        ]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [
          { "type": "command", "command": "bash \"$HOME/.claude/hooks/session-doc-end.sh\"" }
        ]
      }
    ]
  }
}
```

### Known limitations

- Cross-device pickup rides on whatever syncs the worktree itself (e.g. Dropbox for repos under `~/Dropbox/code`). Root checkouts (`~/code/woodrow`, `~/code/api`) and sswt workspaces won't sync a doc to another device on their own. The global mirror doesn't help here either — `~/.claude/state/` is machine-local, so it survives worktree teardown but not a device switch.
- The narrative body is only as good as the assistant keeping it updated — nothing mechanically enforces that beyond the frontmatter timestamps.
- The `ended_cleanly` semantics rest on an unverified assumption: that a `superset workspaces delete` kill doesn't also fire `SessionEnd` cleanly for terminals it kills. If it turns out `SessionEnd` *does* fire reliably there, global docs would end up marked `ended_cleanly: true` (and eventually swept) even for teardown-interrupted work — worth confirming empirically before relying on this for anything high-stakes.

### Relationship to `.in-progress/`

Two different handoff files can legitimately coexist in a repo under `~/Dropbox/code`, with different update semantics — don't merge them:

- **`.claude/.sessions/<id>.md`** (this hook family) — live, per-session, ephemeral. Gone the moment a session exits cleanly; only lingers past that if the session crashed, until the next staleness sweep. Its global mirror at `~/.claude/state/repo-sessions/<repo_key>/<id>.md` survives worktree teardown and clean exit alike (marked `ended_cleanly: true` rather than deleted), so it's the one to check via [[move-session]] after a worktree that had in-progress work is gone.
- **`.in-progress/open.md`** ([[close-out]] and [[wrapup-repos]]) — a durable, reconciled log of open items across many sessions, appended-to rather than overwritten. Both skills follow close-out's reconcile rules; wrapup-repos adds decisions, ticket candidates, and code-state notes from its unattended runs. `wrapup-repos` also **reads** `.claude/.sessions/*.md` as one of its signal sources: a live doc makes it skip that repo entirely (same tier as a mid-rebase repo); a crashed session's doc feeds its "understand the direction" step, since it's the only record of what that session was doing.

### Disabling

Remove all three entries from `settings.json`.

## model-router-pointer.sh

A **SessionStart hook** that, when the session's cwd is inside the personal code dir (`personal-code-dir`; `~/Dropbox/code` on the personal machines), injects a one-line pointer to `~/.claude/MODEL_ROUTER.md` (the provider/model routing policy, tracked in `jnelken/dotfiles`). Silent everywhere else — Concentro repos, the work laptop, machines with no personal code dir. It points rather than inlining the file so the ~10k-char policy is only read if the agent actually delegates.

On a non-Windows machine with no `$PERSONAL_CODE_DIR` and no `~/Dropbox/code`, it exits before spawning anything (the `personal-code-dir` python helper can only say "none" there); otherwise it reads `cwd` from stdin with a regex (jq only as a fallback) and prints the JSON from bash.

Wire it in `~/.claude/settings.json` under `hooks.SessionStart`:

```json
{ "hooks": [ { "type": "command", "command": "bash \"$HOME/.claude/hooks/model-router-pointer.sh\"" } ] }
```

## zsh-word-split-guard.sh

A **PreToolUse hook on Bash** for machines whose login shell is zsh, which is what the Bash tool runs. It blocks (exit 2) two bash habits that silently misbehave there: an unquoted `$VAR` in `set -- $VAR` or `for x in $VAR` (zsh does not word-split it), and a bare `===`-style word (zsh `=` command-path expansion: `=== not found`). Quoted text and `[[ … ]]`/`[ … ]` tests are ignored; append `# zsh-ok` to bypass. No-op when `$SHELL` is not zsh. Tests: `bash hooks/tests/zsh-word-split-guard.test.sh`.

### settings.json wiring

```json
{ "hooks": { "PreToolUse": [ { "matcher": "Bash", "hooks": [ { "type": "command", "command": "bash \"$HOME/.claude/hooks/zsh-word-split-guard.sh\"" } ] } ] } }
```

Append to an existing `PreToolUse` array rather than replacing it.

## sswt-host-guard.sh

A **PreToolUse hook on Bash** in Claude and Codex. It runs on jake1 with the `work-mac` machine profile. Superset workspace creation requires `--host`. A literal jake2 host ID requires a sample younger than 120 seconds and checks for a memory hold. A fresh unknown sample passes with a warning. An agent workspace on jake1 gets a live local pressure check. Append `# sswt-host-ok` as a shell comment to bypass. Run `bash hooks/tests/sswt-host-guard.test.sh` for the policy tests.

Wiring (dotfiles `claude/settings.base.json`, a `PreToolUse` entry with matcher `Bash`):

```json
{ "type": "command", "command": "bash \"$HOME/.claude/hooks/sswt-host-guard.sh\"" }
```

## plain-worktree-guard.sh

A **PreToolUse hook on Bash** that blocks (exit 2) `git worktree add` in the main session, including `git -C <repo> worktree add`. The main session creates a Paradev workspace instead. Workspace setup installs the repo's git hooks. A plain worktree skips that, so husky's relative `core.hooksPath=.husky/_` points at nothing and pushes skip the repo's hooks. api#1898 went out docs-only past api's pre-push hook that way. Calls from subagents are allowed: their hook input carries `agent_id`, which covers Agent-tool subagents and `/subtask` forks. `/post-pr` step 1 installs the hooks in those worktrees before anything pushes. `list`, `remove` and `prune` pass, and quoted text is ignored. Append `# plain-worktree-ok` to bypass, but only for a throwaway worktree that never commits or pushes. Decision: [ADR 0007](../adr/0007-no-plain-worktrees-in-the-main-session.md). Tests: `bash hooks/tests/plain-worktree-guard.test.sh`.

Wiring (dotfiles `claude/settings.base.json`, a `PreToolUse` entry with matcher `Bash`):

```json
{ "type": "command", "command": "bash \"$HOME/.claude/hooks/plain-worktree-guard.sh\"" }
```

## Claude quota snapshots

`install.sh` wires `claude-quota.sh` into SessionStart and SessionEnd. The shared
`bin/claude-session run --label <job> -- <CLI> [arguments]` supervisor also wraps
roadmap planners/workers/reviewers and Claude launches through `agent-run`, including
isolated Slackagent calls with hooks disabled. The supervisor forwards termination
signals and records completion for errors, spawn failures and timeouts. Its child
skips the native quota hook to avoid duplicate boundary records.

Read the private append-only log without a model:

```sh
tail -n 20 ~/.claude/state/quota-snapshots.jsonl | jq .
```

Each row contains start/finish, UTC timestamp, session ID (native hook) or paired
launch ID (supervisor), cwd, profile/job label, and 5-hour/weekly percentages and
reset times. Supervisor finishes include exit code and received signal. Quota is
**account-wide**; overlapping sessions prevent interpreting a before/after change
as one session's exact consumption.

Snapshots make a bounded read-only OAuth usage request using existing subscription
credentials, never a model call, token refresh, or authentication mutation. Parallel
boundaries coalesce probes for five seconds; every boundary still logs its observation
time, age, source and freshness. Errors are sanitized; missing values stay unknown,
never zero. A failed probe may retain an explicitly stale observation. Files are
created mode 0600. Credentials, prompts and response bodies are never logged.

Native SessionEnd depends on Claude invoking its hook; SIGKILL or power loss cannot
record a finish. Supervised sessions can log normal termination/timeouts, but also
cannot survive SIGKILL of the supervisor. Other machines pick up hooks on their next
install/sync; external launchers that disable hooks must use `claude-session`.

## fanout-host-guard.py

A **PreToolUse hook** for Claude Agent and Workflow and Codex agent spawns. It checks local memory on jake1 under the `work-mac` profile. Warning or critical macOS pressure, or 90% used, holds all new local agents. Heavy roles and briefs get jake2 dispatch instructions. Read-only roles still receive the local pressure check. For an approved heavy local launch with headroom, put `fanout-local-ok: <reason>` on its own line in a readable brief. A Codex brief can arrive encrypted. The guard allows explicit read-only roles with headroom and sends other opaque requests to jake2. The check fails open on errors or after 4.5 seconds.

Claude loads the hook from dotfiles’ rendered settings. Codex reads the two PreToolUse registrations from its merged `hooks.json`. Review and trust the new entries in `/hooks` in a fresh Codex session. The installed CLI’s spawn hook name is `collaborationspawn_agent`; the matcher also handles `spawn_agent`. Run `bash hooks/tests/fanout-host-guard.test.sh`.

### Memory probe

- `host-mem check --host local` samples the current Mac. `--host jake2` samples the agent host over a throwaway Superset terminal. A desktop-attached host closes the probe by pane. A headless host disposes the terminal directly.
- `host-mem check --host jake2 --json` prints the dispatch reading. Each check saves its latest reading to `~/.claude/state/host-mem/<host>.json`, including the percentage used, free GiB, pressure, hold and slot count. A failed sample records an unknown verdict and exits successfully.
- `host-mem wait --host jake2 --below 80 --interval 120 --timeout 30m` polls for a measured recovery, exiting 3 on timeout. Run it under a Monitor if jake2 is held.
- Defaults are `HOST_MEM_HOLD=90`, `HOST_MEM_RESUME=80`, `HOST_MEM_LOCAL_HOLD=90`, `HOST_MEM_AGENT_GB=4`, and `HOST_MEM_RESERVE_GB=4`. Slots round down after reserving free memory. Tests can set `HOST_MEM_FAKE_USED` to a percentage or `@<path>` to read an updated percentage at each sample.

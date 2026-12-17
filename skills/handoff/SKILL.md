---
name: handoff
description: >-
  Summarize the session's true state and spawn a continuation Claude agent in a new Superset terminal
  tab (Codex with `--codex`, or a claude.ai cloud session with `--cloud`), so work
  continues on a small accurate context. Use when the user wants to hand off, continue in a fresh
  session or tab, spin up a successor, or says the context is getting long or heavy. Arguments become
  the successor's mission.
---

# Handoff

## Codex continuation (`--codex [instructions]`)

When the first argument is `--codex`, follow this section from start to finish. The quota
hook can request this mode during unfinished work. A handoff can also be requested explicitly
on any machine. Carry additional arguments into the mission within the user's approved scope.

1. Identify the specific authorized work that is still actionable. End normally if the task is
   empty, complete, paused by Jake, or waiting solely for Jake. Honor any instruction against
   launching or transferring. Resolve or record the state of background jobs before handoff.
   Only transfer once the parent and its jobs can stop writing to the handed-off worktree.
2. Do a bounded close-out review of the current task and checkout. Preserve the workspace,
   current branch, dirty files, and unpushed commits in place. Carry existing ticket, PR, and
   lease references in the brief. Keep incidental findings in the brief and leave their filing,
   pushes, deployments, workspace cleanup, and new permissions to the usual authorization gates.
3. Save a private scratch brief with the user's actual task, verified local changes, current
   worktree and branch, settled decisions, pending approvals and exact gates, and the remaining
   work. End the brief with `## First useful actions` followed by concrete authorized steps Codex
   can start immediately. Include specific checks and artifact paths. Keep secrets, raw transcripts,
   and raw production data out of the brief. If a claimed item should transfer, include the
   `lease.py claim` command with `--provider codex`, the successor's exact session ID from its
   environment, and `--from` with the current Claude session ID.
4. Give the helper the explicit planned Claude model when the user or accepted plan names one,
   then the current Claude model when known. For the latter use available session metadata or the
   latest real Claude assistant model in this session's transcript. If neither identifies a tier,
   apply the existing task model router (`~/.claude/MODEL_ROUTER.md`) and pass its task tier.
   The helper maps Opus to director, Sonnet to worker, and Haiku to screener. A current model outside
   those families, such as Fable, uses the task router tier. The helper resolves
   a concrete model on the current host, uses high effort for director and worker, and keeps the
   screener's default effort.

   ```bash
   python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/handoff/scripts/launch-codex.py" \
     --brief "$BRIEF" --router-tier "$ROUTER_TIER"
   ```

   Pass `--planned-model` and/or `--current-model` when available. The session ID defaults to
   `CLAUDE_CODE_SESSION_ID`; supply `--session` only with the exact known ID. Use `--brief-only`
   when the work can be preserved but live transfer is ruled out. The helper saves the brief under
   the local Claude config directory before checking the workspace or attempting a launch. If
   that directory is ephemeral or unwritable, give Jake the complete brief in the reply.

   The launcher checks the exact local workspace path and source terminal, then uses the host's
   configured Codex preset. Preserve task-level approvals in the successor brief and surface any
   tool permission gate normally. Keep the brief available if the tool is denied.
5. Treat a potentially successful launch as the transfer of write ownership. The helper records
   the attempt in a private per-source receipt under `~/.claude/handoffs/codex/` (or under
   `CLAUDE_CONFIG_DIR` when set). Verification requires a live distinct successor terminal,
   the requested model and Codex session ID from its current status line, and an acceptance
   message from its Codex transcript. The successor starts the authorized first actions without
   waiting for Jake to repeat instructions.

   - **`verified`** — print the source Claude session ID (`sourceClaudeSessionId`), successor
     Codex session ID (`codexSessionId`), and receipt path (`receipt`). Report the Paradev
     workspace name, links and ID (`workspace`), the Paradev tab title and terminal ID
     (`terminal`), and any Paradev host ID (`hostId`) or attached pane ID (`paneId`). A
     background terminal can verify with a null `paneId`. The parent stays read-only for this
     workstream. For a freshly verified launch, run the
     [tab-only handoff marker path](../self-destruct/SKILL.md#handoff-marker). A repeat invocation
     can report saved verification with `replayed: true`. Report that receipt and keep the
     parent tab open because the saved result only records verification at launch time.
   - **`unverified`** — report the brief, receipt, and Paradev terminal ID if known. Keep the
     parent tab open and the workstream read-only while the result is uncertain. Inspect that
     attempt before any further action. Avoid another launch or the reap marker.
   - **`brief_saved`** — report the durable brief and the reason transfer could not proceed. Keep
     the tab open. **`error`** means the durable result could not be confirmed. Give Jake the brief
     if persistence failed and preserve the parent tab.

## Overview

A long session's context is mostly *spent* — the exploration, dead ends, and tool output that produced the current state are no longer needed to act on it. The successor needs **state, not history**: what's true now, what's decided, what's next, and what will bite. This skill distills the session into a handoff prompt built from the transcript's *decisions*, not its narrative — and defers verification against the durable systems (git, GitHub, Linear) to the successor, at the moment it actually has a task to act on, since anything checked earlier can go stale again before then. It then spawns a fresh Claude session in the right Superset workspace via the `superset` CLI.

**`/handoff` is a superset of [[close-out]].** A handoff is a wind-down *and* a succession: it performs every cleanup and bookkeeping action close-out would — filing follow-up tickets, writing durable memories, sweeping for orphaned processes and unpushed work — and only then spawns the successor. Don't run close-out separately afterwards; it already happened as step 1.

The successor inherits *tracked* work: ticket IDs, open PRs, committed changes, and explicit decisions. Everything else — loose questions, findings, ephemeral state — belongs in a memory or a Linear ticket, so the successor reads it rather than re-deriving it.

**Check the environment first.** If `[ "$CLAUDE_CODE_REMOTE" = "true" ]` (or there's no `superset` CLI and no `SUPERSET_WORKSPACE_ID`), this session is itself a cloud session: follow [Running inside a cloud session](#running-inside-a-cloud-session) below instead of steps 4–5. Nothing written to the VM's disk — `IN_PROGRESS.md`, memories, `~/.claude/handoffs/` — survives the session, so the prompt itself must carry everything.

Modes, chosen by the arguments:

- **Bare (`/handoff`)** — the successor's mission is "continue this work"; its first actions come from the session's own next-steps.
- **With args (`/handoff <instructions>`)** — the args become the successor's mission, layered on top of the same summary. The summary is built identically either way; only the "First useful actions" framing changes.
- **`--cloud` (`/handoff --cloud [instructions]`)** — the successor is a claude.ai cloud session, not a Superset tab. Same close-out, same summary; steps 4–5 are replaced by the cloud variant below. Use it when the user wants to leave the machine (laptop closing, continuing from a phone or claude.ai/code) or asked for `/teleport` expecting it to send the session up — `/teleport` only pulls cloud sessions *down*; this is the only upward path, and it carries a summary, not the transcript.

## When NOT to use

- **The session is short.** A handoff costs a summary plus a new session's spin-up; below roughly an hour of accumulated context there's nothing worth escaping.
- **The continuation is genuinely new work** (new branch, new ticket). Per the sswt rule, new work gets a **new** workspace and a scoped brief — not this session's full summary. Create the workspace and write the brief directly; don't launder a feature kickoff through a handoff.
- **The user wants a summary, not a successor.** A handoff *creates* a new session. If they just want the state written down, write it down.
- **The close-out sweep comes back NOT CLEAN.** Report the blocker and stop — see step 1.

## Steps

### 1. Run the close-out sweep

Run [[close-out]] first. This is not a separate task; it is *part* of the handoff:

1. **Sweep the conversation** for unfinished business — pending decisions, unfiled findings, retracted claims, blocked work, deferred promises.
2. **Sweep the machine** for orphaned state — background processes, temp scripts, uncommitted/unpushed work, PRs not yet announced, empty/merged workspaces, stale `pr-review-posted.jsonl` entries, durable learnings not yet in memory.
3. **File follow-ups into Linear**, assigned to the user with appropriate priority and team routing.
4. **Report what only the human can close** — decisions needing user judgment (approving a PR, choosing between approaches, stopping a process that might be intentional).
5. **Print the close-out confirmation or NOT CLEAN block.**

See close-out's SKILL.md for the full procedure. If it comes back NOT CLEAN, the handoff stops and reports the blocker; only a clean sweep proceeds to step 2.

### 2. Write durable memories

If close-out didn't already capture these, write them now — before building the prompt, so the prompt can point at them instead of inlining them:

- **Session learnings** — facts about the project, codebase, or process that future sessions should know.
- **Decisions made** — non-obvious choices (architecture, trade-offs, why an approach was rejected). Title it as a decision, not a discovery, so it's callable and updateable.
- **Gaps discovered** — observability, instrumentation, or test-coverage gaps that slowed this session.

Memory lives in the project memory directory (derived, not hardcoded): `$HOME/.claude/projects/$(pwd | sed 's:/:-:g')/memory`. Follow the memory file structure — frontmatter with `name`, `description`, `metadata.type` — link related memories with `[[name]]`, and add the one-line pointer to `MEMORY.md`.

### 3. Build the handoff prompt — this is the whole game

Re-read the **entire** session, then write **state**, not story. The proven section skeleton:

```
Handoff: <ticket/topic>. You are in the sswt workspace "<name>" (worktree of <repo>, branch <branch>). Read <plan file / key doc> first, then this summary. Don't re-verify anything below on spawn — wait until <user's name> gives you an actual task, then check whatever's load-bearing to *that* task against the durable systems (git, gh, Linear) before acting on it.

## Where things stand (believed, as of <date> — reverify before acting)
## Settled decisions (do not re-litigate)
## Open decision points (need <user's name>)
## Remaining work / runbook
## Gotchas that bit us (respect them)
## First useful actions
```

Rules that make the summary trustworthy:

- **State what's believed; make the successor verify it, at the right moment.** Don't spend this session re-checking PR states, worktree cleanliness, or background-job completion before writing the summary — anything you verify now can go stale again in the gap before the successor's first real turn (a PR merges, a push lands, a job finishes). Front-loading the check just relocates the staleness risk, it doesn't remove it. Instead, tell the successor to verify load-bearing claims itself against the durable systems (`gh pr view`, `git status`, `git log @{u}..HEAD`, Linear) — but only once the user hands it something to do, not as an unprompted first move on spawn. An init-time self-check burns turns re-deriving things nobody's asked about yet, and it's just as likely to be stale by the time the user's real ask lands seconds or hours later.
- **"Settled decisions" is load-bearing.** List every decision the user already made, plainly, with the chosen option. A successor that re-opens settled scope wastes the user's time and erodes trust — carrying decisions forward is half the point of a handoff.
- **Open decisions are the user's, and say so** ("need Jake, do not decide unilaterally"). The successor must know which forks it may not take on its own.
- **Carry `.in-progress/` ownership.** For items the successor takes over, put the lease move in "First useful actions": `lease.py claim --workspace <repo> --session "$CLAUDE_CODE_SESSION_ID" --provider claude --from <this session's id> --match '<text>'` (bookkeeping, fine to run on spawn). `--from` takes the lease over even while this session still holds it.
- **Hand off tracked work, not to-dos.** Reference ticket IDs and PR numbers rather than re-pasting what they contain — close-out already filed them. "CON-1234 tracks this; read it for context" beats reproducing the finding.
- **Gotchas earn their place by having actually bitten.** Environment traps, tool timeouts, guard quirks — with the concrete workaround, not just a warning.
- **Point at artifacts, don't inline them.** CSV/log/plan-file paths, PR URLs, ticket IDs, and the memories written in step 2. The successor can read; the prompt shouldn't be a data dump.
- **Never paste secrets** — no connection strings, tokens, or key material. The prompt lands in terminal scrollback and Superset logs. Reference extraction recipes by name ("the PROD_MGMT grep recipe in the script header").
- **Length: roughly 400–900 words.** Too short starves the successor into re-deriving things; too long recreates the bloat being escaped.
- End with **"First useful actions"** — 2–4 concrete moves, so the successor's first turn is productive rather than exploratory. With args, the user's instructions go here (and shape the mission line at the top).

### 4. Resolve the target workspace

The successor should land where the work already lives — a handoff continues a workstream, so it reuses that workstream's workspace rather than creating one:

- If the session's working directory is inside an sswt worktree, that workspace is the target. Match it: `superset workspaces list --local --json` and compare branch/name against the worktree's branch.
- If the session ranged over several workspaces, pick the one carrying the primary workstream — or ask if it's genuinely ambiguous.
- If cwd is a root checkout (`/Users/jake/code/api`, `/Users/jake/code/woodrow`) with no workspace attached to the work, **ask** — never silently spawn into an unrelated workspace, and remember new feature work would want a new workspace anyway (see When NOT to use).

### 5. Spawn the successor

Write the prompt to a file first — a long multiline string inline in `--prompt` invites shell-quoting breakage:

```bash
cat > "$SCRATCHPAD/handoff-prompt.txt" <<'EOF'
<the handoff prompt>
EOF
superset agents create --workspace <workspace-id> --agent claude \
  --prompt "$(cat "$SCRATCHPAD/handoff-prompt.txt")" --json
```

Success returns `{"kind":"terminal","sessionId":"…","label":"Claude"}` — a new tab in that workspace. The `sessionId` is the terminal id. A create response alone does not prove Claude started.

**Verify the successor before marking this tab reapable.** Read the new terminal with
`superset terminals read --local --workspace <workspace-id> --terminal <sessionId> --json`
and check it is still present and not exited in `superset terminals list`. Confirm the
screen shows Claude initialized and handling the handoff prompt, without a startup error;
an empty screen, shell prompt, or merely a listed terminal is not enough. Retry briefly
while it starts (up to 60 seconds). If it cannot be verified, report the uncertainty and
do not run the handoff self-destruct path or claim the tab is reapable.

**Always print the Superset URL.** The tab opens in the background (`attached: false`), so the user cannot otherwise tell it exists. Right after the spawn, fetch the workspace and the terminal and show them verbatim in the reply:

```bash
superset workspaces get <workspace-id> --local --json   # .webUrl (https://app.superset.sh/workspaces/<id>) and .url (superset://v2-workspace/<id>)
superset terminals list --local --workspace <workspace-id> --json   # the entry whose terminalId == sessionId; .title is the tab's name
```

Report the workspace `projectName`/`name`, the `webUrl`, the `superset://` deep link, the tab title and the terminal id. Skip this only when there is no Superset target (cloud sessions report their claude.ai link instead, below).

**Known trap:** the MCP tool `mcp__superset__agents_create` can return `Host is not online` (503) even when the host is this very machine and perfectly healthy. The CLI path works when the MCP path 503s — go straight to the CLI; don't burn time diagnosing the MCP error.

### 4b–5b. Cloud target (`--cloud`)

Skip workspace resolution; the cloud VM clones the repo's GitHub remote at the current branch, so the session lands wherever `pwd` is. Two things change in the prompt:

- **Open with the environment limits.** The cloud session cannot reach this machine: no `~/.superset`, no local hooks, no host services, no `.env`, no sswt worktrees. Say so in the first paragraph, and name what it *can* do (public GitHub, reasoning, drafting, preparing changes on a branch of the cloned repo). Anything local-only goes in "Open decision points" as "needs a local session".
- **Push first.** The VM sees the remote, not the checkout. Unpushed commits or uncommitted edits the successor needs must be pushed before handing off (close-out's sweep already surfaces them). If the repo has no GitHub remote or the Claude GitHub App isn't installed on it, the CLI bundles the local checkout instead — including uncommitted tracked files — which is usually fine but worth knowing.

Then write the prompt to a **stable** path, not the scratchpad — the user runs the command after this session may be gone:

```bash
mkdir -p "$HOME/.claude/handoffs"
cat > "$HOME/.claude/handoffs/<topic-slug>.md" <<'EOF'
<the handoff prompt>
EOF
```

**Creating a cloud session needs a real TTY.** `claude -p --cloud "…"` is refused ("--cloud cannot be combined with --print") and a piped invocation (the Bash tool, or the user's `!` prefix) fails with "--cloud requires an interactive terminal". A Superset terminal tab is a pty, so spawn it the same way the local mode does, then read the session URL back:

```bash
superset terminals create --workspace "$SUPERSET_WORKSPACE_ID" --local --cwd <repo root> \
  --command 'claude --cloud "$(cat ~/.claude/handoffs/<topic-slug>.md)"' --json
# ~8s later:
superset terminals read --local --workspace "$SUPERSET_WORKSPACE_ID" --terminal <id> --json
```

The tab prints `Created cloud session: <title>`, the `https://claude.ai/code/session_…` link, and `Resume with: claude --teleport session_…`, then drops back to a shell (the TUI doesn't stay attached). The creation message and session URL confirm the successor started; if missing or showing an error, do not mark this tab reapable. Report the link and the teleport command; the throwaway tab can be closed with `superset terminals close`. Outside Superset (no `SUPERSET_WORKSPACE_ID`), hand the user the `claude --cloud` command to run from a real terminal, not via `!`, and sign off 🙏; do not mark this tab reapable because no successor was verified. (Messaging an *existing* cloud session is non-interactive — `claude -p "<msg>" --cloud <session-id>` — so a follow-up nudge later can be scripted once the session has an ID.)

### Running inside a cloud session

When the environment check above says this session is a cloud VM, three things change:

- **Step 1 (close-out):** run it, but its step 4 does **not** write `.in-progress/` — the folder would die with the VM. Collect those human-only items (pending decisions, blocked work, deferred promises with no ticket) and put them in the prompt's "Open decision points" section instead. Linear tickets and pushed branches are still durable; file and push as usual.
- **Step 2 (memories):** skip the local memory write. Put the learnings and decisions inline in the prompt ("Settled decisions", "Gotchas") — don't point at memory files the successor can't see.
- **Steps 4–5 (spawn):** skip entirely. No workspace resolution, no `superset` CLI. Push any unpushed commits to the branch first so the successor can see them.

Then **send the user the prompt, ready to paste**: print the complete handoff prompt (step 3's skeleton, with the open items folded in) as the final message in one fenced block, with a line above it saying where to paste it (a new cloud session at claude.ai/code, or `claude` locally in the repo on this branch). If `PushNotification` is available, also send one with a short pointer so the user sees it without watching the session. Never summarize the prompt instead of printing it — the whole point is that the user receives it.

Local-only items (anything needing `~/.superset`, local hooks, `.env`) are called out in the prompt as "needs a local session", same as the `--cloud` variant above.

### 6. Report and step back

Tell the user: the new tab exists (label + workspace + **the Superset `webUrl` and `superset://` link from step 5**), what it knows, and what close-out filed on the way through. After verifying the successor as above, read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/SKILL.md` and run its **handoff marker path**; invoking handoff authorizes this non-destructive path. It ends this session with the artwork and reapable indicator without destroying the successor or its workspace. The final reply must contain the same random artwork `/self-destruct` prints (the script's output pasted verbatim in a fenced block, since tool output isn't shown to Jake) directly above the reapable marker. Close-out already ran in step 1. If there is no verified successor (including the paste-the-prompt cloud fallback), do not use that path.

Then **stop working the handed-off stream in this session.** Two sessions editing one worktree race each other — reviews chase a moving target, commits interleave, and the successor's snapshot goes stale immediately. After handoff, the parent is read-only on that workstream; anything new goes to the successor (or waits).

## Common mistakes

- **Narrating history instead of stating the present.** "First we tried X, then found Y…" burns the successor's context on things it never needed to know. State + decisions + next actions.
- **Spawning before close-out finishes.** The sweep is part of the handoff. If it surfaces unfiled findings or unpushed work, file or push it first — or hand it to the successor explicitly as "awaiting your action."
- **Verifying facts in this session instead of deferring to the successor.** The most confident sentence in the summary may be the one that gets quietly falsified in the gap before the successor's first turn. Don't burn this session's context re-checking systems that can just drift again — tell the successor to verify.
- **Having the successor self-check on spawn, before the user asks it anything.** That's just relocating the same staleness risk to a different clock, and it wastes the successor's first turn on unprompted busywork. The check belongs at the moment the user hands it a real task, scoped to what that task actually touches.
- **Omitting settled decisions.** The successor re-asks the user something they already answered — the single fastest way for a handoff to feel broken.
- **Re-pasting what a ticket already holds.** Close-out filed it; reference the ID.
- **Creating a new workspace for a continuation.** Handoff reuses the workstream's existing workspace; new workspaces are for new work.
- **Inline `--prompt` with a raw multiline string.** Quote breakage produces a truncated or mangled mission. File + `$(cat …)`.
- **Giving up on the MCP 503.** It's a known false negative; the CLI works.
- **Spawning into the wrong workspace** because cwd happened to be a root checkout.
- **Spawning the cloud successor from the Bash tool or telling the user to use `!`.** Both are piped and `--cloud` refuses without a TTY. Spawn it in a Superset terminal tab (a pty) and read the link back; don't fall back to `-p` tricks or the scheduler.
- **A cloud summary that assumes the machine.** Paths under `~/.superset`, hook state, local DBs — the successor can't see any of it. Say what's unreachable up front, or it burns its first turns discovering it.
- **Writing `.in-progress/` (or a memory, or a handoff file) from inside a cloud session.** The VM's disk is discarded on exit; the user never sees it. Send the prompt to the user instead.
- **Writing the cloud prompt to the scratchpad.** Session-scoped tmp can vanish before the user runs the command; use `~/.claude/handoffs/`.
- **Continuing to edit the handed-off worktree from the parent session.** Pick one driver.
- **Pasting a connection string "just to be helpful."** Scrollback and logs are forever; recipes by reference only.

## Why this exists

Context is the scarce resource. A successor primed with ~800 words of clearly-stated belief outperforms the same model dragging hours of process — it acts on the first turn, doesn't re-litigate, and verifies what matters right before it matters instead of inheriting a stale check performed hours earlier. Handing off deliberately, at a moment you choose, also beats the alternative of letting compaction decide what survives.

Folding close-out in is what makes the break clean: the debris is swept, the work is tracked in tickets and memories, and the successor inherits only what it needs to act — rather than an ever-growing transcript the user has to manage.

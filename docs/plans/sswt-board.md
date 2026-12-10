# sswt lifecycle board

> **Suggested execution:** Sonnet with high reasoning; the approved phases specify the behavior and acceptance checks. Step up to Opus for ambiguous attribution; step down to Haiku for isolated copy changes.

Current design: [cards are sessions](#redesign-2026-12-04-cards-are-sessions-not-worktrees-current-task). The earlier sections record v1.

## Context
Jake runs many Superset (Paradev) workspaces ("sswts") in parallel from one orchestrator
session. He wants a read-only, Trello-style board beside that session: every sswt is a card
in its product-lifecycle column, and he never opens a card. The OSS tools we looked at
(vibe-kanban, agtx, claude-squad) all own the worktree and agent lifecycle and can't read
Superset workspaces, so they're inspiration only (agtx's columns, vibe's PR/CI chips).

**Decisions**
- **K, hybrid ownership:** status is set automatically, and the orchestrator can override it.
- **N, refined:** the per-turn glyph is *turn* status, not lifecycle. The lifecycle should be
  detected programmatically, and the glyph becomes a chip on the card.
- **Change for Jake to approve: v1 has no new Stop hook.** Exploration found nearly every
  stage already recorded on GitHub (PR body markers, draft, auto-merge, review, merged) and
  in Superset. The turn glyph already reaches `paradev snapshot` through the terminal titles
  `superset-tab-title.py` sets. So a **poller derives** each card's stage, rather than every
  session declaring it each turn. "Hybrid" becomes: derived stage + orchestrator override.
  A hook can be added later if a stage ever needs session-declared input.

## Columns (ordered rule table, one config so Jake can redefine them)
The first matching rule from the top wins:

| # | Column | Signal |
|---|---|---|
| 7 | Merged | PR `state == MERGED` |
| 6 | Posted + auto-merge | PR body has `📣 **Posted to Slack**` badge, or `autoMergeRequest` set |
| 5 | Queued for #pr-review | PR body has `<!-- pr-review-queued -->` (`<!-- pr-review-deferred -->` → "4 PM" chip); internal-tools: `merge-queued` label |
| 4 | /post-pr running | `<git-dir>/post-pr-marks` exists (local only) |
| 3 | PR open | open PR, `isDraft` either way (draft shown as a chip) |
| 2 | Implementing | no PR; net-new commits vs main (squash-safe `git merge-tree`) or dirty tree (local only) |
| 1 | Planning | no PR, no net-new commits, clean tree; transcript has `plan_file_reference`/`ExitPlanMode` (chip) |

Remote-host workspaces with no PR can't be split into 1 or 2, so they land in one **Pre-PR** column.

**How these differ from the stages Jake named.** On woodrow, api and folio-platform, one
flusher pass posts to Slack, adds the badge and enables auto-merge, so "published to Slack"
and "in merge queue" are a single moment (column 6). Jake's "merge queue" step maps to the
#pr-review window queue (column 5). "Needs approval/QA" can happen at any stage, so it's a
badge, not a column.

**Needs Jake badge** (any column), set by any of:
- 🙏 or 🤷 glyph (or the retired 🛑) in the terminal title
- snapshot `agent.state == "blocked"`
- host.db `last_event_type = 'PermissionRequest'` with `ended_at IS NULL`
- `reviewDecision == CHANGES_REQUESTED`

**Other chips:** project, PR#, CI (`statusCheckRollup`), review decision, draft, turn glyph,
last-activity age.

**Stages skipped by design:** a sub-PR into a trunk goes PR open → Merged. internal-tools
PRs never reach column 6.

## Override rule (orchestrator)
- **CLI:** `sswt-board set <workspace|branch> <column> [--reason …] [--ttl 24h]` and
  `sswt-board clear <…>`. It writes `~/.claude/state/sswt-board/overrides.json` with
  `{column, reason, set_at, derived_at_set, expires_at}`.
- The override shows (marked as ✋ manual) **until the derived stage changes from
  `derived_at_set`, or the TTL expires**, whichever is first; then it's dropped.
- Plain "newest wins" would never hold, because the poller recomputes the derived stage on
  every poll.

## Layouts (both supported)
- **Rows:** lanes stacked vertically, one line plus a chip row per card. For the Superset sidebar pane.
- **Columns:** the classic kanban grid, scrolling sideways when needed. For a wide pane.
- A header toggle switches between them. The choice is saved in localStorage and
  defaults by width (rows under 900px).
- Mockup: https://claude.ai/artifact/1CrCakYj4AMAMjGyQuQSD7

## One-click actions
Actions come from a small allowlist and are a `POST /api/action {workspaceId, action, token}`.

**Safety:**
- The server binds 127.0.0.1 and checks Host/Origin.
- The page carries a per-launch token.
- Actions are refused when the page is reached through `*.ts.net` (read-only over the tailnet).
- Destructive actions first call `GET /api/action/preview`, which returns gate results for
  the confirm panel.

| Card state | Button | Runs |
|---|---|---|
| Merged, reapable | **Reap** (confirm with gate checklist) | `reap.py` gates for one workspace (new `--workspace <id>` flag reusing `worktree_blocker`), then self-destruct's `scripts/teardown.sh`, the same path the nightly reap uses. A failed gate is shown and nothing is deleted. |
| Needs Jake | **Focus** | Brings the workspace's tab forward in Superset (`paradev panes`, or a deeplink; verify which) |
| Implementing, idle | **/post-pr** | `paradev terminals send` types `/post-pr` into that workspace's Claude tab |
| Queued | **Release** | the `/release <url>` path for that one PR (flush.py's release; verify its CLI entry) |
| Overridden | **Clear hold** | `sswt-board clear` |
| PR open | **Open PR** | plain link |

## Decisions taken (2026-12-03)
- **D:** each card sends only its own batch. There is no send-all across cards.
- **G:** Reap runs the nightly reap's code path for one workspace (`reap.py` gates, then
  `teardown.sh`), not `/self-destruct` typed into the tab.
- **J:** build v1.

## Selection, detail pane and keys
- **The card shows the question without a click.** A card with pending Decisions shows its
  first question on one truncated line, plus `+N` when more follow.
- **Detail pane:** clicking a card selects it and opens a detail pane on the right. The pane
  holds:
  - every question in full, untruncated
  - the letter buttons, with recommended options marked
  - `go` and **Send**
  - the stage/PR/CI facts and the card's action buttons (Reap confirm, Focus, Release…)

  The answer form lives in the pane, not inside the card.
- **Layout:**
  - At 720px and wider, the board and the pane sit side by side.
  - Narrower than that (the sidebar), the pane slides over the board from the right, and the
    selected card stays highlighted underneath.
- **Keys:** a page-level handler, ignored while focus is in an input.
  - **↑/↓** move the selection to the previous/next card in reading order, through Rows lanes
    top to bottom, or down the column in Columns layout. The pane follows and stays open.
  - **←/→** move between columns, in Columns layout only.
  - **A–Z** pick or un-pick that letter for its question. **Enter** sends the batch, and
    **Esc** closes the pane.
  - The selected card scrolls into view.
- Selection is kept by workspace id across the 15s refreshes, so a moving card doesn't lose focus.

## Answering Decisions from the board
- **Parse:** read the `❖ Decisions` block from each session's last message.
  - Local: the transcript tail, via host.db `transcript_path`, reusing `reap.py:tail_entries`.
  - Remote: `paradev terminals read --host <h>`.
  - Each question becomes `{text, opts:[{letter, text, recommended}]}`. Keep the block's
    message hash so stale answers can be caught.
- **Card:** the first question shows inline, with `+N` when more follow. A card with
  Decisions counts as Needs Jake.
- **Expanded card:**
  - Picking letters queues one per question; clicking a picked letter again un-picks it.
  - Typing a letter picks it, Enter sends, Esc closes.
  - `go` picks every recommended option.
- **Send** batches every picked letter in that card into one reply (`D G`), matching how Zen
  reads replies, through `paradev terminals send --host <h> --workspace <w> --terminal <t> --text "D G"`.
- **Remote hosts:** sends run as two calls, `--text` then `--keys enter`, each wrapped in a
  30s kill timer. A remote `terminals send` can hang, as `reference_superset_agent_dispatch.md` notes.
- **Guards:** the server refuses to send when the agent is `working`, or when the Decisions
  hash changed since the page rendered ("question moved on, refreshed").
- An `AskUserQuestion` dialog is a terminal UI, not text. v1 shows its question with
  **Focus** only.

## Data sources (multi-host)
- **Backbone:** `paradev snapshot --json` for each host from `paradev hosts list --json`,
  so jake2 workspaces are included. It gives workspace id/name/project/branch, terminals,
  and agent state.
- **PRs:** one `gh pr list --state all --limit 200 --json number,headRefName,state,isDraft,body,autoMergeRequest,reviewDecision,statusCheckRollup,labels,baseRefName,mergedAt,url`
  per repo, joined on `headRefName` with `best_pr` preference (open > merged > closed).
  Cached for 60s.
- **Local-only extras**, skipped for remote hosts:
  - the host.db join (`~/.superset/host/*/host.db`) for worktree path, transcript path and `PermissionRequest`
  - `git status --porcelain`, `merge-tree`, and the post-pr marks file
- The page is recomputed at most every 15s, and the browser polls `/api/board` every 15s.

## Files (ai-tools, public: the code holds no data; the helpers it mirrors live there)
`~/code/ai-tools/automations/sswt-board/`:
- `collect.py`: snapshots for each host, gh per repo, host.db and git extras. Each
  subprocess has a timeout, and a failing host shows as a banner, not a crash.
- `stages.py`: `RULES` table, `classify(card) -> column`, `needs_jake(card)`, override merge.
- `serve.py`: stdlib `ThreadingHTTPServer` on 127.0.0.1:**8425**, `GET /` (inline HTML/CSS,
  columns + cards, light/dark) and `GET /api/board`. Host/Origin check as in
  `dotfiles/automations/paradev/serve.py`. No write endpoints.
- `sswt-board`: CLI for `set` / `clear` / `list` (overrides only).
- `com.jake.sswt-board.plist`: RunAtLoad, KeepAlive, logs at `~/.claude/automations/sswt-board/server.log`.
- `tests/test_stages.py` and `tests/fixtures/*.json` (unittest, loaded through `importlib`, machine-status style).
- Docs: `automations/README.md` row and top-level `README.md` row. `install.sh` symlinks to `~/.claude/automations/sswt-board/`.

Each file stays under 300 lines, stdlib only.

**Helpers copied, not imported** (copying is less brittle across repos):
- `best_pr` / `bulk_prs_by_branch`, from `skills/reap-adv-roadmap-sswts/scripts/survey.py`
- `net_new_vs_main`, from the same `survey.py`
- `glyph_of`, from `skills/unblock-sessions/unblock.py`
- `cli_snapshot`, from `apps/agent-count/collector.py`
- the host.db SQL, from `automations/advance-roadmap/lib/workspaces.py:merged_workspaces`
- the server skeleton, from `automations/machine-status/serve.py`

**Viewing it beside the orchestrator:** open `http://127.0.0.1:8425` in the Superset
right-sidebar browser pane (`paradev panes`). Optionally `tailscale serve --set-path /board`.

## Steps
1. Punch in (ai-tools IN_PROGRESS) and work in `~/code/ai-tools` on a branch.
2. `stages.py` and its tests first: one fixture per column, plus Needs-Jake, sub-PR, remote
   Pre-PR, and the override-expiry case.
3. `collect.py`, then `serve.py` and the CLI. Then the plist, install.sh and README rows.
4. Commit and push ai-tools (standing approval), run `install.sh`, bootstrap the plist.

## Verification
- `python3 -m unittest discover -s automations/sswt-board/tests`, covering every rule row and:
  - an override that holds until the derived stage changes
  - an override that drops at the TTL
- Live:
  - `curl -s 127.0.0.1:8425/api/board | jq` shows all hosts.
  - woodrow#2068 lands in **Posted + auto-merge**.
  - A draft PR lands in **PR open** with the draft chip, and a recently merged PR in **Merged**.
  - A fresh workspace with no commits lands in **Planning**.
  - A tab ending in `AskUserQuestion` shows the Needs-Jake badge.
- Override:
  - `sswt-board set <branch> "PR open" --reason test` shows ✋.
  - Moving that branch's PR to a new stage drops the override.
- Open the page in the Superset sidebar pane and screenshot it in light and dark mode.

## Redesign 2026-12-04: cards are sessions, not worktrees (current task)

### Context
Jake: "the board should be showing sessions, not worktrees. We should support group by
worktree however. I typically run my orchestration sessions all in a single no-repo worktree."
Today a card is a workspace, and `board.py:skeletons` drops root (`local`) and no-repo
(`session`) workspaces. So the board misses:
- **workflows-supademo:** terminal `fade3d03`, Claude session `b1e968cb`, in woodrow's root
  workspace `9876be5c`. Its last turn failed (API error).
- **The #95 /post-pr session:** Claude `7267dd20`, terminal `b76aa43b`, in the no-repo
  workspace `495aaee3` "🐞 Issues (urgent)". Its cwd never enters the worktree; only the
  transcript (cd into the worktree, `gh pr view 95`, PR URLs) and its hook-set name
  `folio-platform#95` tie it to the PR.
- About 21 of the 39 live agent terminals (jake1: 19 of 23, jake2: 2 of 16).

Decided with Jake: orchestrators get their **own lane**; **mirror** hook-set `repo#N` names
into tab titles (helps jake2, where only titles are readable; jake2 rarely runs orchestrators).

### Card model
- **One card per live agent terminal** on every host (`paradev snapshot`). Card id = terminal
  id. Ended/disposed sessions are not shown.
- Fields added: `kind: "session"`, `session` (Claude `agent_session_id`, local only), `agent`,
  `state`, glyph + title (`split_glyph`), `workspace {id, name, type, host}`, `role`
  (`worker` | `orchestrator` | `unlinked`), `targets[]` (attributed work items, each with its
  own stage), `link {source, confidence, evidence[]}`.
- The primary target's PR/branch facts are flattened onto the card under today's keys, so
  `stages.classify`, `needs_jake`, chips and priority keep working. `terminals=[self]` keeps
  the per-card agent logic unchanged.
- **Worktrees with no live session** still get a card (`kind: "worktree"`), so merged,
  reapable sswts stay visible. More settings toggle "Show worktrees without a session",
  default **on**.

### Attribution (new `attribute.py`, pure functions, first hit wins)
| # | Source | Confidence |
|---|---|---|
| 1 | Terminal's workspace is an sswt or git worktree → its branch/PR | certain |
| 2 | Session cwd (live registry `~/.claude/sessions/*.json`) inside a known worktree | certain |
| 3 | Transcript scan, last 6h: Bash/Monitor commands and Edit/Write paths naming a worktree path (weight 3), `gh pr … N [--repo]` and PR URLs in tool calls (3), PR URLs in assistant text (1) | high when one target leads; every target ≥50% of the leader is kept |
| 4 | `repo#N` tag in the tab title | high |
| 5 | Claude name `repo#N` (`nameSource` hook) | high |
| 6 | Last `pr-link` transcript entry | medium |
| 7 | none → `unlinked` | — |

- Never fall back to the root checkout's `main`.
- Transcript scans are cached by (path, mtime, size). Reuse `reap.py:tail_entries` for reading.
- jake2 has no transcript or cwd: only rows 1 and 4.
- **Role:** one target → `worker`; two or more → `orchestrator`; none → `unlinked`.

### Lanes
- New leftmost lane **Orchestrating / unlinked**: orchestrator and unlinked cards. An
  orchestrator card shows one chip per target with that target's stage
  (`woodrow#2077 · PR open`).
- Worker cards go in their target's lifecycle column, as today.
- Priority sort is unchanged; the lane shows as a chip there.

### Needs you
- Add **turn failed**: host.db `last_event_type = 'Failed'` on the live binding (supademo).
  Ranks in the needs-you tier with its own reason text.

### Group by worktree
- More settings toggle **Group by worktree** (`?group=1`, stored like layout).
- New `static/groups.js`: one header per worktree with branch/PR chip, stage, session count,
  **Open PR** and **Reap**; that worktree's session cards under it. Orchestrator cards appear
  under each target group (marked as shared); unlinked cards in a final **No worktree** group.
- Works in Rows; in Columns, groups render as stacked blocks within each column.

### Actions
- **Focus, Decisions send, /post-pr:** per session, aimed at that card's terminal (already
  terminal-based in `actions.py`). Focus tries `paradev panes focus` on the terminal's pane,
  falling back to the workspace deeplink.
- **/post-pr** only on `worker` cards with certain/high confidence.
- **Reap:** per worktree, never per session. It shows on the group header, and in ungrouped
  view on one representative card per sswt (`reap_rep`). The gate counts every terminal in
  that workspace (`ws_terminals`), so a working sibling blocks it.
- Orchestrator and unlinked cards get Focus and Decisions only.

### Overrides
`sswt-board set <key>` matches session id → terminal id → workspace id (worktrees only) →
branch (linked cards) → name. Existing workspace/branch overrides keep working.

### Pane and filters
- Pane gains an **Attribution** block: source, confidence and the evidence lines
  (new `static/evidence.js`).
- Filters gain **Type** chips: sswt, git worktree, root, no-repo. Search also matches session
  name and workspace name.

### Tab-title mirror (dotfiles/ai-tools hook)
In `superset-tab-title.py` (around line 237), when the Claude session's `nameSource` is
`hook` and the name matches `repo#N`, include it in the tab title so the board (and Jake) can
read it on jake2.

### Files
- New: `automations/sswt-board/sessions.py` (live terminals → session cards, host.db +
  registry join), `attribute.py`, `static/groups.js`, `static/evidence.js`,
  `tests/test_sessions.py`, `tests/test_attribute.py`, fixtures modeled on supademo
  (root, multi-target, Failed) and #95 (no-repo, transcript-only, hook name).
- Changed: `collect.py`, `board.py` (session-first build; worktree cards for session-less
  sswts), `stages.py` (lane, turn-failed reason, override key order), `actions.py` (Reap via
  workspace, per-terminal Focus), `static/board.js`, `filters.js`, `pane.js`, `settings.js`,
  `priority.js`, `board.css`; `superset-tab-title.py`.
- Every file stays under 300 lines; stdlib only.

### Phases (one commit each, pushed and deployed after each)
1. Session cards + Orchestrating/unlinked lane + turn failed. Supademo is visible.
2. Attribution + evidence pane. #95's session lands in its stage column.
3. Group by worktree, Type filter, override key order, per-worktree Reap.
4. Tab-title mirror.

### Dispatch
To the board agent (workspace `eebb9202`, terminal `62920cec`), which shipped `e038da6`.
Monitor for pushes and `API Error`/`ENOTFOUND`, re-armed until phase 4 lands.

### Verification
- `python3 -m unittest discover -s automations/sswt-board/tests` green, with attribution
  cases: root multi-target → orchestrator, no-repo transcript-only → worker #95, title tag,
  hook name, nothing → unlinked, and cache reuse.
- Live `curl -s 127.0.0.1:8425/api/board | jq`:
  - session-card count equals the live agent terminals in `paradev snapshot` on both hosts
  - workflows-supademo is in Orchestrating/unlinked with target chips and "turn failed"
  - the #95 session sits in its stage column with transcript evidence
  - a merged sswt with no session still shows as a reapable worktree card
- Playwright (dry-run, under the Playwright lock): group toggle shows #95's worktree group
  holding that session; Reap shows only on group headers / `reap_rep`; Focus logs the panes
  command. Screenshots: Rows at 460px grouped and ungrouped, Columns.
- Then fast-forward `main`, push, fast-forward the deploy clone, and
  `launchctl kickstart -k gui/$(id -u)/com.jake.sswt-board`.


### Redesign delivery status
- Phase 1: session identity, leftmost lane, failed-turn reason and vacant-worktree setting verified with 59 Python checks and locked dry-run Playwright (Rows, Columns, Priority and Focus). Both hosts: 42/42 live terminals represented at the acceptance snapshot.
- Jake's real-session action QA remains in the primary checkout's `.claude/IN_PROGRESS.md`.

- Phase 2: weighted attribution and the evidence pane verified with 69 Python tests and locked dry-run Playwright, including #95 in PR open. The six-hour transcript window ends at the session's latest recorded activity, preserving idle-session targets. #95's original terminal was disposed before this run; its no-repo, transcript-only path is covered by a synthetic integration fixture.

- Phase 3: grouping, Type filters, session-first override keys and worktree-owned Reap verified with 76 Python tests and locked dry-run Playwright (grouped/ungrouped 460px Rows, Columns, Type filters, #95 group, Reap placement, keyboard order and pane Focus). Both Reap entry points use the same fresh workspace and dirty-tree gate; Focus prefers the actual terminal pane with a workspace fallback.

- Phase 4: hook-set `repo#N` names mirrored on prompt and Stop, keeping the turn glyph and any manual tab suffix. Hook I/O extracted to keep each changed Python/JavaScript source file under 300 lines. Verified with 76 board tests, 52 dry-run hook checks and locked dry-run Playwright.

## Iteration 2026-12-04: failed turns and readable cards

- Add a red failed-turn count beside the existing header filters, driven by `turn_failed`, with URL/localStorage persistence (`?failed=1`) and normal filter composition. Keep it visible while selected even if failures clear.
- Let card titles and the first question wrap without truncation; show status and last activity together in a footer. Heights follow content in Rows, Columns and grouped views.
- Verified: 76 Python tests and locked dry-run Playwright, including persisted/composed failed-turn filtering, a failure clearing, unique counts across shared groups, and multiline title/question bounds at sidebar and column widths.

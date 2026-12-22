# sswt board: Chat tab

> **Suggested execution:** Sonnet with high reasoning — the API contract, files and checks are spelled out below, so execution is mostly careful wiring into an existing vanilla-JS page and a stdlib server. Step up to Opus for the three-column layout and the pane/keyboard integration if they fight the existing board; step down to Haiku for the README and ADR edits.

## Context

Jake cycles through about 15 agent sessions. The sswt board (`ai-tools/automations/sswt-board/`, launchd `com.jake.sswt-board`, port 8425) already shows every session as a card and lets him answer a session's `❖ Decisions` block or type a reply from the detail pane. What it doesn't do is decide **what to look at next**: he scans the board and picks.

The Chat tab adds a small, cheap agent that does the picking. It reads the board, ranks the sessions waiting on Jake, opens the next one's pane, and learns his priorities over time. Jake still answers in the pane; the agent never types into a session.

## Status

Shipped to main 2026-12-22 (Jake's go), coordinated by session `sswtboard`. The server-side "which first?" rule (Haiku never asked on its own in testing) shipped the same day. Luna (step 6) is still open. Target repo is `jnelken/ai-tools` (source checkout `~/code/ai-tools`; `~/.ai-tools` is the deploy clone and is never edited).

## Decisions (Jake, 2026-12-21)

- **Answers go through the right pane only.** The agent's one power is choosing which pane to surface (plus writing its own memory). No send/reply path from chat.
- **Queue scope: needs-you plus checkpoints.** Every card `stages.needs_jake` flags, plus idle sessions whose last reply waits on `go`/`next` (a Next tail or a ⬜ title glyph). Reapable/finished sessions are listed but never surfaced.
- **Priorities are learned from pairwise picks.** When ranking is unclear the agent offers two sessions and Jake picks one; picks are logged and distilled into memory. Free-text ("woodrow first today") works at any time too.
- **Engine: Haiku first, Luna later.** Luna is Codex `gpt-6-luna` (Haiku's Codex counterpart in `lib/codex_model_router.py`).
- **Memory lives in `~/.claude/state/sswt-board/`** (the board's existing state dir, ADR 0004; outside every repo, so nothing to gitignore).

## Findings

- A second board page already exists: `/productivity` is its own HTML file sharing `board.css`, linked from `nav.board-tabs` in `static/board.html:21`.
- The pane is self-contained: `static/pane.js` renders whatever `SB.selected` is, and `P.run` (`pane.js:128`) already knows when a send/reply succeeded. Surfacing a session is `SB.select(id)` (`board.js:182`).
- Priority heuristics exist client-side only: `static/priority.js` `P.tier` / `P.order` (stars, then needs-you, blocked, working, idle, reapable, done).
- Card facts the agent needs are already on each card: `needs_jake`, `decisions.questions`, `ask_user`, `tail`, `sections`, `pr`, `chips`, `column`, `last_activity`, `agent_model` (`board.py` `enrich` / `build`).
- Headless model calls have house patterns: `claude -p … --output-format json` with tools denied and a sandbox cwd (`automations/advance-roadmap/lib/followanalyst.py:366`, `qa_gate.py:141`); Codex with `--output-schema` (`automations/channel-loop-audit/audit.py:128`). Claude Code 2.1.353 has `--json-schema`, `--tools ""`, `--no-session-persistence`, `--setting-sources`, `--strict-mcp-config`.
- Profile rule: agents run Claude on the signed-in session, never an API key (`ANTHROPIC_API_KEY` is stripped from the child env).
- State writes are atomic through `state.py`; names must be flat (`state.save` builds a temp-file prefix from the name), so chat files are `chat-*.json`, not a subfolder.
- POST routes are local-only with a per-launch token and refused over `*.ts.net` (`serve.py:141`); chat follows the same gate.

## Approach

### Shape

`/chat` serves the same `board.html`, so polling, the pane, picks, drafts and keyboard handling are reused unchanged. `chat.js` sees the path, adds `body.chat`, and replaces the board area:

| Left rail (240px) | Chat (flex) | Pane (440px) |
|---|---|---|
| Every session card on every host, ignoring board filters: **Up next** (numbered, agent's order, reason on hover), **Later**, **Everything else** (heuristic order). Click opens that pane. | Messages, pairwise "which next?" block, composer. Header: focus chip, engine tag, New session, Re-rank, Memory fold. | Existing `#pane` for the surfaced session, plus **Skip** and **Later** buttons. |

Under 1000px the rail collapses to an "Up next" chip strip; under 720px the pane overlays as it does today.

### The server owns the queue; the model only ranks

- **No model call** for: opening the pane, advancing after an answer, Skip, Later, a pairwise pick, a manual jump, a new card appearing (appended in heuristic order). These are instant.
- **Model call** for: session start, a typed message, Re-rank, and automatically when the ranked queue is empty with candidates left or 3+ unranked candidates have piled up (debounced, never while busy or typing).
- Each model turn is **stateless**: system prompt + memory + recent picks + session focus + last 12 messages + a fresh board digest. No `--resume`, no transcript on disk, so the chat never shows up as a session, in the resume picker or in memex.
- The digest uses short handles (`s1`…) mapped to card ids server-side, so a small model never copies UUIDs. Card text is wrapped and labelled as untrusted data from other agents.

### Structured output (validated server-side)

`{reply, queue: [{s, why}], surface, ask: {a, b, prompt} | null, later: [s], focus, remember: [str], forget: [str]}`

Unknown handles are dropped; candidates the model omitted are appended in heuristic order; `ask` is nulled if it repeats a pair already answered this session; lengths and counts are capped. If the engine fails or times out, the chat says so and falls back to the heuristic queue, so the tab never dead-ends.

### Learning

- `chat-choices.jsonl`: one line per pairwise pick with both cards' features (project, stage, ticket prefix, reasons, PR/CI/review, starred, wait time). Skip, Later and manual jumps are logged as weaker signals.
- The last 30 choices ride in every prompt. Every 10 new choices the turn asks the model to distill patterns into dated `remember` bullets and `forget` superseded ones.
- `chat-memory.json`: up to 40 dated bullets, shown in the Memory fold with × to delete.

### API

- `GET /api/chat` → `{session: {id, started_at, messages, queue, later, surfaced, focus, ask}, memory, engine, busy}`. Reconciles the queue against the cached board on every call (drops gone/answered cards, appends new candidates).
- `POST /api/chat` `{token, kind, …}` with `kind` one of `start`, `say {text}`, `rerank`, `pick {choose, over}`, `event {type: answered|skipped|later|jumped, id}`, `forget {index}`, `engine {name}`. Returns the same state. 409 while a model turn is in flight.

## Files (all under `automations/sswt-board/` unless noted)

New:
- `chat.py` — candidates, digest, prompt, output validation, reconcile, session/memory/choices persistence (via `state.py`), heuristic order (server port of `priority.js` `P.tier`).
- `engine.py` — `ask(system, user, schema) -> dict` with engines `haiku` (`claude -p --model haiku --effort low --tools "" --strict-mcp-config --setting-sources "" --disable-slash-commands --no-session-persistence --system-prompt … --json-schema … --output-format json`, prompt on stdin, empty sandbox cwd, `ANTHROPIC_API_KEY` removed, 90 s timeout), `fake` (deterministic; default under `SSWT_BOARD_DRY_RUN=1`, forced by `SSWT_BOARD_CHAT_ENGINE`), and a registered-but-hidden `luna` slot.
- `static/chat.js`, `static/chat.css` — rail, messages, pairwise block, composer, memory fold.
- `tests/test_chat.py`, `tests/test_engine.py`, `tests/check_chat.cjs`.

Changed:
- `serve.py` — `/chat` route (serves `board.html`), `GET`/`POST /api/chat` behind the existing token and local-only gates, docstring.
- `static/board.html`, `static/productivity.html` — "Chat" nav link; `chat.css` and `chat.js` tags.
- `static/board.js` — one hook in `renderBoard` (`if (SB.chat?.on) return SB.chat.render(board)`), as `groups` does.
- `static/pane.js` — in `P.run`, call `SB.chat.answered(id, …)` instead of closing when chat is on; Skip/Later buttons in the header; `×` means Skip in chat mode.
- `static/keys.js` — confirm typing in the composer never triggers letter picks or card navigation.
- `tests/check_ui.cjs` — run `check_chat.cjs`.
- `automations/README.md` (sswt-board section), `adr/0004-sswt-board-server-state.md` (three new state files), `docs/plans/sswt-board-chat.md` (this plan).

## Refinements made at dispatch (2026-12-21)

- `POST` kinds that need the model (`start`, `say`, `rerank`) start a background thread and return at once with `busy: true`; the page polls `GET /api/chat`. The server is a `ThreadingHTTPServer`, so state changes need one lock.
- The engine builds the child env from an allowlist (`HOME`, `USER`, `LOGNAME`, `PATH`, `TMPDIR`, `SHELL`, `LANG`) instead of deleting names, so no `ANTHROPIC_*` or `CLAUDE_CODE_*` value reaches the child.
- A card on an offline host is listed but never surfaced: the board already refuses to send to it.
- `P.run` sets `sent` only outside dry run, so advancing after an answer needs its own dry-run path for `check_chat.cjs`.

## Execution

**Implemented by the existing session `sswtboard`, not this one (Jake, 2026-12-21).** Once this plan is approved, this session copies it to `~/code/ai-tools/docs/plans/sswt-board-chat.md`, finds `sswtboard` (ListAgents / `superset` session list), and sends it a brief pointing at that path with the Decisions above. The steps below are for `sswtboard`; if it already has an ai-tools worktree, it uses that instead of creating one in step 2.

1. Copy this plan to `docs/plans/sswt-board-chat.md` in the ai-tools worktree; punch in (`punchin.py --workspace <worktree> --ticket none …`).
2. Create one Superset workspace for ai-tools on branch `jake/sswt-board-chat` (jake2 if the project is registered and `host-mem check` has a slot; otherwise local with `--host 896a8c9f35f5ec59973774b4262feb71`). Never edit the root checkout or `~/.ai-tools`.
3. **Spike first (30 min):** run the `haiku` argv by hand from a launchd-like env (`env -i HOME=… PATH=…`). Confirm sign-in works with `--setting-sources ""` and `--tools ""`, where the structured result lands in the JSON, and the latency. Fallbacks: drop `--setting-sources ""` (use `--settings '{"hooks":{}}'`), or parse a fenced JSON block from `result`. Record the outcome here.
4. **Server** (`chat.py`, `engine.py`, `serve.py`, Python tests) and **UI** (`chat.js`, `chat.css`, HTML, `board.js`/`pane.js`/`keys.js` hooks, `check_chat.cjs` against a routed `/api/chat` fixture) are independent once the API above is fixed: two `implementer` agents in the same worktree with disjoint file ownership, local checkpoint commits, no push.
5. Integrate, run everything in Verification, write README/ADR, one commit.
6. **Luna** (later, separate commit): fill the `luna` engine with the `codex exec --model gpt-6-luna --output-schema` pattern, add the engine picker to the chat header.

## Verification

- `python3 -m unittest discover -s automations/sswt-board/tests` — new: candidates (needs-you, checkpoint, snoozed excluded), digest handles and truncation, output validation (unknown handles, omitted candidates, repeated pair, caps), reconcile, pick logging, memory remember/forget/cap, dry-run file suffix, engine argv (no API key, no tools, sandbox cwd), engine failure → heuristic fallback, route gates (token, local origin, `*.ts.net` refused, 409 while busy).
- Browser: dev server `SSWT_BOARD_DRY_RUN=1 SSWT_BOARD_STATE_DIR=$(mktemp -d) python3 serve.py --port 8426`, then `playwright-lock run node tests/check_ui.cjs`. `check_chat.cjs` asserts: three columns at 1280px; rail lists every session card in the fixture; numbered queue order; surfaced card is the pane's card; a pairwise click posts `pick` and opens that pane; a dry-run Send advances to the next card; typing letters in the composer toggles no pick; the 460px collapse; no page errors.
- Live, same dev port with `SSWT_BOARD_CHAT_ENGINE=haiku` (actions still dry-run): start a session against the real board, answer a pairwise question, type a priority, reload (session restores), confirm `chat-memory.json` and `chat-choices.jsonl` appear in the temp state dir and no new transcript appears under `~/.claude/projects`.
- UI sign-off evidence per `skills/ui-hygiene`: wide and narrow screenshots, light and dark, with a populated queue.
- Ship: merge to `main` and push (needs Jake's go on this Mac: the standing push grant doesn't cover `~/code/ai-tools` here), let `~/.ai-tools` pull, `launchctl kickstart -k gui/$(id -u)/com.jake.sswt-board`, open `http://127.0.0.1:8425/chat`.

## Open threads

- [x] Spike result (2026-12-21, Claude Code 2.1.354, jake1): the planned argv works as written, `--setting-sources ""` and `--tools ""` included.
  - **The child env must carry `USER`.** With only `HOME` and `PATH` every variant failed with "Login expired" (rc 1, `is_error: true`). Adding `USER`, `LOGNAME`, `TMPDIR` and `SHELL` fixed it.
  - The validated object is in `structured_output`; `result` holds the same JSON as text. `is_error` must be checked: a failed call still says `subtype: "success"`.
  - 2.3 to 3.1 s per turn with a two-session prompt. Without `--setting-sources ""` it took 4.7 s, loaded about 5k more tokens and leaked Jake's status-line rule into the output.
  - A free-string `surface` is unreliable: two of three runs returned junk (`chatspike`, a status line). Constrain handles with an `enum` built from this turn's digest.
  - No transcript was written under `~/.claude/projects`.
- [x] Server-side "which first?" (Jake, 2026-12-22): when a successful turn on an untouched session leaves `ask` null, `chat.server_ask` offers the top two unskipped cards if starred, tier and wait kind all match; off once a focus is set or 20 picks are logged (`ASK_UNTIL_PICKS`), and never for a pair already in `asked`.
- [ ] Luna engine and the engine picker (step 6).
- [ ] After a week of picks: is distilled memory enough, or does ranking want a small deterministic score from `chat-choices.jsonl`?

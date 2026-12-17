# ADR 0004: sswt board keeps its page state on the server

- **Status:** Accepted; implemented in `automations/sswt-board/` (`state.py`, `marks.py`, `snooze.py`, `notify.py`)
- **Decision date:** 2026-12-10

## Context

The sswt board (`automations/sswt-board/`, launchd `com.jake.sswt-board` on port 8425) is opened from several places: the narrow Superset sidebar, a wide browser window, and the phone over Tailscale Serve. Its filters, pill order, theme, layout, sort and ⋯ toggles lived in each browser's localStorage, so every place drifted. New features also need state that no browser can own: priority stars (★) that agents set from the CLI (`sswt-board star CON-123`), snoozes that end on a stage change seen by the server's poll, and notifications that fire with no page open.

## Decision

The board keeps its state in small JSON files on the Mac that runs it, under `~/.claude/state/sswt-board/` (overridden by `$SSWT_BOARD_STATE_DIR`), next to the existing `overrides.json`:

| File | Holds | Written by |
|---|---|---|
| `prefs.json` | `filters`, `order`, `display` (theme, `layout_narrow`/`layout_wide`, sort, ⋯ toggles) | `POST /api/prefs` |
| `marks.json` | priority stars by typed key (`session:`, `branch:`, `pr:`, `ticket:`) | `POST /api/mark`, `sswt-board star/unstar`, the poll |
| `snoozes.json` | snoozed card ids with `until` or the stage to wait out | `POST /api/snooze`, the poll |
| `notified.json` | ids of the cards that needed Jake on the last poll | the poll |

- `state.py` owns the files: atomic writes (temp file plus rename) under one lock, and an allowlist (`clean_pref`) for every pref value.
- The page gets the prefs inlined at load, so nothing flashes, and POSTs changes debounced. `display` keys are POSTed one at a time and merged server-side, so two open pages don't overwrite each other's keys. Layout is kept per width class (`< 900px` is narrow).
- Writes need the page token and are refused over `*.ts.net`: the tailnet page reads the prefs and keeps its own changes for that tab only.
- The poll writes with a re-read-before-write guard: an entry whose `set_at` changed during the poll is left alone.
- Under dry run (`SSWT_BOARD_DRY_RUN=1`) each file is `<name>.dry-run.json`, so a test server never touches the real ones.
- localStorage values from before move to the server once, then are removed from the browser.

### Verified handoffs

The board attaches a verified handoff to the live Codex card using its Paradev host, workspace, and terminal IDs. It uses the receipt's Codex session ID when the board has no live binding and ignores receipts that conflict with a known binding. Source tabs may close without losing the successor's provenance. A receipt never creates a card.

The local board reads verified receipts from its own Claude config. For jake2 it retrieves only the identity fields for currently visible Codex terminals over the existing authenticated Paradev relay. The collector batches new terminal IDs and retries once after at least a minute to allow the handoff to finish writing. Transport failures leave the normal board available. Briefs and their private file paths stay on the source host.

## Alternatives considered

- **Keep localStorage.** No CLI or poll access, and every browser drifts.
- **One combined state file.** Simpler, but every poll would rewrite prefs it never touches, and one bad write would lose everything.
- **SQLite.** More than a few small maps need; plain JSON is inspectable and Python-stdlib on `/usr/bin/python3`.

## Consequences

- State is per Mac: jake1 and jake2 each have their own stars, snoozes and prefs. That fits, since each board shows the same hosts but runs on one Mac.
- A new pref needs an entry in `state.NAMES`/`clean_pref` and in `prefs.js`; an unknown name is refused with a 400.
- The files are not in git and not synced. Deleting one resets that part of the board (the folder also holds `overrides.json`, the manual holds).

## References

- `automations/README.md`, sswt-board section
- `automations/sswt-board/tests/test_marks.py`, `tests/test_snooze.py`, `tests/order_logic.cjs`

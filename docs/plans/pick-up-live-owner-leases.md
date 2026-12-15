# Pick-up: lease live-owned items mechanically, on every run

> **Suggested execution:** Sonnet with medium reasoning — the design is settled here and the code is a contained pass in one module plus doc edits and tests that follow existing patterns. Step up to Opus if the dry run against real `.in-progress/` folders turns up owner phrasings the matcher below doesn't cover; step down to Haiku for the doc-only edits once the code lands.

## Status

- 2026-12-15: plan drafted and presented to Jake for approval.
- 2026-12-15: Jake chose A (sync --reap), E (anchored matching), H (never lease an unverifiable owner), K (drop the model fallback) and N (implement). Implemented as below; tests green.

## Decisions

Jake's answers (2026-12-15), all the recommended option:

1. **Where the finder runs:** inside `inprogress.sync(..., reap=True)` (the public `sync()`, never `sync_locked()`). `--reap` already means "reconcile leases with live sessions"; adoption is the other direction of the same check. Every caller that matters already passes it: pick-up step 2 (normal and `sweep`), the pick-up-nudge hook, and `lease.py reap`. Plain `sync` (close-out steps 0 and 10, wrapup-repos, pick-up step 5's reset) does not adopt, so an owner session's own close-out never re-leases its items to itself.
2. **Owner matching:** anchored only. An owner is a full `sessionId`, or a live session's current `name` in backticks, that follows the word `Owner` on the same line, in the item's own lines or in its `## section`'s prose. Bare ids or names anywhere else never count. More than one distinct live candidate for an item means no lease.
3. **Owner that can't be checked here** (another host, or a non-Claude provider): never adopted. The item stays in `open.md` as a normal pick-up item. Existing leases with an `unknown` owner keep today's behavior (held until released).
4. **Model fallback in step 3:** removed. The free-text "a live session may already own an item" judgment is replaced by the mechanical pass plus a writer-side rule (Approach §4) that makes owners findable.

Settled earlier (Jake, not open): items a live session owns are leased to it, not offered and not scheduled; the check runs on every pick-up run including `sweep` and on the nudge hook path; removals never go in Decisions.

## Findings

- **The prose check is skipped in sweep.** `skills/pick-up/SKILL.md` Sweep mode says "Never claim a lease" and skips step 4; step 3's owner paragraph needs a model call to `lease.py claim`, so the nudge-triggered sweep never leases.
- **Owners rarely appear in the item itself.** Dry run (`/private/tmp/claude-501/s/084125170088/scratchpad/dryrun.py`) on woodrow's four hand-leased items in `claimed.md` against the live records in `~/.claude/sessions/*.json`:

  | Item (section) | Hand lease | Item lines only | + section prose, any id | + section prose, any backticked name | `Owner`-anchored |
  |---|---|---|---|---|---|
  | ThinkPad-first layout | 73e1e05a | none | 73e1e05a ✓ | none | 73e1e05a ✓ |
  | AI chat pins | eefa2f18 | none | none | none | none |
  | Ask Folio AI from summaries | 9608f52b | none | none | none | none |
  | Value selector visual language | 5c6fb50f | none | **9608f52b ✗** ("Coordinating session …") | 5c6fb50f + 9608f52b (former name `refine-value-verification`): ambiguous | 5c6fb50f ✓ |

  The anchored rule gets 2 of 4 right with no wrong lease. An unanchored id match leases Value selector to the wrong session. The other two items name only jake2 Superset workspace ids (`5b569b0c`, `046078c5-…`), which no local record maps to a session; no text matcher finds them, so the writer-side rule has to.
- **Session records:** each `~/.claude/sessions/<pid>.json` has `pid`, `sessionId`, `name`, `cwd`, and `formerNames` as a list of `{name, until, sessionId}` objects. 24 live names on 2026-12-15 include generic words (`scrollbar`, `Session audit`), so an unbacktick'd name match would misfire.
- **`cwd` does not scope ownership.** eefa2f18 owns a woodrow item but its `cwd` is `~/.paradev/sessions/shimmer-promise-d4583f6f`. With the `Owner` anchor, repo scoping isn't needed.
- **`claim` can't hand a lease to another session.** `inprogress.claim` raises `PermissionError` (exit 3) when a different live session holds the item. If the predecessor's item is adopted (it's live and named), the successor in a handoff is locked out. A transfer path is needed.
- **Close-out re-adoption race.** Close-out releases its leases while the session is still live. If another session's `sync --reap` runs before the closing session exits, an `Owner:` line naming it would lease the item straight back. `release` has to retire the anchor.
- **`session_state` and the hook can't use fake records in tests today.** `sync` calls `state(session, host, provider)` without a sessions dir, and the nudge test runs the real hook.

## Open threads

- [x] Jake answers Decisions 1–4 and approves implementation (A, E, H, K, N on 2026-12-15)
- [x] Re-run the dry run over every repo's `.in-progress/` on jake1 after implementing: woodrow adopts ThinkPad → 73e1e05a and Value selector → 5c6fb50f as expected, plus three scheduled items in those owners' sections (S4/S5/S7 and the screenshot-pr viewport item → 73e1e05a; File vs Value → 5c6fb50f). ai-tools, api, internal-tools, folio-platform and dotfiles adopt nothing.
- [ ] [on jake2] After deploy, check `sync --reap` on jake2 adopts jake2-owned items there (owners live only on that host)
- [ ] Decide later whether Codex sessions get adoption (no local session-record format with names today; out of scope)

## Approach

### 1. `inprogress.py`: live records and the adoption pass

- `live_sessions(sessions_dir=None)`: read `~/.claude/sessions/*.json` once, keep records whose `pid` answers `os.kill(pid, 0)` (or `PermissionError`), return `[{sessionId, name}]`. The dir comes from the argument, else `$IN_PROGRESS_SESSIONS_DIR`, else `~/.claude/sessions`. `session_state` uses the same resolution so tests can fake both.
- `OWNER` regex: `\bOwner\b` (case-insensitive, not preceded by `Former `/`Released `) followed on the same line by either a full UUID-form `sessionId` or a backticked token. Resolve each hit against the live records: id equality, or exact current `name` equality. Unresolved hits are ignored.
- `_adopt(docs, now, sessions, exclude=())`: for each item in `open.md` and `scheduled.md` with no lease, scan the item's lines plus the non-item prose of its `## section` (in the same file, and in `open.md` for items in side files, since sections keep their headings). Collect distinct live owners. Exactly one, not in `exclude`: append `- Lease: <id> | claude | <local host> | expected <now+4h>` under the item. Then `_tidy` moves it to `claimed.md`. Returns `[(first line, sessionId, name)]`.
- Hook it into public `sync()` only when `reap=True`, after `_reap` and before `_tidy`, inside the same lock. `sync_locked` keeps its signature for `claim`/`finish`/`release`, which never adopt.
- Report: add `adopted: ["<id8> (<name>): <first line[:80]>", …]` to the sync JSON so pick-up can name the owner without reading `claimed.md`.
- ~~CLI `--exclude-session`~~: dropped during implementation. Plain `sync` never adopts and `release` retires anchors, so no caller needs it.

### 2. `inprogress.release` retires owner anchors

When `release(workspace, session)` drops a session's leases, it also rewrites `Owner` anchors that resolve to that session (id, or its current name passed in by the caller from the live record) to `Former owner`, in `open.md`, `scheduled.md` and `claimed.md`. The text stays readable; the matcher skips it. This closes the close-out race without a state file.

### 3. `lease.py`: transfer and name resolution

- `claim --from <holder-id>`: allowed to replace a live lease only when `--from` names the current holder. Handoffs use it to move an adopted item to the successor.
- `claim --session` accepts a live session's `name` and resolves it to the id (error, exit 2, if zero or several live records have that name), so a writer who knows only the name can still lease correctly.

### 4. Writer-side rule (makes the other half findable)

- `instructions/development/shared.md` "Lease, don't schedule…": when an item names its owner, write `Owner: <full session id>` (or `` Owner: `<name>` ``), never a workspace id or a bare mention; prefer leasing directly. A handoff moves the lease with `claim --from`.
- `skills/close-out/SKILL.md` step 4 rule: same format; step 10 stays plain `sync` (no adoption). Close-out's release (and self-destruct's) relies on §2.
- `skills/handoff/SKILL.md`: when the successor takes over items the predecessor leased, run `lease.py claim --from <predecessor> --session <successor>`. (Cloud handoffs don't write `.in-progress/`; unchanged.)

### 5. `skills/pick-up/SKILL.md`

- Intro: the automatic writes are `sync --reap` (which now also leases items naming a live owner) and step 5.
- Step 3: replace the owner paragraph with: items listed in sync's `adopted` are already leased; name each owner in Notes in one line. No model judgment, no manual `claim`.
- Sweep mode: "Never claim a lease" becomes "never claim a lease yourself; `sync --reap` leasing owned items is expected". The final report lists `adopted` items alongside removals.

### 6. Nudge hook

`hooks/pick-up-nudge.py` already calls `sync(root, reap=True)`, so it adopts with no code change beyond surfacing it: when `adopted` is non-empty, add one note ("Leased N items to their live owner sessions"). Because adoption runs before the count, a repo whose open items are all owned no longer triggers a sweep. Update the docstring and `hooks/README.md` "The folder".

### 7. Docs and ADR

- `adr/0003-in-progress-folder.md`: add a dated "Update" paragraph under Decision describing adoption in `sync --reap`, the `Owner:` anchor format, `Former owner` retirement and `claim --from`. It changes a cross-tool convention, so the ADR rule applies. Keep status Accepted.
- `automations/advance-roadmap/lib/inprogress.py` and `lease.py` module docstrings.

### Test plan

Python (`python3 -m unittest discover -s automations/advance-roadmap/tests -p 'test_*.py'`), using a temp sessions dir with a record whose `pid` is the test process's own pid (live) and one with an unused pid (dead):

- `test_inprogress.py`
  - id after `Owner` in section prose adopts; the item moves to `claimed.md` with a local-host lease
  - backticked name after `Owner` adopts; the same name as a bare word, or backticked without `Owner`, does not
  - `Coordinating session <live id>` without `Owner` does not adopt (the Value selector case)
  - two live owners in scope: no lease
  - dead owner: no lease; owner id from a record that doesn't exist (other host): no lease
  - already-leased item untouched; scheduled item with a live owner is adopted
  - `sync(reap=False)` never adopts; `--exclude-session` skips that owner
  - `adopted` appears in the report
  - `release` rewrites that session's anchors to `Former owner`, and a later `sync --reap` doesn't re-adopt
- `test_lease.py`
  - `claim` never adopts other items as a side effect
  - `claim --from <holder>` transfers a live lease; without `--from` it still exits 3
  - `claim --session <name>` resolves a unique live name; ambiguous or unknown name exits 2
- `hooks/tests/pick-up-nudge.test.sh` (with `IN_PROGRESS_SESSIONS_DIR` pointing at a fake record using `$$`)
  - a stale-week `open.md` whose only item names a live owner: item lands in `claimed.md`, no SWEEP, note mentions the lease
  - same item with a dead owner: SWEEP as today

Also run the dry run script against woodrow before pushing: expect ThinkPad → 73e1e05a and Value selector → 5c6fb50f only (both are already leased, so a real run is a no-op).

### Commit, push, deploy

Stage only the files above by path (another session has uncommitted edits in `automations/reap-sswts/`, `instructions/providers/claude-development.md` and `output-styles/zen.md`; never `git add -A`). Commit, push `main`, then:

```bash
git -C /Users/jake/.ai-tools fetch -q origin
/Users/jake/.ai-tools/bin/ai-tools-clone-lock run -- git -C /Users/jake/.ai-tools merge --ff-only -q origin/main
git -C /Users/jake/.ai-tools rev-parse --short HEAD   # must match the pushed commit
```

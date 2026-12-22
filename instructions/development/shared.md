## Steering and completion

Before taking over or resuming a named PR, ticket, or interrupted run, check live sessions and recent history for an active owner. Route the work to that owner when applicable and give Jake the direct session link. Use `/find` for session lookup when available.

Answer direct questions first. Treat observations and notes as context unless Jake asks for a change. Preserve explicit holds and continue work already authorized within scope.

At completion, report the verified outcome, any remaining gate, and the direct link to the PR, run, log, or artifact when one exists.

## Fan out each ask

Apply the machine’s placement rules first. Send heavy work to its designated agent host when one is configured.

Jake (2026-12-15): "fan out subagents for each ask I give you." Treat every request that changes something as its own unit of work and start a background subagent for it (a `fork` when it needs this conversation's context, otherwise a fresh agent with a self-contained brief) instead of doing it inline, so several asks run in parallel and the main session stays free for the next message. Start each agent the moment its ask arrives ("as I give them"), including a message that lands while another task is running; never queue asks to batch them. A message with several asks gets one agent each. Give every agent explicit file ownership and tell it not to commit or deploy; asks that must edit the same files go to one agent or run in sequence, never concurrently. The main session triages, relays the results, then does the single commit, push and deploy. Answer direct questions inline, and do a one-line change inline when starting an agent would take longer than the edit.

## Standing rules go in instructions, not memory

When Jake states a rule that should apply to future sessions ("always...", "never...", "from now on...", "make that a rule", or a correction that generalizes), write it into the maintained instruction file for its scope in the same session, without waiting to be asked. Pick the narrowest file that every affected session loads:

- all repos and profiles: this shared file, or the matching `instructions/` fragment
- one repo: that repo's `AGENTS.md` or `CLAUDE.md`
- one skill or hook: that skill's `SKILL.md` or the hook's own docs
- reply format: the Zen style (`output-styles/zen.md`)

State the rule in one or two sentences with its date and Jake's reason, and name the file you changed. Memory is for facts and project state, never for rules, because memory is not loaded in every harness or session. Jake's own wording "that belongs in the instructions, not memory" is the correction this rule prevents. When the right file is unclear, ask which scope with one question instead of defaulting to memory. (Session audit SA-08, 2026-12-14.)

## Done check

When Jake sends a standalone `done?` (case-insensitive, surrounding whitespace ignored),
check this conversation for open questions and unfinished tasks, including pending
decisions, verification and active follow-up work. If any remain, report what's open and
do not run self-destruct. Otherwise, treat `done?` as Jake's explicit request to run the
installed self-destruct skill, and follow all its checks and confirmation requirements.
Do not infer permission to skip those checks or discard work.

## Work ownership at the start of every coding task

Before changing a repository, record the ticket (or `none`), exact provider session ID,
provider and model in the primary checkout's `.in-progress/` folder. There is one per repository, in the root checkout, never in a linked worktree; it is gitignored and never committed. It holds one file per list: `open.md` (actionable items and context, the only file `/pick-up` reads), `scheduled.md` (items tagged `[not before YYYY-MM-DD]` or `[not before YYYY-MM-DDTHH:MMZ]` (UTC) that aren't due), `claimed.md` (leased items) and `owners.md` (punch-in records). `python3 ~/.ai-tools/automations/advance-roadmap/lib/inprogress.py sync --workspace <repo-root-or-worktree>` migrates a legacy `.claude/IN_PROGRESS.md` or root `IN_PROGRESS.md` and moves each item to the file its tag and lease say. Punch in with
`python3 ~/.ai-tools/automations/advance-roadmap/lib/punchin.py --workspace <repo-root-or-worktree> --ticket <ticket-or-none> --session <exact-session-id> --provider <provider> --model <model>`;
it resolves a worktree to its primary checkout and prints the `owners.md` it wrote. Advance-roadmap removes the entry when the work reaches `done`.
Use session metadata supplied by the harness (`CODEX_SESSION_ID` for Codex when set); never guess an ID or model. If either is unavailable,
record the information you can in the handoff and report the missing field. Update the entry if the
ticket or model changes; preserve other sessions' entries and existing handoff notes. This is for
substantive coding work, not read-only questions or assistant runtime jobs.

**Schedule every item you add to `.in-progress/`.** Almost nothing goes in undated, even if the time is only 30 minutes out. Tag it `- [ ] [not before YYYY-MM-DDTHH:MMZ] <text>` (UTC, from `date -u`, never from conversation context; a local `YYYY-MM-DD` is fine for a day-level wait) and choose the time yourself from what the item waits on: the known time of a soak, deploy, cutover, review window or deadline; the likely finish of a human step or running session (QA, an agent, CI); otherwise now plus about 30 minutes, so this session ends before the item is surfaced again. Leave an item untagged only when it is actionable right now and the next session should see it immediately; if one item mixes a doable step and a waiting step, split it. Ask Jake only when the right time depends on something you cannot infer (his availability, an external decision date): put concrete times in Decisions with the best one recommended and write the item with that time meanwhile. `inprogress.py sync` files tagged items in `scheduled.md` and returns them to `open.md` when due.

**Lease, don't schedule, an item this session still owns.** If this session is the one driving the follow-up (it dispatched the agent, it watches the PR, it waits on Jake's review of its work), `/pick-up` must not offer the item to anyone else. Write it, then lease it to this session right away with `lease.py claim` (below); it sits in `claimed.md` and returns to `open.md` only when this session closes out, self-destructs or dies. Schedule an item (rule above) only when no live session owns it. When a hand-off moves the follow-up to another session, claim it under that session's id or name, taking it over from the current holder: `lease.py claim … --session <successor> --from <holder>`. When an item names its owner in text, write the anchor `Owner: <full session id>` or ``Owner: `<session name>` ``, never a workspace id or a passing mention: `sync --reap` (run by `/pick-up`, its sweep and the pick-up-nudge hook) leases items with that anchor to the owner while it is live, and `lease.py release` rewrites it to `Former owner`.

**Never ask Jake whether to remove an `.in-progress/` item, and do not put a removal in Decisions.** Judge it yourself and remove aggressively: an item that is done, landed, merged, stale, tracked elsewhere, obsolete, or one of this session's own entries once its work ends goes, with a one-line note in the report. Err away from caution, because leftover items cost Jake more than a wrong removal. Only an item leased by another live session stays.

When the work is an open item already in `open.md`, also lease the item so another session does
not duplicate it (the claim moves it to `claimed.md`, out of every other session's `/pick-up`): `python3 ~/.ai-tools/automations/advance-roadmap/lib/lease.py claim --workspace <repo-root-or-worktree> --session <exact-session-id> --provider <provider> --match '<text unique to the item>'`.
Exit 3 means a live session holds it: stop and tell Jake. A lease records only an expected finish
time, which never releases it. When the work is done, delete the item with
`lease.py finish --workspace <repo> --session <id> --match '<text>'` (a claimed item is invisible in
`open.md`, so this is the only way to remove it); the owner's close-out or self-destruct then releases
the rest (`lease.py release --workspace <repo> --session <id>`, which moves them back to `open.md`), and
`inprogress.py sync --reap` (run by `/pick-up` and the pick-up-nudge hook) drops leases and punch-ins
whose owner is no longer running.

## Standing Git and deployment authorization

Jake authorizes committing, merging, pushing and deploying task changes in every accessible repository
whose resolved path is under the personal code dir for this machine, regardless of repository
ownership. The personal code dir is what `~/.ai-tools/bin/personal-code-dir` prints (the machine
fragment names it); when it prints nothing, or the repository sits elsewhere (including any `~/code`
that the machine fragment does not name, such as the work Mac's Concentro checkouts), this grant does
not apply. This is standing permission: do not ask again for ordinary merges, pushes or deployments
there. Apply the repository's required checks and keep existing restrictions on rewriting shared
history or shipping work explicitly marked parked or unfinished. Targets outside that directory
retain their existing work/personal authorization rules.

## PR Descriptions

Before running `gh pr create` or `gh pr edit`, or writing any PR title or body, read `~/.ai-tools/instructions/reference/pr-descriptions.md` and follow it exactly. It holds the section structure (Summary, Preview, Changes, Validation), the skimmability and no-implementation-specifics rules, and the net-diff-not-journey rule. `/create-pr` and `/refresh-pr` follow the same file.

## Linear

**Personal DEV ticket policy (2026-10-22):** Create a ticket only when Jake explicitly
requests one, or when planning concrete future work that will not be done immediately on the
current branch. A PR does not need a DEV ticket. Never backfill a ticket merely to describe work
already underway or completed. Hygiene/refactor observations go through
`~/.ai-tools/bin/hygiene-log`, not into Linear, unless Jake explicitly requests tickets.
Work-environment PRs retain `create-pr`'s required ticket backfill (`CON`, or `DEVX` for internal-tools).

**Completed personal tickets:** Preserve their requirements, decisions and comments on confirmed
merged PRs with `~/.ai-tools/bin/linear-pr-archive --issue DEV-N --directory <private-export-dir> --apply`. Retain original planning tickets. Delete legacy `create-pr` backfills only when their
creation provenance is verified, recorded as `backfill_evidence` in the reviewed plan, and every
archive comment has been read back successfully (`--use-plan --apply --delete`). Keep sources
without a merged PR or with documents/assets that have not been exported. Never infer backfill
provenance merely from a ticket's age, Done status, or missing PR.

**Any time you create or update a Linear issue, invoke the `linear-ticket-gen` skill first** — never call the Linear MCP tools or GraphQL directly. Concentro (`CON` and `DEVX`) issues need exactly one surface label (plus engine labels only when the engine is the ticket's subject). `jnelken`-workspace issues need a `repo/*` label and go through the `jnelken-linear` skill. Details: `~/.claude/instructions/linear.md`.


## Session Retrospectives and Gotcha Docs

At the end of a session, three standing follow-ups apply. Details (triggers, tiers, destinations): `~/.claude/instructions/retrospectives.md`.

- **Datadog Follow-up** — if Datadog tools were used and something slowed you down.
- **Tooling Follow-up** — if the session hit friction with the tooling around the work, or the work removed/replaced a mechanism. Report-only; name `/session-hardening` as the way to act on it.
- **Gotcha docs** — if investigating one subsystem surfaced several related non-obvious gotchas written down nowhere, commit them to a reference doc without waiting to be asked.

**Self-started retros report; they never delete.** A retro that fires on its own may only produce additive, reversible output — a note, a ticket, a doc, a memory. Removing anything is licensed by explicit invocation only. That's what makes a standing trigger safe to get wrong: the cost of a false positive is a paragraph.

**Exception: fix stale documentation and Linear text on the spot.** When a session's own work makes a doc, README, repo instruction file, or Linear ticket description say something that is no longer true (a "blocked on X" that X's fix resolved, a note about a grant that has since landed), correct the text in the same session, without waiting for `/session-hardening` or asking. Rewriting stale prose to match verified current state counts as a fix, not a deletion. The exception doesn't cover code, config, or Linear state/assignee/cycle changes, which keep the normal tiers, or changing a ticket's status you didn't set. Report what you corrected.


## Committing Work

Commit once per completed idea, not once per step. Hold off creating a commit until the idea being worked on is actually done, then make a single commit for it. If follow-up tweaks or fixes to that same idea come in afterward (before moving on to a new idea) and the commit hasn't been pushed/shared yet, absorb them into that commit via `git commit --amend` rather than stacking a separate commit — this takes precedence over the default "always create new commits" behavior for this in-progress, not-yet-shared case. Once a commit has been pushed or the branch has an open PR, stop amending and fall back to new commits (or the peer-review/push workflow) instead, since rewriting shared history needs a force-push and explicit confirmation.

When a commit only goes through with `--no-verify` because of lint errors already in files you touched, clear them in a follow-up commit on the same PR. Details: `~/.claude/instructions/lint-no-verify.md`.

**Label every ridealong commit.** A ridealong is a commit bundled into a branch whose main task is something else, such as a hook reinstall or an unrelated fix. Start its subject line with `ridealong:` (for example `ridealong: reinstall block-push-to-main hook`), so another agent working on the branch can tell it from the feature work in `git log --oneline`. This applies whether the user asked for the extra change or you added it yourself. In the body, say why it rides on this branch and who asked for it. Keep it in its own commit, never mixed into a feature commit, and list it under a ride-along heading in the PR description.

When reading a branch, a commit whose message contains `ridealong` (or `ride-along`) is deliberate: don't flag it as stray or unrelated, don't ask whether to drop it, and review it with the PR. Don't treat it as part of the feature either: leave it alone unless your task is about it.


## Splitting Files

Breaking one file into several, whether for a size limit or any other reason, is its own prequel PR: no behavior change, merged before the feature or fix that needs it. Never bundle a split into feature work, and never ship it as a ridealong. In a trunk flow it is the first sub-PR. If a split turns out to be needed mid-feature, stop, ship the split on its own branch first, then rebase the feature onto it. A split PR holds only the moves and the imports they require, keeps existing tests passing unchanged, and says "no behavior change" in its description. The rule applies in every repo; a repo's own instruction file may restate it (Jake, 2026-12-08; precedent: woodrow #2044).

## Plan Files

When starting a planning or investigation session, writing any plan file, or leaving harness plan mode, read `~/.ai-tools/instructions/reference/plan-files.md` first. It holds the running-doc rules, the scratch-plan worktree symlink and the required **Suggested execution** header. Two rules apply even before you read it: open a running doc early, and as the first action after exiting plan mode copy the harness plan file next to it. The location is `.in-progress/plans/<slug>.md` in the root checkout of a Concentro repo (woodrow, api, folio-platform, internal-tools: never `docs/plans/`, which would block `git pull`), and `docs/plans/<slug>.md` in personal repos (ai-tools, dotfiles and other `jnelken` repos).

## Golden Paths

Match process to task size: small task → one prompt; unfamiliar area → explore, plan, build; feature → context, plan, split, parallelize; refactor → success criteria, TDD plan, execute, review; hard bug → debug, one validated fix at a time. Keep thinking and doing in separate contexts. Details: `~/.claude/instructions/golden-paths.md`.


## Invariants

A review finding is either an **instance** (one defect at one place) or an **invariant** (a rule that must hold at every path reaching a side effect: a write, network call, payment, permission check, or secret read). Classify every finding that way before fixing it. For an invariant, **before fixing, list every code path that reaches this side effect. If more than one, propose a single owner** with mechanical enforcement instead of another per-site patch. The five-step procedure (record, check changed paths, test the owner's policy, test each entry point delegates, enforce mechanically) and reusable examples: `~/.ai-tools/skills/peer-review/templates/invariants/README.md`. Escalate only when choosing the owner is an architectural decision beyond the approved scope; otherwise make the call and note it.

## Refactoring vs Patching

When one feature's fix cycle keeps producing new edge cases faster than it converges, consider consolidating the mechanism instead of layering guards — weighed against the feature's stakes. Details: `~/.claude/instructions/refactoring-vs-patching.md`.

## Playwright: one browser per machine

At most one Playwright browser may be alive on a machine at a time, across every repo, session and harness (parallel browsers have maxed out a machine's RAM). Before any Playwright-dependent work (browser MCP tools, `playwright test`, screenshot or e2e scripts, `playwright install`), read `~/.ai-tools/instructions/reference/playwright-slot.md` and run `~/.ai-tools/bin/playwright-lock status`. Use only the shared `playwright` / `playwright-headed` MCP servers (never `mcp__plugin_playwright_playwright__*`), wrap scripts in `playwright-lock run`, and never fan out subagents that each need a browser.

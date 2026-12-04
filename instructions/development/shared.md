## Steering and completion

Before taking over or resuming a named PR, ticket, or interrupted run, check live sessions and recent history for an active owner. Route the work to that owner when applicable and give Jake the direct session link. Use `/find` for session lookup when available.

Answer direct questions first. Treat observations and notes as context unless Jake asks for a change. Preserve explicit holds and continue work already authorized within scope.

At completion, report the verified outcome, any remaining gate, and the direct link to the PR, run, log, or artifact when one exists.

## Done check

When Jake sends a standalone `done?` (case-insensitive, surrounding whitespace ignored),
check this conversation for open questions and unfinished tasks, including pending
decisions, verification and active follow-up work. If any remain, report what's open and
do not run self-destruct. Otherwise, treat `done?` as Jake's explicit request to run the
installed self-destruct skill, and follow all its checks and confirmation requirements.
Do not infer permission to skip those checks or discard work.

## Work ownership at the start of every coding task

Before changing a repository, record the ticket (or `none`), exact provider session ID,
provider and model in the primary checkout's `IN_PROGRESS.md`. There is one per repository: in the root checkout (`.claude/IN_PROGRESS.md`, or `IN_PROGRESS.md` if that is where the repo keeps it), never in a linked worktree. It is gitignored and never committed. Use
`python3 ~/.ai-tools/automations/advance-roadmap/lib/punchin.py --workspace <repo-root-or-worktree> --ticket <ticket-or-none> --session <exact-session-id> --provider <provider> --model <model>`;
it resolves a worktree to its primary checkout and prints the file it wrote. Advance-roadmap removes the entry when the work reaches `done`.
Use session metadata supplied by the harness (`CODEX_SESSION_ID` for Codex when set); never guess an ID or model. If either is unavailable,
record the information you can in the handoff and report the missing field. Update the entry if the
ticket or model changes; preserve other sessions' entries and existing handoff notes. This is for
substantive coding work, not read-only questions or assistant runtime jobs.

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

Default structure:

```markdown
## Summary
<One sentence: what problem exists (if applicable). One sentence: what the solution does. One sentence: impact or why it matters.>

## Preview
<label>: <deploy-preview URL of the changed screen, with any flag params>

## Changes
- High-level bullet describing a behavior or capability change
- High-level bullet describing a behavior or capability change

## Validation
- [ ] manual QA step
- [ ] manual QA step
```

Apply this when creating new PRs (`gh pr create`) and when editing existing ones (`gh pr edit`).

**Optimize every section for skimmability.** A reviewer should get the full picture in the time it takes to scroll past it — short lines, no filler words, no hedging. If a sentence can lose words without losing meaning, cut them.

**Summary** is 1–3 sentences max: problem → solution → impact. Omit whichever sentences don't apply (e.g. a pure refactor has no user-facing problem sentence). Keep it short enough that a reviewer can absorb it before opening the diff.

**Preview** applies only in repos with deploy previews (today woodrow); omit it elsewhere and when nothing is visible in a preview. Link the deepest screen that shows the change, not the app's front page, with `?<flag_key>=true` for any feature flag gating it; one `<label>: <url>` line per distinct screen; the bare host only for app-wide changes. The repo's PR guide owns the host and entity rules (woodrow: `docs/guides/pr-descriptions.md`; `pnpm run pr:create -- --preview "<label>: <path>"` fills the host in once the PR number exists).

**Changes** lists what changed at the behavior or capability level — not code mechanics. "Grouping state is now persisted per-view" not "moved grouping into useViewState hook." Omit this section for very small single-focus PRs where the Summary already says it all.

**No implementation specifics without a measurable impact.** Don't mention file names, file renames, function/variable names, line numbers, "refactored X into Y," or which layer/hook/module something moved to — a reviewer gets that from the diff itself. Only mention an implementation detail when it changes something a reviewer can observe or measure (latency, bundle size, query count, a new failure mode) — state the impact, not the mechanism. The one exception: a PR that is explicitly *about* a refactor or rename (the code change is the entire point) — there, name what moved.

**Validation lists manual QA checks only** — what a human should click through in the running app/system to confirm the change behaves as intended. Do not write "all tests pass," "ran lint," "typecheck succeeds," or list routine automated commands; CI already reports those.

**Describe the net diff vs the base branch, not the journey.** The reviewer only sees the final state — the diff between the base branch and `HEAD`. Do not reference scaffolding, false starts, or approaches that were tried and removed mid-branch; if it isn't on the base branch and isn't in `HEAD`, mentioning it just confuses the reviewer. When generating or refreshing a PR description, base it on `git diff <base>...HEAD` and the file-level changes that survive into `HEAD`, not on the per-commit log.



## Linear

**Personal DEV ticket policy (2026-10-22):** Create a ticket only when Jake explicitly
requests one, or when planning concrete future work that will not be done immediately on the
current branch. A PR does not need a DEV ticket. Never backfill a ticket merely to describe work
already underway or completed. Hygiene/refactor observations go through
`~/.ai-tools/bin/hygiene-log`, not into Linear, unless Jake explicitly requests tickets.
Work-environment CON PRs retain `create-pr`'s required ticket backfill.

**Completed personal tickets:** Preserve their requirements, decisions and comments on confirmed
merged PRs with `~/.ai-tools/bin/linear-pr-archive --issue DEV-N --directory <private-export-dir> --apply`. Retain original planning tickets. Delete legacy `create-pr` backfills only when their
creation provenance is verified, recorded as `backfill_evidence` in the reviewed plan, and every
archive comment has been read back successfully (`--use-plan --apply --delete`). Keep sources
without a merged PR or with documents/assets that have not been exported. Never infer backfill
provenance merely from a ticket's age, Done status, or missing PR.

**Any time you create or update a Linear issue, invoke the `linear-ticket-gen` skill first** — never call the Linear MCP tools or GraphQL directly. Concentro (`CON`) issues need exactly one surface label (plus engine labels only when the engine is the ticket's subject). `jnelken`-workspace issues need a `repo/*` label and go through the `jnelken-linear` skill. Details: `~/.claude/instructions/linear.md`.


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


## Plan Files

When starting a planning or investigation session, writing any plan file, or leaving harness plan mode, read `~/.ai-tools/instructions/reference/plan-files.md` first. It holds the running-doc rules, the scratch-plan worktree symlink and the required **Suggested execution** header. Two rules apply even before you read it: open a running doc early (`docs/plans/<slug>.md`, or the harness plan file in plan mode), and as the first action after exiting plan mode, copy the harness plan file to `docs/plans/<slug>.md` in the target repo.

## Golden Paths

Match process to task size: small task → one prompt; unfamiliar area → explore, plan, build; feature → context, plan, split, parallelize; refactor → success criteria, TDD plan, execute, review; hard bug → debug, one validated fix at a time. Keep thinking and doing in separate contexts. Details: `~/.claude/instructions/golden-paths.md`.


## Invariants

A review finding is either an **instance** (one defect at one place) or an **invariant** (a rule that must hold at every path reaching a side effect: a write, network call, payment, permission check, or secret read). Classify every finding that way before fixing it. For an invariant, **before fixing, list every code path that reaches this side effect. If more than one, propose a single owner** with mechanical enforcement instead of another per-site patch. The five-step procedure (record, check changed paths, test the owner's policy, test each entry point delegates, enforce mechanically) and reusable examples: `~/.ai-tools/skills/peer-review/templates/invariants/README.md`. Escalate only when choosing the owner is an architectural decision beyond the approved scope; otherwise make the call and note it.

## Refactoring vs Patching

When one feature's fix cycle keeps producing new edge cases faster than it converges, consider consolidating the mechanism instead of layering guards — weighed against the feature's stakes. Details: `~/.claude/instructions/refactoring-vs-patching.md`.

## Playwright: one browser per machine

At most one Playwright browser may be alive on a machine at a time, across every repo, session and harness (parallel browsers have maxed out a machine's RAM). Before any Playwright-dependent work (browser MCP tools, `playwright test`, screenshot or e2e scripts, `playwright install`), read `~/.ai-tools/instructions/reference/playwright-slot.md` and run `~/.ai-tools/bin/playwright-lock status`. Use only the shared `playwright` / `playwright-headed` MCP servers (never `mcp__plugin_playwright_playwright__*`), wrap scripts in `playwright-lock run`, and never fan out subagents that each need a browser.

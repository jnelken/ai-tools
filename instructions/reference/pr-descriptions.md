# PR Descriptions

Read before running `gh pr create` or `gh pr edit`, or before writing any PR title or body. `development/shared.md` points here; `/create-pr` and `/refresh-pr` follow it exactly.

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

**Validation lists manual QA checks only** — what a human should click through in the running app/system to confirm the change behaves as intended. Do not write "all tests pass," "ran lint," "typecheck succeeds," or list routine automated commands; CI already reports those. Never list things not done or not run (skipped tests, unverified items, "not tested"); absence is implied.

**Describe the net diff vs the base branch, not the journey.** The reviewer only sees the final state — the diff between the base branch and `HEAD`. Do not reference scaffolding, false starts, or approaches that were tried and removed mid-branch; if it isn't on the base branch and isn't in `HEAD`, mentioning it just confuses the reviewer. When generating or refreshing a PR description, base it on `git diff <base>...HEAD` and the file-level changes that survive into `HEAD`, not on the per-commit log.

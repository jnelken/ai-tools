---
name: datadog-error-sweep
description: Sweep Datadog Error Tracking, Logs, and RUM for the folio-api/folio-workers services to surface errors that are either recently spiking or straightforward to fix, cross-referenced against the actual repo source before being reported. Reports to the session only — never posts, files tickets, or opens PRs on its own. Trigger phrases include "sweep datadog for bugs", "check datadog for errors", "datadog error sweep", "find easily fixable datadog errors", "weekly error check".
---

# Datadog Error Sweep

## Overview

A broader, on-demand version of a one-off Error Tracking triage: instead of checking a single
Datadog product, it fans out across **Error Tracking, Logs, and RUM** for the `folio-api` /
`folio-workers` services, merges what comes back, and verifies the most promising candidates
against the current repo source before presenting them — Datadog's recorded stack trace can be
stale after a refactor (e.g. it once pointed at inline route code that had since moved into a
service file), so a claim isn't "verified" until the file:line has actually been read.

This skill only **reports** — same posture as `pr-review-gaps`. It never posts to Slack, files
a Linear ticket, or spins up a fix workspace on its own. If the user wants any finding acted on,
that's a separate ask, handled the normal way (each fix gets its own sswt per "When to Create One" in
`~/.claude/instructions/superset-workspaces.md`).

Run this from within the `api` repo (or an sswt checkout of it) — the verification step needs
`Read`/`Grep` access to the actual source.

## Steps

1. **Pick the lookback window.** Default to 7 days unless the user specifies otherwise. This
   mirrors the original single-source prompt's "recently spiking... in roughly the last 3-7
   days" framing.

2. **Fan out in parallel**, one `Agent` call per source with `subagent_type: "ops-investigator"`,
   all in a single message so they run concurrently. That agent is read-only and reaches Datadog
   through the `pup` CLI. Do not use the `datadog-api-claude-plugin:*` subagents: the
   ops-investigator definition forbids them and they are not installed.
   - Error Tracking issues
   - Logs — log-level errors/warnings that never got promoted to a tracked Error Tracking issue
     (ad hoc `log.error` calls, unstructured failures)
   - RUM — frontend-visible JS errors and failed RUM actions

   Give each agent the same core brief, adapted to its source: service tags `service:folio-api`
   and `app:folio-workers`; goal is issues that are either (a) recently spiking — high recent
   event growth, first-seen recently, or accelerating rate within the lookback window — or (b)
   look like straightforward, easily-fixable bugs (null/undefined access, bad type coercion, an
   unhandled edge case in a small function, a validation gap) rather than deep systemic/infra
   issues. Ask each for: title/fingerprint, error type, the stack trace's top **application**
   frame (file path + line + function, not library frames), event count/first-seen/last-seen and
   trend, status/assignee, and a short root-cause guess. Up to 8 candidates each, ranked by
   (severity/frequency) × (ease of fix), duplicates within that source collapsed with a count.
   If a source has zero results or can't authenticate, that agent should say so plainly rather
   than guess.

   **Fallback:** if the combined candidate count after step 2 is thin (fewer than ~5), extend
   with one more `ops-investigator` call for APM traces and/or security signals before giving up —
   don't silently stop at three sources if they came back empty.

3. **Merge and dedupe.** Combine all returned candidates. Collapse ones that are really the same
   underlying bug surfaced by more than one source (e.g. an Error Tracking issue and a matching
   log line) — match on the **application file:line / fingerprint**, not on title or which
   Datadog product found it, since the same bug's message text can differ across products.

4. **Verify before presenting.** For each candidate in the merged top 8 whose "easily fixable"
   label rests on a specific file:line claim, actually open that file (`Read`/`Grep`) and confirm
   the function still exists there and the root-cause guess is plausible given the real code —
   don't relay a stack trace's claim as fact unchecked. If the trace looks stale (file moved,
   line numbers don't match, code already refactored), say so explicitly rather than presenting
   a guess as confirmed root cause — note it as "likely already fixed" or "trace looks stale,
   couldn't confirm" instead.

5. **Report to the user in chat**, grouped the same way as the original one-off report:
   actionable/easy fixes first (verified against source), then "flagged but not a code fix"
   (deliberate guards, data/ops issues), then "looks already resolved, worth closing in Datadog."
   Rank by (severity/frequency) × (ease of fix). Do not post, file, or open anything — stop here
   unless the user asks for follow-up action on a specific finding.

## Common mistakes

- Relying on Error Tracking alone — RUM surfaces frontend-only JS errors that never reach the
  backend's Error Tracking pipeline, and Logs catch ad hoc `log.error`/`log.warn` calls that
  were never promoted into a tracked issue. All three catch different failure classes.
- Presenting a stack trace's file:line as confirmed root cause without reading the actual file —
  Datadog's recorded trace can be stale after a refactor moved the code elsewhere.
- Double-counting one bug as multiple findings because it showed up in more than one source —
  dedupe by the application file:line/fingerprint, not by title or source product.
- Acting on a finding (posting, filing a ticket, opening a PR, spinning up an sswt) without the
  user asking for it first — this skill's scope ends at the report, same as `pr-review-gaps`.

## Why this exists

A single-source Error Tracking check misses failure modes that never get auto-grouped into a
tracked issue there — a RUM-only frontend crash, or a log line that never crossed Error
Tracking's promotion threshold. This broadens the same "what's spiking or trivially fixable"
sweep across the sources that actually carry those signals, while keeping the source-verification
discipline that caught a stale stack trace during the sweep this skill was built from.

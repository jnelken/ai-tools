---
name: ux-review
description: Plan, review or audit Woodrow user tasks against UX.md. Use before interaction design and before declaring changed workflows ready.
---

Read the target UX.md. Take the worktree, requirements, mode, diff base or
audit surface, entry URLs and disposable data instructions. Never assume a
fixture proves integration. Never delegate recursively.

**Plan** — For each affected job record actor, goal, frequency, plausible upper
volume, consequence of error, expected steps and observable success. Search
components, colocated stories and consuming routes. Compare the complete task
with the closest equivalent screen at the same viewport. Identify which action
users should find first, what state they need to recognize before acting, and
whether existing labels, icons or controls carry a meaning to preserve. Cite
the closest example and relevant UX IDs. When none fits, derive the simplest
path from the principles and specify a counterexample to test. Name a populated
story and observable success criterion when the task can be reproduced there.
Resolve clear choices directly. Ask only about material tradeoffs, with a
recommendation. Include the result in the existing plan.
For each job choose realistic stress cases across data volume, available space,
timing and input method. Predict the visible failure and how to disprove it.
For open briefs use the planning examples to identify a precedent and state
which decision it changes.

**Review** — Caller dispatches ux-reviewer with requirements and reachability,
withholding implementation rationale until independent findings. Compare base
to the working tree including new files. Identify tasks from consumers as well
as changed controls. **Audit** uses the requested screen and its entry and exit
paths instead of a diff. For both modes:

1. Record revision and dirty scope. Derive tasks independently. Walk each
   realistic happy path and highest-risk failure or recovery. Check applicable
   UX rows including keyboard access. Use populated Storybook for isolated
   controls and the running app for navigation, persistence and composed tasks.
2. Follow instructions/reference/playwright-slot.md. Serialize with UI hygiene.
   For Woodrow scripts see scripts/ux/README.md in the target. Compare effort
   with an equivalent path. Inspect screenshots and accessible names. Record
   observed actions, backtracks and outcomes even when recording manually.
   Never treat click count alone or unfamiliar styling as a defect.
3. Return one row per task with state, UX ID, expected vs observed, reproduction,
   evidence location, precedent or lack thereof, impact, remedy and verdict.
   Include regression coverage for findings that warrant it. Name the closest
   colocated story to extend or add, including stories in feature folders,
   the fixture state or interaction, the observable assertion that catches
   the failure, and how it runs. When the finding depends on integration, name the app check
   and the outcome it needs to prove.
   Pass requires observed success. Fix means reproducible friction with a clear
   remedy. Decision means competing product outcomes. Unverified names missing
   evidence. Advisory covers preferences. Only Pass and Advisory permit readiness.

Caller fixes clear defects, runs the applicable regression checks and reruns
affected tasks including shared consumers on the final revision. Reuse evidence
only for unchanged paths and data.
Report coverage with UI hygiene before queueing. If blocked, report the exact
gap or product decision. The reviewer never modifies the implementation.

For changing states, inspect the resting, hovered, focused and touch views
where applicable. Predict targets before interacting, then verify what each does.
Check that reversing an action preserves focus and context. Compare ordinary
and changed rows together across groups. Verify the new control preserves
the position and readability of existing fields users scan across the list.
When controls replace metadata on hover or focus, check that the fields become
readable as soon as they return when the user moves away.

For saved items, use the [saved-items walkthroughs](references/saved-items.md)
during planning and review. Choose the cases relevant to the changed entry
points, metadata or visibility settings.

During review, replay the applicable stress cases. For a crowded page, compare
how many items a user can read or act on before scrolling. For a state change,
check the transition and rapid reversal with UI hygiene's frame evidence.
Report any loss of access, readability or context.

Coordinators use [blind calibration](references/calibration.md) when evaluating
reviewer changes or a missed case.

Use the [planning examples](references/planning-examples.md) to calibrate a
review when the brief leaves the interaction or page structure open.

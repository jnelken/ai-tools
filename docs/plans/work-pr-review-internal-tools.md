# Work PR review announcements

> **Suggested execution:** Sonnet with high reasoning — the Slack announcement and internal-tools merge queue must remain ordered and recoverable. Step up to Opus for unresolved concurrency or delivery semantics; step down to Haiku for mechanical documentation.

## Status

The work profile already authorized #pr-review announcements, but the former post-pr skill and batch flusher excluded Concentro-Inc/internal-tools. PR #189 is already merged and Slack search found no announcement; the review flusher accepts only open PRs.

## Decisions

Keep the existing internal-tools merge queue and the default-branch, review, CI, draft, and duplicate-post protections. Scope this correction to work PRs; preserve the explicit separate treatment of unattended Claudio drafts and stacked PRs.

## Findings

- The skill now queues reviewed main-targeted internal-tools PRs for #pr-review before the existing rollup.
- The flusher persists a reviewed-head handoff after the post, retries incomplete handoffs, and refuses a changed head.
- The board, review-gap audit, release skill and work-profile text reflect the same workflow. Unrequested Claudio drafts remain held.
- Local verification: 102 flusher tests, 10 focused internal-tools tests, 85 merge-batch tests, 78 workspace-board tests and 29 profile tests passed. The installer dry run and work/personal profile composition checks passed.

## Open threads

No implementation questions remain. Push and install the completed change on available machines, then verify each deployed revision.

## Approach

Keep one announcement owner, extend the batch flusher with explicit internal-tools handling and recovery, update the work-profile and skill text, run focused tests, and deploy the maintained ai-tools checkout.

# No-item reporting

> **Status:** Implemented before 2026-12-25; archived by advance-roadmap. Evidence: `automations/advance-roadmap/lib/runrecord.py` writes the scoped backlog assessment; `run.sh` posts summaries through Slackagent (`post-roadmap-summary.mjs`); `tests/test-run-record.sh` fails if a webhook fallback is attempted; every open thread is checked.

> **Machines:** personal — advance-roadmap and Slackagent run only on personal machines

## Status
No-item reporting uses the personal Slackagent in Forest Fam. The webhook fallback was retired after it delivered a test notice to Concentro on 2026-12-17.

## Decisions
- Preserve the existing outcome token for consumers; add a scoped backlog assessment to the run record.

## Findings
- The planner returns a no-work action and reasons; the bookkeeping worker's summary can override those reasons in the recorded Slack summary.
- The Nov 18 investigation found excluded DEV-276 and DEV-227's unshipped DEV-223 prerequisite despite unfinished tickets remaining.

## Open threads
- [x] Preserve the snapshot-based assessment and planner reasons in the run record for Slackagent.
- [x] Verify complete, incomplete, empty, and unavailable snapshots and the second-thread path with focused tests. The existing batch suite requires Unix `fcntl` and cannot run on Windows.

## Approach
Use the run's Linear snapshot only for scoped, explicitly qualified counts. Never infer an empty backlog from missing or truncated data.

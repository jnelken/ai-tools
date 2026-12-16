# Weekly agent effectiveness

The jake1 LaunchAgent runs daily at 09:15 local time. The named launcher in dotfiles supplies the jake2 host and persistent ai-tools workspace. Run `~/.local/libexec/jake-agents/session-scorecard` for the last complete Monday-to-Monday period. Read `~/.claude/automations/session-scorecard/latest.md`. Backfill with `~/.ai-tools/bin/script-automation session-scorecard scorecard.py --until YYYY-MM-DD --peer HOST WORKSPACE`. The end date is exclusive in New York. Stop with `launchctl bootout gui/$(id -u)/com.jake.session-scorecard`.

Each host reads its own local session-audit sources. Superset starts a temporary terminal on jake2 and reads a versioned aggregate. The report keeps the hosts separate because delegation can look human. Standalone checks match the entire message. Decision delays measure time from the last assistant message in a Decisions exchange to the next candidate turn, including overnight delays. Counts are unweighted. A missing host, parse error or unavailable recent delivery input returns a nonzero exit alongside a partial report. Reruns reuse the dated snapshot and retry a missing peer. Pass --refresh to rescan both weeks.

GitHub search counts PRs by the authenticated author across visible repositories. ActivityWatch supplies only AFK intervals. Merges per recorded active hour describe throughput across the same dates. Direct pushes, task size, unattended merges, time away from this Mac and unrelated work limit this proxy. Never rank agents with it.

The session audit maintains an optional local review ledger per Monday end date, e.g. `reviews/2026-12-14.json`. Illustrative data only:

```json
{
  "task-01": {"verified": true, "corrected": false, "nudged": false, "unassisted": true, "minutes": 6},
  "task-02": {"verified": false, "corrected": true, "nudged": true, "unassisted": false, "minutes": 4},
  "rule-01": {"recurrence": false},
  "defect-01": {"jake_first": true, "verified_fix": true}
}
```

A field's denominator includes exactly the reviewed records with that field. The per-minute rate requires timing for every task with a verification verdict, including failures. Missing observations stay blank. Preserve anonymous keys on reruns. Never put transcript content, links or session IDs into the ledger.

## Productivity tab

Open [Productivity](http://127.0.0.1:8425/productivity) on jake1. Daily refresh keeps the Markdown report on Monday boundaries and computes 12 complete weeks plus elapsed days this week, through yesterday in New York. The local-only board endpoint reads `history.json`. GitHub dates and durations are cached per interval in `merge-times.json`. Remove that local cache to force a full GitHub backfill. The extra 28 days support rolling comparisons. The UI lists workflow changes by commit date in `static/productivity.js`. Add a dated marker when changing a model default or a major workflow. The session audit supplies reviewed samples and historical issue counts. Neither the review ledger nor raw transcript or window data is served.

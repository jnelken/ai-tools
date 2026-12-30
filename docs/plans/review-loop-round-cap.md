# Cap the roadmap review loop and fix its reviewer-switch log

> **Suggested execution:** Sonnet with high reasoning — a bounded change to `review.sh`, `WORKER.md` and their tests, but it touches the gate that decides what merges. Step up to Opus if the cap needs a new result state across the launcher and dashboard; step down to Haiku for the log-reason fix alone.

> **Machines:** work — Jake, 2026-12-30: complete this at work, not on a personal machine. No automation or agent on a personal machine should implement it.

## Status

Not started. Planned 2026-12-30. No Linear ticket, on Jake's instruction.

## Decisions (Jake)

- After 5 review rounds, ship and file the leftovers as follow-ups without asking.

## Findings

All from the DEV-377 run of 2026-12-29 (stamp `20261229-185358`, dotfiles PR #17). Its scratch files are on the personal Mac and may be gone, so the facts are copied here.

- The review loop ran 22 rounds. Codex raised findings in rounds 1–21, all of which were fixed. Codex then hit its usage gate and Claude returned clean on round 22 (head `700d290`), its first round.
- Nothing flagged that the loop was not converging. `reviews.jsonl` rows carry a verdict but no finding count, severity, or new-versus-repeat status.
- `fallback_reason` read `Cursor is disabled for roadmap reviews` on every row, including round 22 where the real cause was `gated: ["codex"]`. `automations/advance-roadmap/review.sh` sets that static string when it rewrites `cursor-then-codex` to `cross-provider`, and it is never replaced by the actual skip reason.
- The conductor skill says "up to 3 rounds". `skills/advance-roadmap/WORKER.md` Step 5b refers to "the round limits". The run exceeded both, so check what (if anything) enforces them.

## Open threads

- [ ] Find every place a review round limit is stated or enforced, and give the 5-round cap one mechanical owner (`review.sh` is the likely one). The other places point to it.
- [ ] At the cap, the run ships and records the unresolved findings as follow-ups. Define what "ship" means when the last round has a correctness or data-loss finding, and ask Jake if that is unclear.
- [ ] Record finding count, severity and new-versus-repeat on each `reviews.jsonl` row.
- [ ] Make `fallback_reason` name the providers actually skipped in that round, and why.
- [ ] Mark in the worker result when a clean verdict is a replacement reviewer's first round.
- [ ] Add tests for the cap and the fallback reason.

## Approach

Read `review.sh`, WORKER.md Step 5b and the existing review tests first. Treat the cap as an invariant: every path that starts another round must go through the one owner.

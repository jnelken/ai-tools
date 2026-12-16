# Blind reviewer calibration

Use after changing a reviewer or learning about a missed defect. The coordinator
runs `node scripts/calibrate.mjs list` from this skill directory. Pick the
affected cases and a control. Resolve each revision in a full Woodrow checkout.
Provide a fresh reviewer the output of `node scripts/calibrate.mjs brief <case>`,
the matching isolated checkout or rendered surface, and disposable fixture
instructions. Strip PR discussion, commit messages and suggested fixes. Use the
reviewer's normal guidance. Treat familiar examples as regression replays.
Reserve a new, analogous surface for testing transfer.

Capture the first response before running `node scripts/calibrate.mjs rubric <case>`.
Score each expected behavior independently as found with evidence, missed, or
unverified. Record spurious findings separately, including those on the control.
Count found / (found + missed) and report unverified count alongside it. A
source-only hypothesis about rendered geometry or timing remains unverified.
Record model, revision, fixture, viewport and evidence so reruns are comparable.
Replay misses after updating the smallest applicable rule, tool or story.

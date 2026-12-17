# Working space and transitions

Use the normal locked style-census command. For a page with tabs, choose the
active panel or page as `--scope`, the actual work area below its toolbars as
`--content` and individual records as `--rows`. Both selectors are relative
to their parent. Example for a table:

```
--viewport 1016x505 --scope main --content '[role=tabpanel]:not([hidden]) tbody' --rows tr
```

Compare populated peers or base and proposed versions using identical data,
scroll position and viewport. In Woodrow use the declared evidence viewport
of 1270×630 at scale 1.5 and repeat at the required 1016×505 size.
Apply the existing 65% page-height floor to the active panel or main region
covered by Woodrow's ThinkPad smoke spec. Then report where work starts, how
many complete rows remain, and which header, banner or footer consumed space.
A panel may pass while stacked controls inside it leave no records visible.
For a narrow column, use its outer box as the scope and the inner text container
as content. Compare the two widths to expose nested padding.
Inspect sticky overlays and pinned grid columns in the screenshot separately.
Choose one grid body to avoid counting mirrored rows.

Coverage estimates the union of text boxes, controls and media on a 4 CSS px
grid within the clipped work area. The remainder approximates whitespace.
Compare the same kind of surface. Look for crowded actions, lost grouping,
truncation, extra scrolling or excessive gaps. Use those consequences to
judge severity. A percentage alone has no universal pass threshold. The
estimate excludes backgrounds and pseudo-elements and cannot see inside canvas.

## Observe a change

Choose the interacting peers independently from the rendered state and markup.
Use a stable scope around the changing region. Add an observe step to the
normal steps JSON. Each CSS target must identify one element within the scope.
Actions use the normal page selectors.

```json
[
  {"hover":"li:first-child"},
  {"observe":{"name":"Leave row","targets":["li:first-child time","li:first-child button"],"actions":[{"hover":"header"}],"settleMs":400}}
]
```

Repeat with focus entry and exit, rapid reversal and delayed results when
applicable. Include the trigger and replacement when watching movement.
Choose a settle window covering the longest expected transition (0–5000 ms
after actions, 400 ms default). The observer starts before actions and samples
animation frames until that window ends. Inspect JSON frames for first and
last contact, actual rectangles, visibility, focus and center hit tests.
Signals are questions. Verify intentional overlays, expected focus changes,
clipping and the final outcome. A bounding box intersection alone cannot prove
that text is obscured. Sampling may miss very short effects. Report incomplete
or ambiguous samples as unverified. Protect confirmed failures with a focused
story assertion at the offending moment, before waiting for the final state.

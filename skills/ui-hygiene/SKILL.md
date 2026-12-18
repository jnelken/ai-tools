---
name: ui-hygiene
description: >-
  Check changed UI for rendered inconsistencies before calling it ready: sibling rows, chips or
  buttons with different fonts, spacing or markup, and one-off style values on a surface. Runs a
  measuring script (style-census) on Storybook or a preview and the `ui-hygiene` agent, which returns
  each inconsistency as a "purposeful or oversight?" question. Use for "ui hygiene", "check this UI
  for inconsistencies", "why didn't we catch that font", after a diff touches .tsx, and before telling
  the user a preview is ready to QA. Also runs as a standalone audit of a whole screen or flow with no
  diff ("audit this screen", "UI review of the picker", "what's wrong with this page's UI"): it measures
  text contrast, hover-only information and layout shift on data load as well as sibling consistency.
---

# UI hygiene

## Required evidence before UI sign-off

Applies to your own work and to work a dispatched agent hands back. Verify the rendered state for each requested change.

1. List every visible change that was asked for, one row each, from the request, the brief and the PR description: not from the screenshots.
2. Beside each, name the one screenshot, story or measured surface that shows it, and open that file. A name such as `filter-dropdown.png` proves nothing until you have looked at it.
3. A row counts as shown only if the changed element is visible beside its siblings with populated data. Use the running app when a story cannot reproduce the state. Mark any remaining row `not checked`.
4. Put the table in the report:

```
| change asked for | shown by | result |
|---|---|---|
| Owner as an Add filter row | story: addfiltermenu--open-with-every-dimension (census) | uniform, 5 rows |
| Shared with me removed from the menu | shared-within-owner.png | shown |
| Relation filter back | none | not checked |
```

Say "ready" only when no row is `not checked`, or name those rows in the same sentence.

Code review reads diffs and tests assert behaviour, so neither notices that one row in a menu renders in a different font. This skill adds a pass that measures what actually renders and makes the author account for every difference.

Origin: woodrow #2067 (2026-12-02) added an "Owner" row to the chat filter menu as bare text beside rows wrapped in the `Text` component. Three review rounds and 66 browser checks passed; the evidence screenshot showed the Owner row alone, so there was nothing to compare it with. Jake caught it in QA.

## When it runs

- **In `/peer-review`** (and so in `/post-pr`): once per PR, when the diff touches `.tsx`, `.css` or `*.stories.*` (peer-review step 2.6).
- **Before saying "ready to QA".** When a conductor session merges UI sub-PRs into a trunk and the trunk preview rebuilds, run it on the changed surfaces of the preview before reporting to the user.
- **By hand:** `/ui-hygiene [worktree] [url]`.
- **Audit, no diff:** `/ui-hygiene audit <url | story-id | route> [steps]` for a whole screen or flow (see [Audit mode](#audit-mode)). Use it when asked for a UI review of something that did not just change, or to look for what a diff-scoped pass cannot reach.

Skip it for a diff with no visual change (types, hooks, tests only).

## Steps

### 1. Find where each changed surface renders with every sibling present

In order of preference:

1. **A Storybook story** of the composed state (menu open, all rows; every kind of chip). No login, no data dependency. Start Storybook from the worktree with `scripts/storybook-server.sh start --port <P>`, confirm the ids with `storybook-server.sh stories --port <P> <id>...`, and use the story's iframe URL: `http://localhost:<P>/iframe.html?id=<story-id>&viewMode=story`. Stop it with `storybook-server.sh stop --port <P>` when done. The helper refuses a port where another worktree's Storybook answers (exit 3), names ids this Storybook lacks (exit 4), stops the whole process group, and stops the server by itself after `--max-life` seconds (default 2700). Do not start or stop Storybook with hand-written `nohup`, `lsof` or `kill` lines (see step 3). All UI gets a story, colocated beside the component wherever it lives (not only under `components/ui`), so a changed component with no such story is itself a finding: ask for the story. A measured story with every sibling present counts as shown; when the preview's test data is too thin to fill a control, add or extend the story. Do not propose seeding data, and do not report "preview not checked" as a gap for a surface a story already shows.
2. **The deploy preview**, logged in as the repo's test user, when the surface only exists composed in the app. Check the test account actually has data that fills the control. A menu showing one row is not a measurement.
3. **A local dev server** for a sub-PR into a trunk (no preview of its own).

### 2. Measure

Run from the repo (Playwright is resolved from the current directory), one browser run at a time:

```bash
~/.ai-tools/bin/playwright-lock run --label ui-hygiene -- \
  node ~/.claude/skills/ui-hygiene/scripts/style-census.mjs \
    --url "<url>" --steps steps.json --scope "<css of the control>" \
    --out "$OUT" --label add-filter-menu
```

- Pass `--viewport WxH` when the task specifies a CSS viewport. Run a second pass for each required secondary size. Without the flag, the census reads the target repo's `UI evidence viewport: 1270×630 at scale 1.5` declaration in the nearest `AGENTS.md` or `CLAUDE.md` up to the Git root. It follows symlinks and applies the declared device scale to the browser. Measurements stay in CSS pixels. The default is 1440×900 at scale 1. Include the viewport and source from the census report when sharing evidence. `scripts/ui-evidence-viewport.mjs [--repo <dir>]` prints the declaration as JSON.
- `--steps` is a JSON list of `goto`, `click`, `hover`, `fill`, `press`, `wait` (ms or selector) and `eval` that reaches the state. Write passwords as `"$ENV:AI_USER_PW"` and export the variable; never put a secret in the file.
- `--save-storage-state` after a login, `--storage-state` on later runs, so one login serves every surface.
- `--scope` limits the measurement to the control (for a Radix popover: `[data-radix-popper-content-wrapper]`).
- Output: `<label>.md` (also printed), `<label>.json`, `<label>.png`. Exit 2 means it could not measure; a failed step leaves `<label>-failed.png`.
- On a Storybook iframe the census waits for the story to render and exits 2 when Storybook shows its "No Preview" or error page (wrong id, story threw) or is still preparing after 60s. Storybook's hidden "No Preview" heading is in every `iframe.html`, so never read that text as a failure, or its absence as success. The whole run stops with exit 2 after `--max-seconds` (default 300).

Every run also measures four things beyond sibling consistency, each its own section of the report:

- **Timestamp alignment:** compares visible timestamps on the same row boundaries, including rows under different section headings. Scope to one list or table and include its ordinary, pinned, selected or otherwise exceptional rows. Inspect the resting view as well as hover and focus. For repeated fields other than timestamps, measure the intended left or right edge manually. Check the extra control and the existing fields it might displace.
- **Text below WCAG AA contrast** (4.5:1, or 3:1 for large text), measured against the colour actually behind the text. Disabled and `aria-hidden` text is skipped; text over an image or gradient is listed as not measured.
- **Information reachable only by mouse hover:** a `title` attribute on something a keyboard cannot focus.
- **Layout shift between snapshots:** put `{"snapshot": "before"}` before the data loads and `{"snapshot": "after"}` once it has (a `wait` step between them). The report gives the scope's height change and every row whose height changed by 2px or more.

The consistency report has two parts: **sibling groups with differences** (items in one container that share a role or tag, compared on typography, colour, box, height and text markup, with the majority value and each outlier) and **distinct values on this surface** (how many font sizes, weights, line heights and colours, and which are used once).

For Storybook stories there is a wrapper that starts Storybook on a private port if needed, measures each story and stops it again:

```bash
~/.claude/skills/ui-hygiene/scripts/census-stories.sh --out "$OUT" \
  'plugins-aiquerycard-addfiltermenu--open-with-every-dimension=[data-radix-popper-content-wrapper]' \
  plugins-aiquerycard-threadfilterbar--every-kind-of-chip
```

Each argument is a story id, optionally `=<scope css>` (default `#storybook-root`). `--viewport WxH` passes a size through. On a remote host with no browser window (jake2) this is the way to measure: it is headless. For custom steps or `&globals=` URLs, start Storybook with `storybook-server.sh` and run `style-census.mjs` directly.

`scripts/check-viewport.sh` needs only node and git and proves the declaration and fallbacks resolve (symlinked `CLAUDE.md`, nested files, undeclared repos). Check the script still catches the known cases (the "Owner" row outlier, low contrast, hover-only text, layout shift): run `scripts/check-fixtures.sh` from a repo with Playwright installed; every line must print `ok`. `scripts/check-storybook-server.sh` needs no browser and proves the Storybook helper's ownership, story-id, timeout and stop behaviour.

For layout and interaction changes, follow [working space and transitions](review-measurements.md).
Measure usable content and compare occupied space with a populated peer.
For changing controls, include an observe step covering the interaction and
its reversal. Report the measured consequence and any missing evidence.

### 3. Run the agent

Dispatch one Agent call with `subagent_type: "ui-hygiene"`: worktree path, scope, the URLs and steps from step 1, the storage-state path, and any "already answered" lines. It reads sibling markup in the code, runs the census, reads the screenshots, applies `/impeccable`'s audit lens (findings only) and returns one block: surfaces measured, surfaces not measured, findings as questions, and a style count.

Give it a deadline in the brief (default 30 minutes) and the Storybook port to use. If it has not returned by the deadline, look at the end of its transcript (`~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl`). A last `tool_use` with no result for several minutes means a hung command or a permission prompt no one can answer, and SendMessage will not reach it: messages are delivered at its next tool round. Stop it with TaskStop, run `storybook-server.sh stop --port <P>` from the worktree, and use the census files it already wrote as partial results, listing the rest as not measured.

If the agent type is unknown in this session (agent files load at session start), read `~/.claude/agents/ui-hygiene.md` and run its procedure yourself, returning the same block.

### 4. Answer every question

For each finding the caller answers **purposeful** or **oversight**:

- **Purposeful needs a source:** a board or line of the spec, a named design-system variant, or the user's own words. Record it as an "already answered" line so later rounds skip it.
- **No source means oversight.** Fix it. Prefer the fix that removes the second way of building the item (one row component) over patching a class onto the outlier.
- A question only the user can answer goes to the user, not into a guess.

For a fix worth protecting, extend the closest colocated Storybook story, including
stories in feature folders. Exercise the affected state beside populated peers.
Prefer a stable assertion on the visible behavior, such as matching date edges,
or a focused visual comparison for appearance. Run the story check in a browser
and record the result. Use an app check when the bug depends on integration.

When a row swaps metadata for actions, inspect the moment hover or focus leaves
the row as well as the settled state. Check whether an outgoing control still
obscures text as that text reappears. Capture the transition or measure both
elements immediately after the interaction.

For the style count, fold a value used once into its neighbour unless a source says it is deliberate.

### 5. Report honestly

- "Not measured" surfaces are listed as not checked. They are never summarised as fine.
- Never write "screenshots confirm" for something the screenshot cannot show. A screenshot is evidence only when the changed element appears beside its siblings with populated data.
- State the counts: surfaces measured, findings fixed, findings answered as purposeful (with the source), surfaces not measured.

## Audit mode

`/ui-hygiene audit <surface>` reviews a screen or flow as it renders today, with no diff to scope it. It is for the question "what is wrong with this UI?", where the diff-scoped pass asks "what did this change break?".

1. **Inventory the surface.** Name each region and state a user meets on it: the screen at rest, with data loaded, empty, restricted or denied, error, and each open menu or popover. The route's components (read the code) and the live page both feed the list. Anything that appears after a load or an interaction is its own state.
2. **Reach every state** with a story or `--steps` (see step 1 above) and measure each. For any state that appears after a load, take `before` and `after` snapshots so a shift is measured rather than guessed.
3. **Run the agent** with scope `audit:<surface>` (step 3). It reads the code for how siblings are built, measures every state, looks at every screenshot, and applies `/impeccable`'s audit lens (findings only).
4. **Rank by user impact, not by size of difference.** P1: a state a user cannot read or use (unreadable text, information nobody can reach by keyboard). P2: a defect a user notices at a glance (shift under the cursor, mismatched siblings, a restricted state that looks like a missing one). P3: polish. Within a tier, more visible and more frequent surfaces rank first.
5. **Answer each finding** as in step 4, but a purposeful answer still needs a source. Findings that predate the change being reviewed are reported separately and go into one ticket, not into the current PR. Give every ui-hygiene follow-up ticket the standalone Linear label `ui-hygiene` (workspace-level, combines with a Product Area label such as the surface's own area) so Jake can batch them across areas; do not use `Design System` for this, since Product Area labels are mutually exclusive.

Audit mode never edits. It returns the findings block; the caller decides what to fix and what to ticket.

## Briefing an implementing agent

When handing UI work to another agent, include these lines in the brief:

- "A new item in an existing menu, list, chip row or toolbar must go through the same row component as its siblings. Add or update a story showing the control with every sibling present."
- "Evidence screenshots must show the changed element beside its siblings with populated data."
- "End your report with a table: each change asked for, beside the screenshot or story that shows it. A change with none is listed as not shown."

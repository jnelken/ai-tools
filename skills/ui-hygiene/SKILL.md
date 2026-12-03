---
name: ui-hygiene
description: >-
  Check changed UI for rendered inconsistencies before calling it ready: sibling rows, chips or
  buttons with different fonts, spacing or markup, and one-off style values on a surface. Runs a
  measuring script (style-census) on Storybook or a preview and the `ui-hygiene` agent, which returns
  each inconsistency as a "purposeful or oversight?" question. Use for "ui hygiene", "check this UI
  for inconsistencies", "why didn't we catch that font", after a diff touches .tsx, and before telling
  the user a preview is ready to QA.
---

# UI hygiene

Code review reads diffs and tests assert behaviour, so neither notices that one row in a menu renders in a different font. This skill adds a pass that measures what actually renders and makes the author account for every difference.

Origin: woodrow #2067 (2026-12-02) added an "Owner" row to the chat filter menu as bare text beside rows wrapped in the `Text` component. Three review rounds and 66 browser checks passed; the evidence screenshot showed the Owner row alone, so there was nothing to compare it with. Jake caught it in QA.

## When it runs

- **In `/peer-review`** (and so in `/post-pr`): once per PR, when the diff touches `.tsx`, `.css` or `*.stories.*` (peer-review step 2.6).
- **Before saying "ready to QA".** When a conductor session merges UI sub-PRs into a trunk and the trunk preview rebuilds, run it on the changed surfaces of the preview before reporting to the user.
- **By hand:** `/ui-hygiene [worktree] [url]`.

Skip it for a diff with no visual change (types, hooks, tests only).

## Steps

### 1. Find where each changed surface renders with every sibling present

In order of preference:

1. **A Storybook story** of the composed state (menu open, all rows; every kind of chip). No login, no data dependency. Start Storybook in the worktree if it is not running, and use the story's iframe URL: `http://localhost:6006/iframe.html?id=<story-id>&viewMode=story`. All UI gets a story, colocated beside the component wherever it lives (not only under `components/ui`), so a changed component with no such story is itself a finding: ask for the story. A measured story with every sibling present counts as shown; when the preview's test data is too thin to fill a control, add or extend the story. Do not propose seeding data, and do not report "preview not checked" as a gap for a surface a story already shows.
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

- `--steps` is a JSON list of `goto`, `click`, `hover`, `fill`, `press`, `wait` (ms or selector) and `eval` that reaches the state. Write passwords as `"$ENV:AI_USER_PW"` and export the variable; never put a secret in the file.
- `--save-storage-state` after a login, `--storage-state` on later runs, so one login serves every surface.
- `--scope` limits the measurement to the control (for a Radix popover: `[data-radix-popper-content-wrapper]`).
- Output: `<label>.md` (also printed), `<label>.json`, `<label>.png`. Exit 2 means it could not measure; a failed step leaves `<label>-failed.png`.

The report has two parts: **sibling groups with differences** (items in one container that share a role or tag, compared on typography, colour, box, height and text markup, with the majority value and each outlier) and **distinct values on this surface** (how many font sizes, weights, line heights and colours, and which are used once).

For Storybook stories there is a wrapper that starts Storybook on a private port if needed, measures each story and stops it again:

```bash
~/.claude/skills/ui-hygiene/scripts/census-stories.sh --out "$OUT" \
  'plugins-aiquerycard-addfiltermenu--open-with-every-dimension=[data-radix-popper-content-wrapper]' \
  plugins-aiquerycard-threadfilterbar--every-kind-of-chip
```

Each argument is a story id, optionally `=<scope css>` (default `#storybook-root`). On a remote host with no browser window (jake2) this is the way to measure: it is headless.

Check the script still catches the original case: `--url file://…/scripts/fixtures/menu-outlier.html --scope "#menu"` must list "Owner" as a typography and markup outlier.

### 3. Run the agent

Dispatch one Agent call with `subagent_type: "ui-hygiene"`: worktree path, scope, the URLs and steps from step 1, the storage-state path, and any "already answered" lines. It reads sibling markup in the code, runs the census, reads the screenshots, applies `/impeccable`'s audit lens (findings only) and returns one block: surfaces measured, surfaces not measured, findings as questions, and a style count.

If the agent type is unknown in this session (agent files load at session start), read `~/.claude/agents/ui-hygiene.md` and run its procedure yourself, returning the same block.

### 4. Answer every question

For each finding the caller answers **purposeful** or **oversight**:

- **Purposeful needs a source:** a board or line of the spec, a named design-system variant, or the user's own words. Record it as an "already answered" line so later rounds skip it.
- **No source means oversight.** Fix it. Prefer the fix that removes the second way of building the item (one row component) over patching a class onto the outlier.
- A question only the user can answer goes to the user, not into a guess.

For the style count, fold a value used once into its neighbour unless a source says it is deliberate.

### 5. Report honestly

- "Not measured" surfaces are listed as not checked. They are never summarised as fine.
- Never write "screenshots confirm" for something the screenshot cannot show. A screenshot is evidence only when the changed element appears beside its siblings with populated data.
- State the counts: surfaces measured, findings fixed, findings answered as purposeful (with the source), surfaces not measured.

## Evidence checklist (before any "ready" or "done" report on UI work)

Applies to your own work and to work a dispatched agent hands back. A pile of screenshots is not coverage: woodrow #2067 came back with 14, and none showed the menu it had changed.

1. List every visible change that was asked for, one row each, from the request, the brief and the PR description: not from the screenshots.
2. Beside each, name the one screenshot, story or measured surface that shows it, and open that file. A name such as `filter-dropdown.png` proves nothing until you have looked at it.
3. A row counts as shown only if the changed element is visible beside its siblings with populated data. Otherwise mark it `not checked`, then check it (preview, story, census) or report it as not checked.
4. Put the table in the report:

```
| change asked for | shown by | result |
|---|---|---|
| Owner as an Add filter row | story: addfiltermenu--open-with-every-dimension (census) | uniform, 5 rows |
| Shared with me removed from the menu | shared-within-owner.png | shown |
| Relation filter back | none | not checked |
```

Say "ready" only when no row is `not checked`, or name those rows in the same sentence.

## Briefing an implementing agent

When handing UI work to another agent, include these lines in the brief:

- "A new item in an existing menu, list, chip row or toolbar must go through the same row component as its siblings. Add or update a story showing the control with every sibling present."
- "Evidence screenshots must show the changed element beside its siblings with populated data."
- "End your report with a table: each change asked for, beside the screenshot or story that shows it. A change with none is listed as not shown."

Loaded on demand from `instructions/development/shared.md` — read when starting a planning or investigation session, writing a plan file, or leaving harness plan mode.

## Plan Files

### Running planning docs

- **Where it lives depends on the repo.** In Concentro repos (woodrow, api, folio-platform, internal-tools) the running doc is scratch: write it to `.in-progress/plans/<slug>.md` in the repo's root checkout, never `docs/plans/`. Those repos track `docs/plans/`, so an agent-written file there shows up as untracked in the root checkout and blocks `git pull` (Jake, 2026-12-16: "i shouldn't have to think about it"). Copy a plan into `docs/plans/` only when Jake asks for a team-visible copy. In ai-tools, dotfiles and other `jnelken` repos, plans stay committed under `docs/plans/`, because ADR 0005, advance-roadmap and `/pick-up` read them there.
- **Open it early.** After orientation, any planning or investigation session opens a running doc at the location above, or uses the harness plan file in plan mode, copied there on exit.
- **Use these sections:** Status, Decisions, Findings (with evidence), Open threads (checkbox list), Approach.
- **Keep it current:** update it after each finding or agent result.
- **In ai-tools and dotfiles only, scope it when only some machines can act on it.** These two repos are checked out on both work and personal machines, and there `/pick-up` hides plan threads this machine can't act on (ADR 0005). Don't tag plans in any other repo: they live on one kind of machine, and `/pick-up` ignores tags there. Two ways to scope:
  - **A whole plan:** put a line in its preamble, after the Suggested execution block and before the first `## `, for example `> **Machines:** personal — advance-roadmap runs only on personal machines`.
  - **One thread:** start it with a tag, which overrides the plan's line: `- [ ] [work] …`, `- [ ] [personal] …` or `- [ ] [on jake2] …`.
  - **Values:** `work` means a work Mac (`work-mac`). `personal` means any `personal-*` machine. Anything else is matched against the short hostname or the ADR 0002 machine id (e.g. `jake2`, `personal-wsl`). Separate several values with commas.
  - **Default:** leave a plan or thread untagged when it applies everywhere or you're unsure. A misspelled value hides it on every machine.
- **Close threads visibly:** answer and tick with an annotation, or move the thread to a ticket or `.in-progress/open.md` and note where. Never delete one silently.
- **Commit:** in personal repos, commit and push it under the existing commit rules.
- **`.in-progress/plans/` lives in the root checkout.** `.in-progress/` is gitignored and belongs to the repo's root checkout (the first entry of `git worktree list`), never a worktree: deleting a worktree deletes its untracked plans, and agents in other worktrees can't see them. From a worktree, write by absolute root path: `root=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)"); mkdir -p "$root/.in-progress/plans"`. No symlink is needed. In briefs, handoffs and tickets, reference these plans by their root-checkout path. `/pick-up` and `/close-out` sweep `.in-progress/plans/*.md` for unchecked threads like `docs/plans/*.md`.

### Suggested execution header

Every plan file you write (under `docs/plans/` or `.in-progress/plans/` in a project repo, or anywhere else when asked to create a plan) must begin with a **Suggested execution** block right after the title, recommending which Claude model and reasoning effort would best execute the plan, and why. Format:

```markdown
# Plan Title

> **Suggested execution:** <model> with <reasoning effort> reasoning — <one-sentence rationale>. Step up to Opus for <when>; step down to Haiku for <when>.
```

Pick a tier: Opus, Sonnet or Haiku. Name the tier, not a version: it means the latest model of that tier, so the header doesn't go stale when a new version ships. Reasoning effort: low / medium (auto) / high. Base the recommendation on the task's code volume, design/visual judgment needs, algorithmic complexity, and how ambiguous the plan itself is (a detailed plan lets a cheaper model execute fine; a vague brief needs a smarter model to fill gaps).

### Claude Code plan mode

Outside harness plan mode, write the running plan directly to its location above: `.in-progress/plans/<slug>.md` in a Concentro repo, `docs/plans/<slug>.md` in a personal repo (for team visibility and version control). During harness plan mode, the harness plan file **is** the running plan; do not also write a repo copy while plan mode is active. As the first action after exiting plan mode, copy that plan file to the same location in the target repo, then continue the work.

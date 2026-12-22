---
name: weekly-standup
description: Jake's weekly standup: a first-person look a week back and a week forward for Slack and the Monday all-hands, covering only his own work. It draws on his commits and PRs across woodrow, api, folio-platform and internal-tools, his own Slack messages, and his work-profile browser activity, so untracked work (consoles, vendor setup, investigations) shows up and every theme is weighted by time spent. Use for "standup", "weekly standup", "weekly update", "my week in review", "Monday all-hands update", "/weekly-standup [week-start]". For the team-wide monthly email use monthly-email-update; for the per-engineer Friday changelog use weekly-product-changelog-and-announcement. Default mode is `short`: two skimmable bullet lists (last week, this week), about 15 seconds spoken each, in chat only. `/weekly-standup full` writes the full Slack update below.
argument-hint: "[short|full] [week-start]"
allowed-tools: Bash(fp weekly:commits *), Bash(fp retro:commits *), Bash(gh pr list *), Bash(gh pr view *), Bash(linear issue query *), Bash(git -C *), Bash(date *), Bash(python3 -I ~/.claude/skills/weekly-standup/scripts/*), Bash(python3 -I /Users/jake/.claude/skills/weekly-standup/scripts/*), Bash(~/.ai-tools/bin/slack-post *), Bash(mkdir -p /Users/jake/code/folio-platform/docs/weekly-email-updates), Read, Write
---

# Weekly Standup

Jake's own weekly update, posted in Slack and read aloud by Jake at the Monday-morning
all-hands. It is the weekly sibling of `monthly-email-update` and keeps that skill's
writing rules, with three deliberate differences: it covers **only Jake's work**, it is
written in **first person**, and it weights each theme by **time Jake spent**, measured
from browser and Slack activity as well as git, because the biggest effort of a week often
leaves almost no trace in GitHub (a one-line key rename that took a day of vendor-console
work).

## Inputs

- **Week**: default is the previous full week, Monday 00:00 to Sunday 23:59
  America/New_York. Jake may pass an explicit week-start date. It must be a Monday; if it
  is not, say so and use the Monday of that week.
- Compute the real dates once (`MON`, `SUN`, e.g. `2026-11-30`, `2026-12-06`) and use them
  everywhere. Never template a date.
- **Optional sections only on request**: `MVPs` (never by default; it is a one-person
  update) and a `Claudio` paragraph (see below).

## Modes

Both modes always cover a week back and a week forward: last week from merged work and
activity, next week from open PRs, in-flight Linear issues and what Jake said he would do.

- **`short` (default)**: two bullet lists Jake can read aloud in about 15 seconds each, in
  chat only. Follow "Short mode" below, then stop. Sections 1-5 apply only to `full`,
  except that short mode reuses the git, PR and Slack collection from section 1.
- **`full`**: the Slack update in sections 1-5.

## Short mode

Same voice and read-aloud rules as section 3 (first person, plain English, no ticket IDs,
module paths or repo names, behavior not defects, no roadmap promises). It is a skim aid,
so it is cheap: no browser source, no time weighting, no `Numbers`, no file, no Slack post (the
scheduled run posts; see "Unattended contract").

**Window.** Short mode looks at the trailing 7 days ending now for "last week" (`--since`
the date 7 days ago, `--until` today) and the next 7 days for "this week", so a Monday and a
Wednesday run both read as a rolling week. An explicit week-start argument pins it to that
Monday-Sunday week instead.

**Collect** (use the section 1 commands, with these changes):
- *Last week*: git from `origin/main` (fetch, never fast-forward a checkout), merged PRs
  with `--json number,title,mergedAt,baseRefName,headRefName`, and Jake's Slack messages
  (`slack-activity.py`) for untracked work. Skip the browser script.
- **Trunk rule (the one that matters):** a merged PR whose `baseRefName` is not `main` is a
  sub-PR into a trunk. It is **not shipped**. Bucket it under its trunk's PR into `main`
  and call the work "started" or "built on a branch" until that PR merges. A merged-PR
  query returns trunk sub-PRs too, so `origin/main` commits and the trunk's own PR state
  are the check. This is the same rule the `standup` skill uses.
- *This week*: forward-looking, from the `standup` skill's steps 3 and 6 (do not invoke
  it: it writes a state file and covers more than this needs). Open PRs by `jnelken` in
  the four repos (`gh pr list --author jnelken --state open`), and Linear issues assigned
  to Jake that are In Progress or In Review (`linear issue query --team CON --assignee
  self --state started`, and again with `--team DEVX`; mind the `linear-cli` skill's empty-result trap). Add anything
  Jake said he would do in his Monday or Wednesday #engineering standup post. Do not use
  `paradev:standup`: it digests agent terminals, not Jake's plans.

- *Open sessions* (replaces the retired `session-report`): two commands, each run alone.
  `python3 -I ~/.claude/skills/weekly-standup/scripts/sessions.py --out
  ~/.claude/automations/weekly-standup/cwd/sessions.json` (allow up to 10 minutes; it
  re-indexes memex and snapshots every online Paradev host, about 75 s), then the same
  script with `--summary` and that file. It prints the open-session count, how many are
  working, how many are dormant (this machine's tabs a Paradev restart left detached; they
  resume when Jake opens their pane, so they still count as open), and each session waiting
  on Jake. Use the waiting titles as extra evidence for
  *This week*, and add one line below the lists. If the collector fails, skip the line and
  say so; it never blocks the standup.

**Write.** Pick the 2-3 themes with the most real effort per list, merge related work into
one bullet, and drop the rest. Each list is about 35-45 words total, which is 15 seconds
spoken. Count the words before sending.

```text
Last week
- <theme, one speakable sentence>
- <theme>
- <theme>

This week
- <focus item, framed as focus, never a promise>
- <focus item>

Open sessions: <N> open, <W> waiting on me (<2-3 titles, plain English>)
```

The open-sessions line sits outside the 15-second word budget.

State the weight honestly: "merged" or "behind a flag" for work not yet on for users,
"started" for trunk work, "landing" for this week's open PRs.

**Model.** Run short mode on Sonnet or above. Collection is mechanical, but the trunk rule,
attribution of Claude-written work to Jake and choosing what mattered are judgment calls
that a smaller model gets wrong; Haiku is not recommended.

## Unattended contract

`$ARGUMENTS` of `unattended` means the scheduled run (`automations/weekly-standup`, Mondays
6:54 AM and Wednesdays 1:54 PM ET (posts near 7:00 AM and 2:00 PM) through `bin/skill-automation weekly-standup --once-per
day`). Run short mode, then post it and print one result line. Never ask a question, and
never run `full` or write the folio-platform draft.

Headless runs use `dontAsk`, which denies any Bash command that is not one plain command
matching the `allowed-tools` list. **One command per Bash call: no pipes, loops, `&&`, `;`,
`cd`, redirects, `$(...)` or heredocs, and no `python3 -c`.** Filter with the tool's own flags
(`gh --jq`, `git log --pretty`, `-n`, `--since`). Run the four repos as separate calls with
`git -C /Users/jake/code/<repo>` and `gh ... --repo Concentro-Inc/<repo>`. Do not use the
`Write` tool: a headless run cannot write under `~/.claude`.

1. Compose the message in Slack mrkdwn (`*bold*`, `•` bullets, no `#` headers, no links
   needed): a bold first line `*Standup · <Mon D>*`, then `*Last week*` with its bullets,
   then `*This week*` with its bullets, then the open-sessions line. Write it with no apostrophes or contractions ("I am",
   "I will") so it can be single-quoted.
2. Post it with `~/.ai-tools/bin/slack-post --channel C0BAK0N631R --text '<message>'`.
   `C0BAK0N631R` is `#sandbox-jake`, Jake's private test channel; no Slack connector is loaded
   in a headless run. Retry the post once on failure.
3. Only when the output shows `"ok": true`, end with exactly
   `AUTOMATION_RESULT: ok weekly-standup posted to #sandbox-jake`. Otherwise print what
   failed and no result line, so the next trigger retries.

## 1. Collect (full mode)

Run these before writing anything. Keep raw output in the scratchpad, not in the draft.

**Git (fast-forward first).** `fp weekly:commits` reads each checkout's `HEAD`, not
`origin/main`, so a stale local `main` silently drops the week's work (Dec 2026: local
`main` was 426 commits behind). For each of woodrow, api, folio-platform and
internal-tools: `git -C <repo> fetch -q origin`, then, only if the checkout is on a clean
`main`, `git -C <repo> merge --ff-only origin/main`. Otherwise read `origin/main` directly
with `git -C <repo> log origin/main ...`.

```bash
fp weekly:commits --repo /Users/jake/code/woodrow --since "MON 00:00" --until "SUN 23:59" --list-authors
fp weekly:commits --repo /Users/jake/code/woodrow --since "MON 00:00" --until "SUN 23:59" \
  --authors "Jake Nelken,jnelken,Claude,Claudio,claudio-in-slack[bot]"
```

Always pass `--repo /Users/jake/code/woodrow`: without it `fp` treats the current
directory as woodrow. Invoke through `fp`, not `scripts/weekly-slack-commits.sh` (the script
rejects `--repo` by design). `fp weekly:commits` covers woodrow and api; read
folio-platform and internal-tools with `git -C <repo> log origin/main --since --until
--no-merges`, or `fp retro:commits --author "Jake Nelken" --since MON --until SUN` for
lines changed across all four.

Collection rules, unchanged from the monthly skill:
- Omit merge commits. Drop only external bots (Dependabot, Renovate, `github-actions[bot]`).
- **Do not drop Claude-authored work.** `Claude`, `Claudio`, `claudio-in-slack[bot]`
  commits and `app/claude` / `app/claudio-in-slack` PRs are AI-generated but
  human-directed. Count the ones that resolve to Jake (cascade below).
- Merge split identities first: Jake appears as `jnelken` and `Jake Nelken`.

**PRs.** Count with `gh`, never by counting `(#NNN)` suffixes:

```bash
gh pr list --repo Concentro-Inc/<repo> --state merged --limit 500 \
  --search "merged:MON..SUN" --json number,author,headRefName,mergedBy,mergedAt,title
```

- `merged:` dates are UTC. Re-query one day either side and move any PR whose `mergedAt`
  falls Sunday 19:00 to midnight ET (00:00 to 05:00 UTC Monday) into or out of the week.
- internal-tools has a merge queue: drop `rollup/*` PRs, which re-merge PRs already listed.
- Verify the repo before writing a link; a `#NNN` is only unique within one repo.

**Claude-work attribution cascade** (stop at the first rule that applies):
1. Branch prefix with a person's handle (`jake/`, `jake-agent/`, `tom/`) → that person.
2. Any other prefix (`claudio/`, `claude/`, `fix/`, none) → the human who merged it.
3. Programmatic merge (merged by an app or bot) → the human who reviewed it
   (`gh pr view <n> --repo Concentro-Inc/<repo> --json reviews`).

Bot-authored commits inherit their PR's owner: match the `(#NNN)` suffix, or, for trunk
sub-commits with no suffix, the PR whose head branch carries the same ticket ID. A commit
dated in the week can belong to a PR merged later; resolve it the same way.

**Slack.** Jake's own messages in the week (public, private and DMs), via his Keychain
user token, so it works without the claude.ai Slack connector:

```bash
python3 -I ~/.claude/skills/weekly-standup/scripts/slack-activity.py --since MON --until SUN
```

Read past the noise (#pr-review auto-posts, #random, #snack-squad, #tech-news links) for
investigations, decisions, vendor and cost work, and instructions Jake gave Claudio in
eng channels: those are untracked work.

**Browser.**

```bash
python3 -I ~/.claude/skills/weekly-standup/scripts/browser-activity.py --since MON --until SUN
```

The script prefers ActivityWatch (localhost:5600; measured active Chrome time, not AFK,
Chrome frontmost) and falls back to Chrome history for the work profile only
(`Profile 1`, Jake@Concentro). It never reads the personal profiles (`Default`,
`Profile 6`). The fallback is a heuristic: each visit is credited the gap to the next one,
capped at 10 min. A page left open on a stuck load can still inflate one domain, and the
work profile still has some personal browsing (recipes, shopping searches); exclude
clearly non-work domains before weighting.

## 2. Group into themes and weight by time

1. Group everything (commits, PRs, Slack threads, browser clusters) into 4-6 named
   themes. Ticket IDs are the best join key: a deploy preview, a Linear issue, a Slack
   thread and a trunk of commits about the same ticket are one theme. Vendor-console
   time (platform.claude.com, platform.openai.com, 1Password, Datadog monitors) usually
   joins a Slack thread to make an untracked theme of its own.
2. Estimate each theme's share of the week as the average of three shares:
   - **commit-hours**: distinct clock hours (ET) with at least one of Jake's commits on
     the theme. Hours, not commit counts, because agent-written trunks produce dozens of
     commits per hour of Jake's attention.
   - **browser minutes** on the theme's domains and titles. Split github.com and
     linear.app across themes in proportion to commit-hours unless titles say otherwise.
   - **Slack hours**: distinct clock hours with Jake's messages on the theme.
3. Days = share × the number of weekdays Jake was active, rounded to the nearest half
   day (minimum ½). Tag every bullet `(~N days)`. The tags should add up to roughly the
   active weekdays; if they don't, adjust the largest theme, not the small ones.
4. `Time split` percentages round to 5% and end with an `other` bucket. These are rough
   estimates: always write `~`.

## 3. Write

**Voice and audience.** First person ("I"). Readers are non-technical colleagues
listening at the all-hands. Name the feature, then teach it with a one-line plain-English
gloss. Describe the resulting behavior, never the defect ("A renamed document keeps its
new title", not "Fixed a bug where titles reverted"). No ticket IDs, module paths or repo
names in the prose. No roadmap promises in the close.

**Read-aloud rules.** Each bullet is a talking point Jake can expand for about a minute:
a bold theme, the time tag, then one or two sentences that make sense spoken. Put links
at the end of the bullet (1-2 per bullet), never mid-sentence. Avoid symbols and
abbreviations that are awkward to say.

**Length.** ~200-300 words, 4-6 narrative bullets total, 1-2 in `Foundations`. A quiet
week gets a short update that says so; never pad.

**Sections** (fixed order; omit empty ones):
1. `What I Shipped`: visible product work and workflow changes people would notice.
2. `Foundations`: platform reliability, data integrity, permissions, environments.
   Always include it when the week had any such work.
3. `Behind The Scenes`: tooling, automation, CI, process and operational-safety work
   (agents, cost controls, review flow).
4. `Claudio` (only if asked): one sentence with a headline count from Slack or Datadog
   (e.g. threads triaged, fixes handed off). No time-saved estimate, and skip the
   `impact:monthly` script.
5. `Numbers`.
6. `MVPs` (only if asked).

There is no "fixes" section. Reliability work goes in `What I Shipped` (a safeguard users
notice) or `Foundations` (platform or data hardening).

**Numbers** (four rows):
- `Commits landed`: Jake-attributed commits across the four repos, AI-authored included.
- `PRs merged`: Jake-attributed merged PRs across the four repos, rollups excluded.
- `Reliability improvements`: a count of business-readable reliability clusters (not
  patch commits), counted across the full attributed set, AI-authored work included.
- `Time split`: from step 2.

No `Active developers` (always 1) and no `Avg commits per developer`.

## 4. Format (Slack mrkdwn)

Slack, not Markdown: `*bold*`, `•` bullets, links as `<url|label>`, no `#` headers.

```text
*Week of [Mon D] Update*
[One first-person sentence on where the week went.]

*What I Shipped*
• *[Theme]* (~N days) — [1-2 speakable sentences.] <https://github.com/Concentro-Inc/<repo>/pull/N|<repo> #N>

*Foundations*
• *[Project name]* (~N days) — [What it means for someone using Folio.] <link>

*Behind The Scenes*
• *[Theme]* (~N days) — [Why it mattered.] <link>

*Numbers*
• Commits landed: N
• PRs merged: N
• Reliability improvements: N
• Time split: ~X% [theme], ~Y% [theme], ~Z% other

[One sentence on what I'm focused on next week, drawn from the same forward-looking sources as short mode.]
```

## 5. Deliver

1. `mkdir -p /Users/jake/code/folio-platform/docs/weekly-email-updates` and write the
   draft to `/Users/jake/code/folio-platform/docs/weekly-email-updates/MON.md` (the
   Monday of the week covered). Do not commit it: folio-platform is explicit-commit-only.
2. Put it in Jake's self-DM. If the claude.ai Slack connector is loaded, save it as a
   draft there (`slack_send_message_draft` to Jake's self-DM). Otherwise post it to the
   self-DM, which only Jake can see:
   `~/.ai-tools/bin/slack-post --channel U09K1SJTVSM --text-file <path>`.
3. Tell Jake the file path and where the Slack copy went. Do not paste the update into
   chat unless asked.
4. In the terminal report, flag any figure not comparable to the monthly convention
   (it is personal-only, it covers four repos instead of two, the time split is a
   heuristic when the browser source was Chrome history) and which browser source was
   used.

## Setup: ActivityWatch

Measured browser time needs ActivityWatch plus its **Web Watcher** Chrome extension in the
Jake@Concentro profile on the work Mac. Install it with
`~/dotfiles/install.sh --optional` (it is in `Brewfile.optional`), or
`brew install --cask activitywatch`, and add it to Login Items.

- **Modules:** aw-server, aw-watcher-afk and aw-watcher-window in `aw-qt.toml`.
  aw-watcher-input stays off, and aw-sync stays out of aw-qt because it would push every bucket.
- **Per machine:** work data never leaves the machine; each bucket ends in the hostname
  (`aw-watcher-window_jake1`), which is what separates work time from personal time.
- **Personal profile on jake1:** its Web Watcher reports the custom hostname `jake1-personal`
  (extension options), so it writes `aw-watcher-web-chrome_jake1-personal`. The script skips
  web buckets whose hostname isn't the machine's. Only that bucket syncs to the personal Mac,
  through Syncthing and the `net.activitywatch.aw-sync` LaunchAgent. aw-sync 0.14.3 panics on
  `--buckets`, so the agent runs `~/Library/Application Support/aw-sync-web-only/push-web-only.sh`,
  which pushes to a private staging folder and publishes a copy filtered to that one bucket.
- **Paradev** shows up at app level only: its window title is always the org name, so AW
  cannot split it by workspace. That is accepted; don't build a watcher for it.

Until a week has ActivityWatch data the script falls back to Chrome history and says so
in its first line. Personal-Mac setup is tracked in dotfiles
`docs/plans/activitywatch-coverage.md`.

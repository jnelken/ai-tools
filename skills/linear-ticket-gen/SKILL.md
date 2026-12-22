---
name: linear-ticket-gen
description: Use when creating or updating Linear issues — filing tickets from feedback or bug reports, checking for duplicate/overlapping tickets first, or resolving a Linear project/milestone/cycle URL when Linear MCP tools aren't authenticated (ToolSearch shows only authenticate/complete_authentication, no save_issue/list_teams).
---

# Linear Ticket Gen

## Creation eligibility

For personal DEV issues, create tickets only on Jake's explicit request or for concrete future
work outside the current branch. Do not retroactively ticket a PR or current implementation.
Hygiene observations belong in `~/.ai-tools/bin/hygiene-log`, unless Jake explicitly asks for
hygiene tickets. Work (CON/DEVX) PRs keep their required `create-pr` backfill. This gate applies before
ID resolution, deduplication, or creation; see the shared development instructions.


## Overview

Turning feedback or a feature list into well-placed Linear issues: resolve the target team/project/milestone/cycle, check for overlap before creating duplicates, then create or update via the API. Org-specific facts (known project IDs, sizing conventions) belong in reference memory, not here — this skill is the procedure, memory is the data.

**Concentro team by repo:** `Concentro-Inc/internal-tools` work goes in `DEVX`, everything else in `CON`. If `DEVX` isn't visible to the key, file in `CON` and say so. Surface and engine labels are workspace-level and apply in both. Resolve states and cycle from the chosen team. `DEVX` has no `Groomed` state and has cycles off (2026-12-22): create in `Todo` with no `cycleId`.

**Personal workspace (`jnelken`, team Dev, DEV-\*)?** Don't create the issue here — use [[jnelken-linear]] (`jlin.py new`), which refuses to file one without its `repo/*` label. This skill still owns what goes *in* the ticket (duplicate check, evidence-grade body).

## When to use

- Asked to create, file, or triage Linear tickets from feedback, a bug list, or a feature list
- Given a Linear project/milestone URL that needs resolving to IDs
- `ToolSearch` for Linear only turns up `authenticate`/`complete_authentication` — no real issue tools — so the API-key fallback below is needed

## Access

Claude Code projects normally have no Linear connector loaded (connectors are disabled in code projects), so **use the `linear` CLI — see [[linear-cli]], which owns the mechanics, the verified commands, and the silent-empty-result traps.** Don't hand-roll `curl`; `linear api '<graphql>'` already carries the auth.

```bash
printenv | grep -i LINEAR            # check first — don't assume
linear api '{ viewer { name } organization { name urlKey } }'   # sanity-check key + workspace
```

`linear api` needs CLI 2.x and authenticates from the CLI's stored workspace credential, not the environment — [[linear-cli]] has the version check and upgrade command. Which `LINEAR_*` env key exists varies by machine (`LINEAR_API_TOKEN` on some, `LINEAR_API_KEY` on others), so a raw-HTTP fallback uses `${LINEAR_API_TOKEN:-$LINEAR_API_KEY}`; a `curl` built on an unset one sends an empty `Authorization` header and fails confusingly. Don't assume either is present in a non-interactive script, CI, or another user's shell.

If you do fall back to raw HTTP, note there is no `Bearer` prefix — Linear takes the raw key.

## Resolve IDs before creating anything

| Need | Query | Gotcha |
|---|---|---|
| Project from a URL | `projects(filter:{slugId:{eq:"<last URL segment>"}})` | Pasted URLs can be stale — see below. Empty ≠ typo, could be a real mismatch. |
| Project's milestones | `project.projectMilestones` | Field is `projectMilestones`; `milestones` doesn't validate. |
| Team's cycles | `team.cycles` | No current/next flag — compute it: current cycle has `startsAt <= now <= endsAt`; next is the following one by `startsAt`. |
| User by email | `users(filter:{email:{eq:"..."}})` | — |
| Exact mutation fields | `__type(name:"IssueCreateInput"){inputFields{name}}` | Introspect instead of guessing, especially for less-common fields like `projectMilestoneId`/`cycleId`. |

### Stale URLs: don't silently pick the closest name

If a slugId doesn't resolve, **that is a blocker, not a typo to route around**. Search broadly (`projects(first:100)`, then `includeArchived:true`) to see what actually exists, but do not unilaterally pick whichever candidate sounds closest to the name you were given — a same-named active project and an archived one are not interchangeable, and guessing wrong means filing real tickets in the wrong place. Stop and ask the user which one they meant. A rename keeps the same `slugId`, so if nothing matches at all, the project may be deleted or the link may simply be wrong — say that plainly instead of proceeding on an assumption.

## Check for overlap before creating

Two passes, not one:

1. **Scoped** — list issues already in the target project/milestone and read titles *and* descriptions/state, not just titles.
2. **Workspace-wide** — `searchIssues(term:"<key phrase>")` for the core terms in the new ask. Related work often lives outside the target project/milestone.

If an existing issue already covers the ask, **update** it instead of duplicating. If the new ask contradicts something the ticket already documents (a prior decision, a different scope), don't silently overwrite — call out the conflict explicitly in the updated description and flag it to the user.

## Creating / updating

```graphql
mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { identifier url } } }
mutation($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) { success issue { identifier url } } }
```

**Default for newly-created tickets, unless the user says otherwise:** `stateId` = the team's `Groomed` state, `cycleId` = the next upcoming cycle (compute per the cycle math above). Set both explicitly on every `issueCreate` — don't leave them unset and let Linear pick a default for you.

**Exception — a ticket for work already in flight** (backfilled for a branch or PR this session is building, e.g. by [[create-pr]]): use the **current** cycle, not the next one. The work lands this cycle; filing it into the next misreports when it happened. Keep `Groomed` as the state — the PR link moves it forward.

**For updates to existing tickets** (e.g. the overlap-check case above), the rule flips: only touch `assigneeId`/`cycleId`/`projectMilestoneId`/`stateId` if the user actually asked for that — don't pull an existing ticket into a cycle or change its state just because you edited its description.

### Why this matters: the Triage trap

If the team has `triageEnabled: true` (`team(id:"...") { triageEnabled }`), a new issue created **without an explicit `stateId` and without a `cycleId`** silently lands in the `Triage` state (`type: "triage"`, distinct from `backlog`) — hidden by default in the project Issues view (the "Show triage issues" toggle defaults off). It looks like the ticket didn't get created. This is exactly why state and cycle are set explicitly on every create above rather than left to Linear's default.

## Org conventions

Known project IDs, team ID, and sizing rules (milestone = 1–2 cycle chunk of work within a project; project = an ongoing feature area) live in reference memory — check there first rather than re-deriving from scratch, and update it when you learn something new or find a stale value.

## Repo-scoped routing (Project/Labels from changed files)

If the ticket is about a specific code change (not pure feedback/bug triage) and you're working in a repo with `.github/linear-routing.json`, check it before asking the user or leaving `projectId`/`labelIds` unset. It maps changed-file globs to a Linear Project and/or Labels — the same config an automated ticket-creation script in that repo consults, so a hand-filed ticket ends up routed the same way an automated one would be. Match its `labels` values against the workspace's existing "Product Area" label taxonomy (already loaded via `list_issue_labels`) rather than inventing new label text, and only set a `project` when the config says to — it's deliberately sparse (durable app boundaries only, not every feature area) to avoid stale project references.

## Apply a product-surface label

Every issue gets **exactly one** product-surface label from whichever of these three groups fits:

- **Product Area** (`f48ece26-7f45-4bbf-b3a6-dd5bbf3d5026`) — user-facing Folio work.
- **Management Portal Area** (`8c1a378e-b164-4101-a143-ed7164e0e706`) — work in the internal admin app (`apps/management/` in woodrow, `src/routes/management/` in api).
- **Engineering Area** (`52ee0d95-71b0-47c5-93ac-b1a91f3f80ba`) — pure engineering/infra work with no product surface at all (CI, lint, cloud infra, observability, backend ops, internal DevX tooling, dependencies).

Resolve children by name via `issueLabel(id: "<group id>") { children { nodes { id name } } }` rather than hardcoding child ids, since the taxonomy grows. A ticket carries one child from each of two groups only if it genuinely spans both — otherwise exactly one. If a ticket is real product/feature work but no existing child fits (a missing-taxonomy gap, not an infra ticket), don't force it into Engineering Area — ask instead. If nothing fits at all, ask rather than guessing or leaving it unlabeled.

### Engine labels — a second, optional axis

Separately from the surface label, flat **ungrouped** labels record *what powers* the work: `ai`, `tiptap`, `extend`, `neon`, `pg-boss`, `merge`, `ag-grid`. Resolve them by name (they have no parent) and apply **any number, or none** — unlike the surface label, they are not mutually exclusive. A ticket can be both `ai` and `tiptap`.

Apply one **only when the engine is the subject of the ticket**, not when the surface merely sits downstream of it. The test: *would this ticket change or disappear if we swapped that vendor?* A Document Studio access-scoping bug is `Document Editor` with no engine label — the work is Prisma, not ProseMirror. A Document Studio *highlight-mark* bug is `Document Editor` + `tiptap`.

Never invent a new engine label — ask first. The set is deliberately small.

Full rules and the current tables: the Linear document ["Labeling: surface areas and engine labels"](https://linear.app/concentro/document/labeling-product-area-vs-management-portal-area-fb86578031d8) in the Management Portal project. Don't duplicate its tables here — it's the source of truth and changes as pages ship.

This doesn't change the overlap-check flow above — check for duplicates first, then label once you're creating or confirming the issue.

## Common mistakes

- Querying `milestones` instead of `projectMilestones` on `Project`
- Creating a ticket without checking for overlap both in-scope and workspace-wide
- Trusting a pasted URL's slugId without verifying it resolves, or guessing between candidates when it doesn't
- Setting cycle/milestone/assignee on tickets the user didn't ask to schedule
- Leaving a ticket without a product-surface label, or applying more than one without it genuinely spanning both surfaces

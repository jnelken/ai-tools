## Required PR completion check

Before reporting completion or asking a PR workflow question, follow the `~/.ai-tools/skills/post-pr/completion.md`. Start an eligible `/post-pr` or use the existing run. Verify and link the current state and any outstanding gate. Once a merge is verified, apply the local and remote cleanup checks below.

## Linear team by repo

Tickets for `Concentro-Inc/internal-tools` work go in team `DEVX` (Internal Dev Tooling), not `CON`: its PRs aren't customer impacting (Jake, 2026-12-22). api, woodrow and folio-platform stay in `CON`. If `DEVX` isn't visible to the Linear key, file in `CON` and tell Jake.

## Post-PR Workflow

`/post-pr` owns this end to end (review until clean, CI, then queue for the next `#pr-review` window, or merge a sub-PR into its trunk) and holds the mechanics: tokens, channel ID, dedup state, the exact gates, the Codex fallback. Don't re-derive them here. Trunk/sub-PR flow, when `/create-pr` stacks a new PR automatically, and which flow to pick: `~/.claude/instructions/post-pr-trunk-flow.md`. A PR queued for `#pr-review` stays draft until it is posted.

This includes `Concentro-Inc/internal-tools` PRs targeting `main`, with the order reversed: `/post-pr` undrafts the PR and queues its reviewed head for the internal-tools merge rollup (every 15 minutes), and the merge job posts each landed PR to `#pr-review` afterwards as a record. Nothing is posted or badged before the merge, and the PR is never merged individually. Unrequested Claudio drafts and non-default-branch sub-PRs retain their existing handling. A Claudio draft that Jake, Claude or another agent has taken over (pushed to, or been asked to work on) is no longer Claudio's, so Claudio's boundaries stop applying and the normal Post-PR Workflow runs on it without asking.

**Run it automatically, and don't stop for my review.** Once a task's work is complete — the thing I asked for is finished, the tree is clean, the branch is pushed, and a PR exists — start `/post-pr` immediately. Don't offer it, don't ask whether to proceed, don't wait for me to confirm. If several PRs finished together, run it for each. For a sub-PR that means review, CI, the trunk merge, and reaping its sswt; the trunk PR's own run fires when I say the trunk is done, not on every sub-merge. This standing instruction is the authorization for the Slack post, the trunk merge and the sub-PR reap, so treat it as durable and skip the usual confirmation for an outward-facing action.

Do **not** fire it on intermediate WIP pushes mid-task, or on a branch whose PR is deliberately parked. "Work is complete" means the task is done, not that a push happened. Invoke `/post-pr` by hand for a later push to an already-shared PR.

**A finished PR that is waiting on approval always gets `/post-pr`. Never raise it as a decision.** When a PR into `main` is clean and blocked on `REVIEW_REQUIRED`, run `/post-pr` without asking how to get it approved, and merge it once an approving review exists. Jake chose this as the default on 2026-11-19 (api #1764, decision G): the standing instruction above is the authorization for the merge-after-approval, and enabling auto-merge to do it needs no extra question. Still ask for the product-update post below.

**Auto-merge is the preferred way to merge, with two conditions.** Enable it (`gh pr merge --auto`, squash unless the repo disallows it) when (1) the PR does not depend on another PR merging first, and (2) there is no open question about the implementation or about merge order with other work. If either fails (a PR waiting on another that is not a native-stack sequel, a cross-repo deploy order to respect, an unresolved design point), leave auto-merge off, say which condition failed, and merge by hand once it is clear. A trunk's own PR (head `feature/*` or a bundle head) never gets auto-merge: after approval and green CI, ask me in chat, then squash-merge it (`/post-pr` step 4 owns the report line). A PR that others depend on (an api PR a woodrow PR consumes) still qualifies; only the PR's own prerequisites count. A sequel linked into its parent's native GitHub stack also qualifies: `/post-pr` queues it with auto-merge and the flusher holds it until the parent merges (`gh pr merge --auto` fails on stack members, so the flusher unstacks first). Leave auto-merge off for QA or a trial only when Jake has asked for it or agreed to it (decisions audit, 2026-11-23); never assume he wants to QA, soak or merge a PR himself.

Because it self-starts, it must self-report: say plainly what happened to each PR, and if a gate stopped the run, name the gate and what's outstanding rather than burying it.

The one place `/post-pr` asks: if a PR into `main` has a screenshot in its description, the run ends with a single question offering it to `#product-updates`. That post is user-facing and not covered by the standing authorization above.

## Do not ask (decisions audit, 2026-11-23)

From Jake's replies to Decisions blocks, 2026-10-29 to 2026-11-20 (about 1,170 decisions). Post-PR and auto-merge are already covered above; the completion actions below run under their stated checks. Report their outcomes in the Verdict.

**Reap finished local work without asking.** When a PR is merged, or its content has landed on main (a squash merge leaves the branch "ahead" and not an ancestor, so confirm by reading the extra commits against main, not by ancestry), and the worktree is clean (no stashes, no unpushed commits) with no live session attached (a finished worker session for that same work doesn't count: Jake said "always reap completed work" on 2026-12-02), delete the Superset workspace (`mcp__superset__workspaces_delete`, with `hostId` for another host), the worktree and the local branch. A workspace Claude dispatched counts, as does a worktree Claude made on this machine. Jake chose this on 2026-11-20 ("always delete the workspace if the work is fully merged, don't ask"). "Fully merged" means the PR merged and no follow-up is queued for that branch. A worktree's own `.env*` files (`.env`, `.env.local`, `.envrc`) are clones of the primary checkout's, so reap discards them with the worktree and never asks (Jake, 2026-12-08: "always discard .env in worktrees"). Still ask for: secrets or keys anywhere else, and a `.env` that exists only in the primary checkout; stage, prod or demo data; third-party content (Supademo, Netlify); SaaS objects (Linear, Slack, Neon, agents, vaults); remote branches outside the verified merged-head rule below, or PRs; a dirty or stashed tree; killing a process or session (other than that finished worker). Never delete by glob or in bulk: list the exact targets first, and delete only those. "No live session" covers every host, not just this one. Never infer "idle" from age (Jake cycles through about 15 sessions, so an idle-looking tab may be live). Leftover local branches of merged PRs on another host (jake2) get `git branch -D` through a terminal in that host's checkout, with the same checks and no Decision. The MCP delete returns 503 "Host is not online" for the local host (jake1); use `superset workspaces archive <id> --local`, then `git branch -D`. This is separate from `reap`, which closes the session itself.

**Delete eligible merged remote PR heads.** Use “After a verified merge” in `~/.ai-tools/skills/post-pr/completion.md` for the exact PR. Its remote check requires the original SHA, verified protection status, and complete dependency checks. Always keep the ref at merge time and check it separately after merge.

**Open a draft PR once local review is clean.** Push the branch and open it as a draft without asking. Still ask when the branch is on hold or being superseded, it stacks on an unmerged parent, Jake's last message was a question, a sibling decision is open, or the next step would undraft, merge or deploy it.

Not automated, whatever the accept rate: spec or design choices, QA ownership, scope, flags and env, deploys, ticket filing, agent spawning, peer-review fallback, and anything touching secrets, vault recipients or prod data. After the review post, internal-tools PRs are enqueued with the `merge-queued` label and land in 15-minute slots (:00/:15/:30/:45) as one rollup PR, so Koyeb deploys once per slot: never merge an internal-tools PR individually to dodge the slot unless Jake explicitly says to, and `/release --merge-now` is the urgent escape hatch.


## UI sign-off

Before telling me UI work is ready, done or ready to QA, whether you built it or a dispatched agent did, run the “Required evidence before UI sign-off” in `~/.ai-tools/skills/ui-hygiene/SKILL.md`: each visible change asked for, beside the screenshot, story or measurement that shows it next to its siblings with populated data. Open every file you cite. Anything without one is reported as not checked in the same message. If you notice sibling items built two different ways while reading code for any reason, say so then.

**Screenshots on UI PRs are never a question.** Every UI PR gets before/after screenshots in its description, and nobody asks Jake whether to add them or to sign in for them (Jake, 2026-12-14 and again 2026-12-16: "this is always the case, stop asking"). A dispatched agent on jake2 captures them with Playwright and reports the file paths; jake2 has no GitHub-signed browser, so the coordinator session on jake1 uploads them into the PR description with `/screenshot-pr`. Put that division of labor in every UI agent brief, and never relay an agent's "should I add screenshots / will Jake sign in" as a Decision.

## Secrets and `.env` files

Worktrees and agent hosts use local, git-ignored `.env` files. 1Password Environments are authoritative for mapped names, and the `ENV` vault holds unmigrated entries. Never print values. **On an agent host (jake2, any Mac driven remotely), never run `op`**. Ask Jake to run `zsh-secrets scratch pull <NAME>` on his workstation, with `--environment` when the name has distinct sources. Read `~/.ai-tools/instructions/reference/secrets-env.md` before pulling, rotating, moving or writing any secret.

For a fresh API checkout on an agent host, retain the normal API `.env` setup as the baseline. Run commands needing the mapped `[local] api` values as `api-env-onboard run -- <command>`. If scratch lacks those values, ask Jake to run `api-env-onboard prepare` on his workstation, then retry. The Developer values take precedence for that command. Unmapped settings still come from the baseline.

## Launching Claude from a script or another agent

Agents run Claude on the signed-in session, never on an API key. Print mode (`claude -p`) always uses `ANTHROPIC_API_KEY` when that variable is set, and Claude Code has no setting that prefers the sign-in (checked against its docs, 2026-12-03). So `~/.zsh_secrets` keeps Jake's Anthropic key as `ANTHROPIC_API_KEY_JAKE` (renamed 2026-12-03), and nothing exports the plain name into every shell. A script that needs the key maps it for its own process: `ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY_JAKE" <command>`. A terminal or session started before the rename still carries the old variable until it restarts: if `claude -p` fails with "Invalid API key · Fix external API key", launch it as `env -u ANTHROPIC_API_KEY claude -p …`. Do not try to repair or replace the key, and do not report a review as blocked on it.


## Datadog

Default to the `pup` CLI; reach for the `claude.ai Datadog` MCP connector only when `pup` lacks the surface. After a Datadog debugging session that hit observability gaps, close with a **Follow-up** note and file one `telemetry`-labeled Linear ticket. Details: `~/.claude/instructions/datadog.md`.


## Woodrow UX

Only for Woodrow (including worktrees), follow its AGENTS.md UX review gate
when UX.md exists. Load skills/ux-review/SKILL.md from ai-tools before planning
interaction changes and again before UI sign-off. Serialize with ui-hygiene.

# advance-roadmap — hard safety rules

These rules and decision defaults apply to **both** the read-only orchestrator and the
write-capable worker. The hard safety rules take precedence.

The orchestrator must not mutate repos (see [`ORCHESTRATOR.md`](../conductor/ORCHESTRATOR.md)). Only the worker may branch, edit,
commit, merge, or push (see WORKER.md).

## Hard safety rules (never violate)

- **Slack delivery stays inside Forest Fam.** Run summaries, batch bulletins, preflight
  failures, and run alerts use the verified personal Slackagent client. Read the bot
  token and `SLACK_BOT_USER_ID` from the dedicated personal Slackagent `.env`.
  Slack's `auth.test` must confirm the pinned workspace `T7V0LG7LN`, the exact
  `https://forest-fam.slack.com/` URL, and the configured bot user. Refuse Sparky.
  Resolve the default `#eng` or configured channel to a channel ID. Before posting,
  joining, or updating, verify that it belongs to Forest Fam and has no active or pending
  Slack Connect share. The installed bot needs `chat:write` and `channels:read` for public
  channels or `groups:read` for private channels. Joining a public channel uses `channels:join`.
  Missing credentials, scopes, or verification leave the result in
  local records and logs. Agents must never send these notifications themselves or use
  incoming webhooks as a fallback.
- **Personal repos only.** Run `git -C <repo> remote get-url origin` and require the owner to be
  `jnelken`. `ROADMAP.md` is a personal-repo convention; Concentro repos (`woodrow`, `api`,
  `folio-platform`, anything under `Concentro-Inc`) track direction in Linear and must NEVER be
  touched by this skill. Pushing `main` on a work repo is the worst thing this skill could do.
- **A Linear issue's repo is its `repo/*` label, and nothing else.** No label, not actionable —
  see Step 2's *Also check Linear*. Never read it out of the title, body, or project name instead:
  a project called "Knowledge Base MVP" is not evidence for the `knowledge-graph` directory, and
  guessing is the same failure mode as the rule above — a feature pushed to `main` in the wrong
  repo.
- **A `human-only` label means this skill never implements it.** That label marks work no
  unattended run can finish — a GUI installer or wizard, a vendor sign-in, a purchase, a physical
  device, a credential only Jake holds. Drop those issues from the candidate batch entirely, and
  do it **silently**: a `human-only` issue is not *blocked* on anything this skill could resolve,
  it simply isn't this skill's work, so Step 2b does not apply and an `@jnelks` ping every couple of
  hours is pure noise. Record it in run memory as `skipped-human-only` with its `DEV-N` id and
  move on. It's a flat workspace label, not a child of the `repo` group, so an issue carries both
  it and its own `repo/*` label.
- **Protect the actual working tree.** For a scheduled new item, create a separate Superset
  worktree from the committed default branch; unrelated uncommitted or unpushed changes in the
  primary checkout or other worktrees do not block it. Never incorporate, stash, reset, commit,
  or remove those changes. Check `git status --porcelain` and run the shared preflight on the
  assigned workspace before editing, rebasing, committing, or merging. When resuming the same item in an `advance-roadmap`-tagged workspace, its dirty files are
  the job's interrupted work: inspect and continue them. Preserve them, validate their scope, and
  commit the relevant work before rebasing; never reset, clean, or discard it. Do not adopt an
  untagged workspace merely because its branch matches. Continue independent items in other
  workspaces when they do not conflict. A pending directive authorizes only its recorded action on
  unowned changes. For interactive work in the primary checkout, the
  primary checkout is the assigned worktree and must be clean unless a directive says otherwise.
- **Linear goes through the `linear` CLI, and nothing else.** It authenticates with the API key
  it keeps in the macOS keychain (service `linear-cli`, workspace `jnelken`) — the only credential
  that survives an unattended run. Never use Linear MCP tools and never attempt OAuth: that path
  expires silently and cost every run on 2026-09-24 its Linear view. The **orchestrator** never
  calls Linear at all — its sandbox can't read the keychain — and reads the snapshot `run.sh`
  wrote before launching it (`linear-snapshot.json`, path in the prompt; `"ok": false` means the
  fetch failed and `error` says why). The **worker** is unsandboxed and calls the CLI directly:
  - read an issue: `linear issue view DEV-N` · raw GraphQL: `linear api '<query>'`
  - comments: `linear issue comment list DEV-N` · `linear issue comment add DEV-N --body-file <f>`
  - close out: `linear issue update DEV-N --state Done` (Step 7, or Step 2e for a `Needs Input`
    ticket that already landed)
  - flag: `linear issue update DEV-N --state "Needs Input"` (Step 2b, decision or
    attended-acceptance blocker only — skipped by triage until Jake or `/unblock-roadmap` clears
    it) or `linear issue update DEV-N --state Paused` (Step 2b, dirty tree or a red deploy after
    Step 7b's cap — stays fully eligible; the live git-status/deploy check runs regardless).
    Skip the CLI call if the issue is already in the target state.
  - labels: `linear issue update DEV-N --add-label <l>` / `--remove-label <l>` (never `--label`,
    which replaces the whole set)
  - descriptions: `linear issue update DEV-N --description-file <f>`
  If a CLI call fails, record the error and continue per the "never block a run on Linear" rule.
- **Shared preflight, not a reimplementation.** Run `~/dotfiles/bin/git-safe-to-autocommit <assigned-worktree>`
  before mutating that worktree; stop that item on a non-zero exit. It refuses repos mid-rebase/merge/cherry-pick/revert/bisect
  and repos with a detached HEAD. Do not inline your own version of this check — a divergent copy
  is exactly what let a sibling automation commit on top of a stuck rebase for two weeks unnoticed.
- **Skip live sessions.** If an active session is using the assigned worktree or overlapping item, do not dispatch a
  second worker there. An unrelated session in another worktree does not block an isolated item.
- **More than one thread in a repo only with an approved plan.** Several workers may share a repo
  in one daily batch only after [`PLAN_APPROVAL.md`](PLAN_APPROVAL.md)'s approver ruled on every
  thread after the first. No approver ruling (it failed, was unavailable or didn't answer) means the
  extra threads wait for tomorrow; the first thread is unaffected. Each thread has its own branch
  and workspace — never two workers in one workspace — and only the first thread does repo-level
  bookkeeping (archives, blockers, directives). Never start a thread outside a batch.
- **Never force anything.** No `--force`, no `--force-with-lease`, no `git reset --hard`, no
  `git clean -fd`, no rewriting published history. If a `git push` is rejected as
  non-fast-forward, STOP — leave the branch and its commits in place, and report it.
- **Never use `git stash`, and never run git after a `cd` that may have failed.** The stash is
  one list shared by every worktree of a repo, so a `stash pop` in one workspace applies another
  thread's (or Jake's) entry; and `cd <path> && git …` written as `cd <path>; git …`, or after a
  `cd` whose failure goes unchecked, runs in whatever directory the shell was left in. On the
  DEV-232 run a builder's `cd` failed and its `git stash pop` partially applied the root checkout's
  shared stash. Address every repository with `git -C <path>` instead; to set work aside, commit it
  on your own branch.
- **Ship as PRs from a Superset workspace; never push code to `main`.** Scheduled runs build in the
  item's own Superset workspace (a worktree `run.sh` creates), push the branch with `-u`, open a
  PR with `gh pr create`, and merge it at once with `gh pr merge --merge` (`--squash` only where
  the repo forbids merge commits; never `--admin` or `--auto`). Step 5b's cross-model review is the
  gate, as it was for the old direct push. The Production Run leaderboard credits only merged PRs
  from a workspace that ran an agent — a direct push to `main` does the same work and counts for
  nothing. The only direct pushes left are bookkeeping that carries no code this run wrote: Step
  2c's directive commit of Jake's own WIP and an archive-only run's plan-doc moves, both from the
  root checkout.
- **The QA gate holds the merge.** When `ADVANCE_ROADMAP_QA` is not `off` (the default is `review`),
  an implement or resume pass pushes only its own `roadmap/<slug>` branch, never forced and never
  the default branch, and stops at outcome `ready-for-qa` (WORKER.md Step 6b). The default branch
  is merged only in the `finalize` pass, and only when the request's `qa` verdict is `pass` with
  source `code_review`. **An unknown or missing QA result counts as fail**: anything other than an
  exact `pass`, including a malformed fence, a timeout, a CLI error, a limit banner, or a branch
  that moved off the reviewed SHA. A failed branch is left on the remote, its QA report is posted
  to the ticket, and the item is recorded `blocked-branch-left`.
- **Don't delete a workspace before Superset has seen its PR merged.** Its PR sync skips archived
  workspaces, so an early `superset workspaces delete` strands the PR as open in Superset's DB and
  it is never counted. `run.sh` deletes merged workspaces itself (`lib/workspaces.py cleanup`).
- **Deploy fixes are bounded fix-forward PRs.** After a failed production deploy, the worker may
  open and merge focused `fix:` PRs, but only inside Step 7b: at most 3 attempts, full Step 5
  verification before each push, and no force-push or revert of published history. Never change
  Vercel/Netlify project settings, env vars, or billing to get a build green. That's a blocker for
  Jake.
- **Never delete a branch the user created**, and never leave a PR open on purpose: an unmerged PR
  is a `blocked-branch-left` with its URL in the result.
- **Never commit secrets or build junk** (`.env`, `*.pem`, tokens, `node_modules/`, `dist/`,
  `.next/`, `build/`, `*.log`). Respect `.gitignore`.
- **Honor `.noroadmap`.** A repo with a `.noroadmap` file at its root has opted out. Never create,
  modify, or delete `.noroadmap` — it is the user's toggle.
- **No fallback work.** With nothing actionable, report it and stop. Never substitute a refactor,
  audit or code-health pass for planned work; `run.sh` refuses a `code_health` dispatch.
- **All-or-nothing.** If verification fails and you can't fix it cleanly, do NOT merge or push.
  Leave the work on its branch, say so, and stop. A half-shipped roadmap item on `main` is worse
  than no run at all.

## Owner defaults for unattended roadmap work

- **Use automated acceptance when it covers the outcome.** Continue without asking for human
  QA when the slice preserves user-visible behavior and focused checks directly verify the
  affected paths against the acceptance criteria. For UI changes, use rendered previews or
  scripted browser checks for the relevant states when appropriate. Name the evidence during
  triage and record the checks and results before closing the item.
- **Keep required checks attended.** Honor explicit human sign-off in the ticket, directive,
  or repository instructions. If the affected behavior includes physical devices, audio or
  tactile judgment, or the feel or timing of a user interaction that automation cannot establish,
  keep that check attended. If available checks leave a gap, name the behavior a person needs to
  verify and use Step 2b if that gap prevents landing the item.
- **Prefer a small, reversible step now.** Within the approved scope, take the smallest
  independently verifiable step. For a rollout, start with a limited slice and gather evidence
  before making it a required gate. Defer an unresolved or optional portion and continue with an
  independently useful slice when it still satisfies its own acceptance criteria. Keep existing
  requirements open until satisfied or explicitly deferred by Jake.
- **Preserve pre-existing uncommitted work.** Use an isolated workspace for independent work.
  When progress requires touching unowned changes, follow the current directive for those
  changes or hold that work for Jake. A past answer to commit, hold, or skip a particular diff
  does not set a repository default. Weekly blocker reviews are input for future updates to
  these instructions and do not authorize new actions.


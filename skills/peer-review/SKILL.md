---
name: peer-review
description: Use when the user wants an independent code review of the current branch (or uncommitted changes), using the claude-reviewer agent when Codex authored the last commit and Codex otherwise, mechanical findings applied as edits, and — by default — the branch pushed and the PR notified with the round count once review comes back clean; pass "local" for no-push, no-PR-contact behavior. Trigger phrases include "peer review", "run codex on this", "self-review before I push", "codex my changes", "do a local review first", "keep reviewing until clean", "cycle codex locally", "review and push when clean", "local review only".
---

# Peer Review

## Overview

Choose the reviewer from the last commit's authorship: the `claude-reviewer` agent for Codex-authored work, the `codex-reviewer` agent otherwise. Review the current branch's diff, triage the findings, apply the mechanical fixes, and commit. Two modes, chosen by the optional `local` argument (step 1):

- **Default (push mode):** once the review comes back clean (or a round 3+ finds no P1, or the `/loop` ceiling is hit) with no unresolved P1/P2 findings, push the branch and — if a PR already exists for it — post a comment reporting how many review rounds ran before this push, plus the model and reasoning effort for both sides: the selected reviewer and the orchestrating reviewee that triaged/applied its findings. Gives human reviewers a signal for how much ground the independent reviewer already covered before they open the diff.
- **`local` mode:** the original behavior — review → fix → commit, never push, never touch `gh`. Use this for a review pass with zero PR-side effects (e.g. reviewing someone else's branch, or you're not ready for this to be visible).

Composes with `/loop` for iterative convergence in either mode.

For addressing comments **already posted** on a GitHub PR by a bot reviewer, see [[babysit-pr]] instead — this skill runs fresh review passes. For driving Codex on GitHub itself (not a local pass), see [[cycle-review-pr]].

## Reviewer models and effort (defaults)

Review rounds default to the latest **Sol** for Codex and **Opus** for Claude, both at **high** effort.

- **Codex:** the `codex-reviewer` agent resolves `gpt-latest-sol` from the Codex model picker before launching each review. It passes the resolved model ID with `-c model=…` and requires an exact match in the review transcript before reporting success.
- **Claude:** the latest Opus, via `model: opus` in `agents/claude-reviewer.md` (the alias tracks the latest).
- **Effort:** high. The one documented exception is step 2's step-down to medium on a round 3+ that follows a P1-free round; never go below medium.

A round whose recorded reviewer model is not the latest sol or Opus is not a completed default round; say so in the report instead of passing it off.

## How to invoke

Single pass, default (push) mode:
```
/peer-review
```

Single pass, local-only (no push, no `gh` calls):
```
/peer-review local
```

Iterative until clean (recommended for non-trivial diffs) — **this is how you cycle** through multiple review→fix→review rounds; step 7 owns the loop-continue decision and the anti-loop ceiling. Works in either mode:
```
/loop /peer-review
/loop /peer-review local
```

Scope hints combine with the mode keyword in any order, e.g. `/peer-review local uncommitted` or `/peer-review base=develop`. Auto-detect scope otherwise (see step 1).

Fan a round out across several concurrent Codex lenses with `lenses=N` (2–4), e.g. `/peer-review lenses=3` or `/loop /peer-review lenses=4`. Step 2 splits the focus prompt into N lens prompts and runs them at once; step 3 triages the union. Same round count, same lock, same commit — only the wall-clock per round changes. Defaults to 1; step 2 says when to reach for more.

## When NOT to use

- Diff is empty (nothing changed vs base, no uncommitted work) — exit immediately, tell the user there's nothing to review.
- User wants to address comments **already posted** on a GitHub PR — that's [[babysit-pr]], not this.
- The selected reviewer CLI or command is unavailable — use the Claude-to-Codex fallback in step 1.5 when it applies; otherwise surface the failure.

## One iteration

### 0. Check for a round already in progress

A full round (`codex review` → triage → apply → commit) can take 5–10+ minutes. If another `/peer-review` invocation — a different session, another agent, or the user working the same branch by hand — is mid-round, starting a second review before that round's fixes are committed reviews a moving target and produces stale, duplicate findings (a finding gets reported that the other round already fixed). Reviews must not begin until the previous round is fully committed or concluded. Guard with a lock file scoped to this worktree:

```bash
GIT_DIR=$(git rev-parse --git-dir)
LOCK="$GIT_DIR/peer-review.lock"
if [ -f "$LOCK" ]; then
  age=$(( $(date +%s) - $(cut -d' ' -f1 "$LOCK") ))
  if [ "$age" -lt 2400 ]; then
    cat "$LOCK"   # a live round holds the lock — do not start a new review
  else
    rm -f "$LOCK"  # stale (>40min, past the reviewers' 30min timeout) — previous round crashed; self-heal
  fi
fi
```

- **Lock held (age < 40min):** don't start a review this iteration.
  - Standalone (`/peer-review`): tell the user a round is already in progress in this worktree (report the lock's age and contents) and stop.
  - Under `/loop`: skip straight to `ScheduleWakeup(90s)` with reason `"waiting for in-progress peer-review round to finish"`, no review run. This does not count toward the anti-loop no-progress ceiling — you didn't run a review, so there's nothing to have converged or not.
- **Lock free (or just cleared as stale):** claim it before invoking codex, recording the HEAD you're reviewing against:
  ```bash
  echo "$(date +%s) pid=$$ head=$(git rev-parse --short HEAD)" > "$LOCK"
  ```
- **Then reset the per-PR state if this is a different PR than the last round reviewed.** The round counter, last-P1 count, focus prompt, lens partition, escalate flag and model ledger live in `$GIT_DIR`, and a worktree outlives its PR: after a merge, the next PR on the same branch name (or the same reused worktree) would start at the old round count and review against the old focus prompt. Key the state on the PR number, falling back to the branch name when no PR exists yet:
  ```bash
  GIT_DIR=$(git rev-parse --git-dir)
  PR_KEY=$(gh pr view --json number -q .number 2>/dev/null)
  [ -n "$PR_KEY" ] || PR_KEY="branch:$(git branch --show-current)"
  if [ "$(cat "$GIT_DIR/peer-review-pr" 2>/dev/null)" != "$PR_KEY" ]; then
    rm -f "$GIT_DIR"/peer-review-rounds "$GIT_DIR"/peer-review-last-p1 \
          "$GIT_DIR"/peer-review-escalate "$GIT_DIR"/peer-review-focus \
          "$GIT_DIR"/peer-review-lenses "$GIT_DIR"/peer-review-models.tsv "$GIT_DIR"/peer-review-ui-hygiene
    echo "$PR_KEY" > "$GIT_DIR/peer-review-pr"
  fi
  ```
  A reset means round 1 and a fresh focus prompt (step 2). Never reset between iterations of the same PR: that would clear the round count and the "do not re-report" lines mid-loop.
- **Release the lock as the last action of every iteration**, unconditionally, on every exit path — after step 5/6's commit-or-report, or immediately if you exit early (codex failed, nothing to review, lock was held by someone else). `rm -f "$LOCK"` before ending the turn. This only removes the lock — the round counter (step 2) is a separate file and survives.

### 1. Determine scope and mode

Parse the invocation for two independent things — order doesn't matter, either/both/neither may be present:

- **Mode:** `local` keyword present → local mode (never push, never call `gh`). Absent → default push mode. Carry this forward; it gates step 8.
- **Lenses:** `lenses=N` present → run N concurrent Codex reviews per round (clamp to 2–4). Absent → 1, unless step 2's matrix rule promotes it. Carry this forward; it shapes step 2.
- **Hard constraints:** these are the safety rules every reviewer must obey: commands not to run, files not to read, systems not to touch. Read `$GIT_DIR/peer-review-constraints`, which `/post-pr` step 2 writes. Its first line is `pr:<PR_KEY>` (the key from step 0), and every later line is one rule. Use the rules only when that key matches the current one, so a stale file from an earlier PR in a reused worktree never applies. When this iteration's own context sets hard rules (Jake's message, or the prompt of whoever invoked `/peer-review`), and the file doesn't hold them yet, write them there yourself in the same format. Step 0's reset deliberately leaves this file alone, because `/post-pr` writes it before round 1. Carry the rules forward: step 2 passes them to every reviewer.
- **Scope hint:** pick exactly one mode based on repo state (and any user hint):

| State | Scope | Command |
|---|---|---|
| User said `uncommitted` OR branch is `main`/`master` with dirty tree | uncommitted | `codex review --uncommitted` |
| User said `base=X` | branch vs X | `codex review --base X` |
| Current branch != main/master AND clean tree | branch vs main | `codex review --base main` (or `master` if that's the default) |
| Clean tree on main/master | nothing to review | exit |

Detect the default branch with `git symbolic-ref refs/remotes/origin/HEAD --short 2>/dev/null | sed 's@^origin/@@'`, falling back to `main`. Remember this value — step 8 needs it to refuse to push the default branch.

If both committed-branch-changes AND uncommitted changes exist, ask the user which scope they want — don't guess.

### 1.5. Select an independent reviewer

**If Codex authored the last implementation commit, use the `claude-reviewer` agent instead of `codex-reviewer`.** Use the last commit as the simple routing rule; do not count the branch's commits. Ignore merge commits when locating that implementation commit:

```bash
git log -1 --no-merges --format=fuller
```

Use author/co-author attribution, commit trailers, or direct session evidence of who wrote the change. A commit under Jake's Git identity can still be Codex-authored; the current session having made that commit is sufficient evidence. A human Git author alone does not identify the coding agent. For uncommitted scope, use the agent that wrote the pending diff. If authorship is unknown, keep the Codex default and report the uncertainty. An explicit user choice of reviewer takes precedence.

Keep the selected reviewer for the entire current `/loop` invocation, including review-fix commits. Re-evaluate on a new invocation. Steps 0 and 3–8, including the lock, triage, convergence ceiling, mode, push and notification gates, apply to either reviewer. The Codex command table in step 1 and the Codex runner below apply only when Codex is selected.

**Claude unavailable:** If Claude cannot run because its CLI, authentication, service, or quota is unavailable, use the `codex-reviewer` for a fresh review even when Codex authored the change, and keep Codex for the rest of that loop. Keep the same scope, focus, effort, and gates; the failed Claude attempt is not a completed round. Report the fallback and its actual reviewer model. This is a separate Codex review session, not cross-provider independence. Do not treat a substantive finding or an eligibility skip as provider unavailability; a skipped review is not clean. If Codex cannot complete the fallback, follow its failure and limit rules below.

### 2. Run the review — Claude path

When step 1.5 selects Claude, dispatch one Agent call with `subagent_type: "claude-reviewer"` and lens label `main` for the target worktree. Pass the PR URL (when available) and current HEAD, plus the shared scope, effort and focus inputs below; prepare those before dispatch. The orchestrator never runs reviewer commands itself.

- Ask Claude to perform the requested review even when the PR is draft, small, or previously reviewed. Those automatic eligibility skips are not a completed peer-review round. Do not undraft a PR to obtain a review.
- In `local` mode, or when no PR exists yet, explicitly request review of the local diff instead of PR lookup; prohibit GitHub calls and posting. In push mode, request findings in the returned block without a PR comment; step 8 owns the cumulative notification.
- Keep Claude as the reviewer and the orchestrating agent as the triage/apply side. Use the agent's `reviewer:` line for Claude's effective model and effort, or report `unknown`; do not parse it using the Codex transcript format or report a Claude round as `codex review`. Record the actual reviewer command/model in the per-round ledger and step-8 comment.
- A skipped review is not clean: release the lock, surface the skip reason, and stop without opening the post-PR gates. Handle returned statuses and record completed rounds using the shared rules below.
- On a completed review, continue at step 3. Apply mechanical findings, then rerun Claude on the updated diff until clean or the existing ceiling is reached.

### 2. Run the review — Codex path

When Codex is selected, dispatch via the Agent tool with `subagent_type: "codex-reviewer"` — one call with label `main`, or the parallel lenses below. The effort selection, focus preparation, status handling and round recording here also apply to the Claude path.

**Select this round's reasoning effort before dispatching the reviewer.** The step-down is driven by **what the last round found**, not by how many rounds have run — a round number is a proxy for convergence, while "the previous round surfaced no P1" is direct evidence of it.

- **Rounds 1–2: always high.** Round 1 is the highest-yield pass, and a single clean look at a fresh diff is weak evidence. This floor is not overridable by the P1 signal.
- **Round 3+: medium once the immediately preceding round found zero P1 findings**, high otherwise. A round that turned up a P1 means the diff is still yielding substantive defects and the next pass should reason just as hard.
- **Never below medium.** A low-effort round that comes back quiet reads exactly like convergence, which is the one thing it cannot be trusted to establish — and the later rounds where it would apply are precisely where a trustworthy "it's quiet" matters most. Cheap silence is worse than no round at all.

Step 3 can still override back to high when a round surfaces genuinely new ground.

**Why the floor is high (paired runs, 2026-10-16).** `codex review` at high vs medium on the same diff, 26 merged api PRs, 116 runs, every finding triaged against the code. Medium was ~40% faster (median ~24–26 s vs ~41 s per pass) but found a real bug in 2 of 9 runs on the three PRs that had one, against 7 of 9 for high, and never caught one high missed. 69% of medium's findings were false positives (high: 21%), and 12 of its 14 P1 labels were false or overstated, so severity did not separate real bugs from noise. A pass saves ~15 s while triage load rises, so the floor stays high. Untested: medium at round 2, and two medium passes vs one high.

Because step 7 now ends the loop at the first P1-free round 3+, the medium step-down above only fires when `/peer-review` is invoked again on the same PR after new commits (the last-P1 record persists in `$GIT_DIR`).

```bash
GIT_DIR=$(git rev-parse --git-dir)
ROUNDS_FILE="$GIT_DIR/peer-review-rounds"
ESCALATE_FILE="$GIT_DIR/peer-review-escalate"
# Written by step 3 each round: how many P1s that round's triage found.
LAST_P1_FILE="$GIT_DIR/peer-review-last-p1"
NEXT_ROUND=$(( $(cat "$ROUNDS_FILE" 2>/dev/null || echo 0) + 1 ))
LAST_P1=$(cat "$LAST_P1_FILE" 2>/dev/null || echo unknown)

if [ -f "$ESCALATE_FILE" ]; then
  EFFORT=high   # forced by a prior round's new-finding-class escalation (step 3)
  rm -f "$ESCALATE_FILE"
elif [ "$NEXT_ROUND" -le 2 ]; then
  EFFORT=high   # floor: the first two rounds always reason hard
elif [ "$LAST_P1" = "0" ]; then
  EFFORT=medium # previous round found no P1 — the substantive defects are out
else
  EFFORT=high   # a P1 last round, or no record of one, so don't step down yet
fi

# Metrics ledger inputs. Part of this block so no reviewer path (Codex, Claude,
# inline or self-run fallbacks) can skip them: a missing start stamp leaves the
# round without a duration. Keep the first start stamp if a throttled retry
# re-dispatches the same round.
echo "$EFFORT" > "$GIT_DIR/peer-review-requested-effort"
[ -f "$GIT_DIR/peer-review-round-start" ] || date +%s > "$GIT_DIR/peer-review-round-start"
```

`unknown` (no `$LAST_P1_FILE` yet, e.g. a worktree with rounds from before this
signal existed) deliberately keeps the round at high — absence of a record is
not evidence of a clean round.

Pass the same `$EFFORT` to every reviewer agent this round. The block above also records it as the *requested* effort: a Claude reviewer treats effort as advisory and reports `default` as its effective effort, so the ledger keeps both (`requested_effort` vs `effort`) and a medium-vs-high comparison can group on what was asked for.

Run the whole block above, including its last two lines (requested effort and round-start stamp), before dispatching. If you run a review inline or without the Agent tool, you still run this block.

**First round on a branch: build a focus prompt before dispatching the reviewer.** A bare `codex review` reports its top-confidence findings, not an exhaustive sweep — each new diff re-rolls its attention, so on a cross-cutting change it peels one layer per round and a review that should converge in 1–2 rounds takes 5+. Before the first round:

1. **Enumerate the change's interaction matrix from the diff.** Which axes does it cut across? Typical axes: data types / value formats (enum, array, date, percent…), component or editor variants that share the behavior, permission/visibility states (unauthorized, masked, loading, read-only), and host contexts (inside buttons, tables, dashboards). A change that mirrors display state or adds a new affordance to existing values usually spans several.
2. **Self-check the predictable cells yourself, first** — especially the security-shaped ones: *does the new affordance respect value masking / authorization in every state?* Fix what you find before spending a review round discovering it.
3. **Persist the matrix as a focus prompt** so every `/loop` round reuses it:
   ```bash
   FOCUS_FILE="$GIT_DIR/peer-review-focus"
   MATRIX='verify copy-vs-display parity for every data type; check masked/unauthorized/loading/read-only states; check all editor variants and host contexts'
   if ! grep -Fqx "$MATRIX" "$FOCUS_FILE" 2>/dev/null; then
     printf '%s\n' "$MATRIX" >> "$FOCUS_FILE"
   fi
   ```
   (That's an example — write the actual axes you enumerated.) Like the rounds file, this persists across iterations and is never cleaned up per-round.

**Every round: ensure the focus prompt carries the invariant checklist before dispatch.** The matrix above is prepared only on a branch's first round; this check runs on every round so existing focus files also receive the checklist. Append it idempotently:
```bash
GIT_DIR=$(git rev-parse --git-dir)
FOCUS_FILE="$GIT_DIR/peer-review-focus"
touch "$FOCUS_FILE"
if ! grep -Fq 'Invariant check:' "$FOCUS_FILE"; then
  echo "Invariant check: classify each finding as an instance or an invariant (a rule every path reaching a side effect must obey). For an invariant, list every code path that reaches the side effect and flag any changed path that bypasses a single owner." >> "$FOCUS_FILE"
fi
if ! grep -Fq 'Customer impact check:' "$FOCUS_FILE"; then
  echo "Customer impact check: describe who is affected, the realistic trigger, how likely it is and what goes wrong. Separate proven behavior from assumptions. Reserve P1 for credible serious harm. A rare but demonstrated access violation or data loss can qualify without a customer report." >> "$FOCUS_FILE"
fi
```

For either reviewer, pass the **absolute worktree path**, scope `base:<branch>` or `uncommitted` from step 1, `$EFFORT` (`high` or `medium`), the complete contents of `$GIT_DIR/peer-review-focus` (including every `Decided … — do not re-report` line), and lens text plus label (`main` for a single call). When step 1 found hard constraints, pass them to every reviewer call, each lens included, as a separate `Hard constraints:` input. The agents put them ahead of everything else in the reviewer's prompt. They are advisory: Codex still runs with the access in `~/.codex/config.toml`, so a reviewer's `side_effects:` line naming a constrained action is a broken rule. Report it in step 6. Request "Also report anything else you find" alongside the focus. Each agent returns one fenced block with `status: ok | usage_limited | failed`, `reviewer: codex|claude <model> / <effort>`, `lens: <label>`, `log: <absolute path>`, and a normalized findings table (`sev | file:line | claim | suggested fix`), or `findings: none`.

**Gotcha:** both `--base <branch>` and `--uncommitted` are mutually exclusive with `[PROMPT]` (CLI exit 2); `codex-reviewer` handles that by stating the scope inside the prompt whenever focus text is present.

The reviewer agents own detach-and-poll until completion, so the orchestrator never waits on a raw process.

**Fallback — agent type unavailable.** Agent definitions load at session start, so a session older than `~/.claude/agents/codex-reviewer.md` (or one without the Agent tool) gets an unknown-type error. That is not a reviewer `failed`: read the selected agent file (`~/.claude/agents/codex-reviewer.md` or `claude-reviewer.md`) and run its procedure yourself — same command, same hard constraints at the head of the prompt, same detach-and-poll in bounded foreground calls under 100s, same output block — then continue as if the agent had returned it. A Codex session that runs the Claude reviewer through the Claude CLI must end up on the signed-in session: print mode prefers an `ANTHROPIC_API_KEY` in its environment, and a run that dies with "Invalid API key" (woodrow #2074, 2026-12-03) is relaunched as `env -u ANTHROPIC_API_KEY claude -p …`, not reported as blocked.

**Parallel lenses (`lenses=N`, or promoted automatically).** A single focus prompt spanning a dozen axes dilutes Codex's attention: one run peels one layer per round, and a review that should converge in 1–2 rounds takes 5+. When `lenses=N` was passed, **or** the matrix from the focus-prompt step spans 3+ axes, no `lenses=` was given and the diff isn't large (see below), dispatch N *concurrent* Agent calls with `subagent_type: "codex-reviewer"` in **one message** (default N=3 when promoted; clamp 2–4), one per lens slice, then triage the **union** in step 3. This still counts as one round — one lock, one triage, one apply pass, one commit, one increment of the rounds file, one TSV row (record the lens count in the reviewer-effort column, e.g. `high ×3`). It trades tokens for wall-clock rounds.

Slice the focus prompt into lenses that a single reviewer would each hold in mind at once. The four that recur on UI/data changes, in order of value:

1. **Permission and masking** — unauthorized/403, read-only, loading, masked or `disable*`-gated affordances; anything that could leak a hidden value.
2. **Interaction and markup** — nested interactive elements, event propagation to host containers, focus and hover ownership, keyboard reachability, portal boundaries.
3. **Data and formatting** — every data type / variant / status cell of the matrix, display-vs-copy parity, formatter edge cases (suffixes, rounding, empty, arrays).
4. **Tests and docs** — assertions on removed text, forbidden type casts, mutation-resistant guards, reference docs the diff made stale.

Fewer lenses than that: merge 4 into 3, then 2 into 1. Persist the slices to `$GIT_DIR/peer-review-lenses` (one lens prompt per line) alongside the focus file so every `/loop` round reuses the same partition. Give each agent the same worktree, scope, effort and full focus contents including all do-not-re-report lines, plus its own lens text and label `lens<N>`. Codex logs live at `$GIT_DIR/peer-review-<label>.log`; use each agent's returned `log:` path. Every lens prompt still states the diff scope ("the changes on this branch relative to the merge-base with origin/<base>") and ends with "Also report anything else you find" so nothing falls between the slices. Wait for all agents to return, then dedupe the union by `file:line + summary` before triage — two lenses will occasionally report the same finding.

When *not* to fan out: a diff confined to one file or one concern, a round that is only verifying the previous round's fixes (drop to 1 lens — the prior round's report tells you which slice to keep), a `low`-effort mop-up round, or a large diff (roughly 80+ files or 5k+ changed lines). Every lens re-sends the whole diff (110–160k tokens per request on a 142-file trunk), and the 1M tokens-per-minute quota is shared with every other Codex run, so 2+ concurrent lenses on a large diff throttle at once. Fold the slices into one focus prompt instead, or run them one after another. An explicit `lenses=N` still wins.

For either path, `failed` from **any** agent makes the whole round failed: release the lock (`rm -f "$LOCK"`). If Claude is unavailable, use the fallback in step 1.5; otherwise surface the agent's error text verbatim and stop. If some lenses succeed and one fails, do not triage a partial union or record a completed round.

`usage_limited` from any agent also prevents local triage or a completed-round record: release the lock. With the Claude reviewer, use the Codex fallback in step 1.5; with the Codex reviewer, use the GitHub fallback below. In `local` mode, a Codex usage limit stops the review without GitHub calls.

**`rate_limited` is transient: wait and retry, never stop on the first one.** A per-minute throttle (TPM/RPM, HTTP 429) clears on its own, and it is not a failed round and not a usage limit. Release the lock, then retry the *same* round (nothing is recorded, the rounds file is untouched) up to 3 times. Wait `retry_after` seconds when given, else 60s, 120s, 240s in bounded foreground sleeps under 100s each, or `ScheduleWakeup` when the loop is dynamic. Retry with a **single lens** even if the round was fanned out: N concurrent Codex runs multiply tokens per minute and are the usual trigger, and the quota is shared with every other Codex run on this account (parallel `/post-pr` sessions, other reviews), so a 429 often means "others are running". If the round was fanned out and only some lenses throttled, keep the lenses that returned `ok` and re-run only the throttled ones; a union is only triaged once every lens has returned `ok`. After 3 throttled attempts, treat it as `usage_limited` and follow the corresponding fallback above. Say in the round comment or report how many throttled retries it took.

**Exception — Codex usage limit / out of credits** (a `codex-reviewer` agent returns `usage_limited`; Codex path only): fall back to a GitHub-triggered review on the **other credential pool** from local Codex, so it doesn't hit the same limit:

| Local Codex auth | Fallback trigger | Bills |
|---|---|---|
| ChatGPT login (`jq -r .auth_mode ~/.codex/auth.json` → `chatgpt`, no `OPENAI_API_KEY`/`CODEX_API_KEY` in env) | `/codex-action-review` (`.github/workflows/codex-review.yml`) | the repo's `OPENAI_API_KEY` secret |
| API key (`auth_mode` → `apikey`, or a key in env) | `@codex review` | the ChatGPT/Codex plan |

Post it on the PR (`gh pr comment <PR> --body "<trigger>"`) without asking, then continue the workflow with [[babysit-pr]] until the review lands and its findings are addressed. Same-pool triggers fail the same way (e.g. `@codex review` on a ChatGPT-login machine replies "You have reached your Codex usage limits"). Say in the report that you switched and why. If the PR doesn't exist yet, stop and report instead.

**A declined finding only stands down on the GitHub path if the PR author replied to it.** The `codex-review.yml` workflow appends earlier review threads to Codex's prompt, but only threads the PR's author replied in; a reply from anyone else, such as Jake on a PR Claudio drafted, is ignored and the finding returns next round. Reply in-thread as before; when the PR author is not the account replying (check `gh pr view --json author`), the stand-down will not reach the GitHub reviewer (the workflow ignores the trigger comment's text, so a ledger written there does nothing). Expect repeats, dismiss each one as above, and say in the report that the workflow cannot see these replies.

Only when **all** agents return `ok` (regardless of finding count), record the round and both sides' model metadata. Read `REVIEWER_MODEL` and `REVIEWER_EFFORT` from their `reviewer:` lines, retaining the `codex`/`claude` identity with the model. For identical values across N lenses, record the model once and effort as `<effort> ×N`; if values differ, list each lens label with its model/effort in the corresponding columns of the same single row. Missing values are `unknown`.
```bash
GIT_DIR=$(git rev-parse --git-dir)
ROUNDS_FILE="$GIT_DIR/peer-review-rounds"
ROUND=$(( $(cat "$ROUNDS_FILE" 2>/dev/null || echo 0) + 1 ))
echo "$ROUND" > "$ROUNDS_FILE"

# Fill these from this round's agents' reviewer: lines, aggregating lenses above.
REVIEWER_MODEL="<reviewer identity and model>"
REVIEWER_EFFORT="<reviewer effort, with lens count when applicable>"
[ -n "$REVIEWER_MODEL" ] || REVIEWER_MODEL="unknown"
[ -n "$REVIEWER_EFFORT" ] || REVIEWER_EFFORT="unknown"

# Fill this from your own system context (for example, "Claude Sonnet 5").
REVIEWEE_MODEL="<orchestrating model>"
REVIEWEE_EFFORT="${CLAUDE_EFFORT:-default}"

printf '%s\t%s\t%s\t%s\t%s\n' \
  "$ROUND" "$REVIEWER_MODEL" "$REVIEWER_EFFORT" \
  "$REVIEWEE_MODEL" "$REVIEWEE_EFFORT" \
  >> "$GIT_DIR/peer-review-models.tsv"
```
The agents' `reviewer:` lines are the source of truth for the reviewer model/effort: Codex's values come from its transcript header, not the wrapper's model. Keep the returned `log:` paths for Codex and the returned block for Claude as this round's evidence. Do **not** attribute the orchestrating agent's model or launch effort to the reviewer, and do not infer reviewer settings from a config file after the run. If either value is absent, record `unknown` rather than guessing.

Both files are scoped to the worktree the same way the lock, are keyed to the current PR (step 0 clears them when the PR changes), and survive between iterations. The rounds file is the running total for step 8; the TSV is an append-only, one-row-per-completed-round ledger with columns `round`, `reviewer model`, `reviewer effort`, `reviewee model`, and `reviewee effort`.

### 2.6. UI hygiene pass (diffs that change UI)

When the diff touches `.tsx`, `.css` or `*.stories.*` and changes something visible, run [[ui-hygiene]] **once per PR**, in the first round, alongside the code reviewer: dispatch `subagent_type: "ui-hygiene"` in the same message (see that skill for where to render the surface and how to measure it). Code reviewers read diffs and cannot see that one row of a menu renders in a different font (woodrow #2067).

- Its findings join step 3's triage table as questions. Each needs an answer: **purposeful** with a source (spec, named design-system variant, the user's words), recorded as a `Decided … — do not re-report` line, or **oversight**, which is an `apply` row. No source means oversight.
- Surfaces it lists as `not measured` are reported as not checked in step 6 and in the step-8 comment. They never count as clean.
- Give it a deadline and a Storybook port, and if it overruns, recover it as [[ui-hygiene]] step 3 says (a stuck tool call does not receive SendMessage).
- Run it again in a later round only when that round's fixes changed a surface it flagged. Record it in the step-8 comment as `ui-hygiene: N surfaces measured, M findings, K not measured`.
- Skip it when the marker `$GIT_DIR/peer-review-ui-hygiene` already names this PR, and write the PR number there after the pass, so a `/loop` does not repeat it. `local` mode runs it the same way against a local dev server or Storybook.

### 3. Triage findings — DO NOT edit yet

Findings arrive as the agents' normalized tables (the deduped union across lenses). Read every row, and read the returned `log:` file when a finding's claim is terse or ambiguous, then build a working list — one row per finding:

| # | severity | file:line | summary | action | reason |
|---|---|---|---|---|---|
| 1 | P1 | src/foo.ts:42 | null deref on `user.email` | apply | mechanical, clear fix |
| 2 | P2 | src/bar.ts:88 | rename `tmp` → `pendingUpload` | apply | naming nit, low risk |
| 3 | P1 | src/auth.ts:120 | session token TTL too long | **skip** | policy/security judgment — surface to user |
| 4 | nit | src/x.ts:5 | could use `?.` | **skip** | nitpick, not worth churn |
| 5 | P2 | docs/api.md:30 | stale example | apply | doc fix |

**Prioritize by customer impact before choosing a fix.** Compare the likely harm with the cost and regression risk of changing the code. For a speculative timing edge, name the missing evidence and skip speculative redesigns. To raise severity, cite new evidence from the code, tests or observed behavior that makes the trigger credible and shows the impact. Keep the original rating visible. Use the triaged severity for gates and retain the evidence requirements below for unresolved P1/P2 findings.

**Example (Jake, 2026-12-21, API #1943).** A reviewer raised a P3 about a file moving to a restricted project during batch verification. The coordinator proposed P1 based on the possible permissions impact. Jake declined the follow-up because the timing seemed unlikely to affect a customer. Leave this case closed unless new evidence shows a realistic path to an unauthorized write. A stronger label alone does not reopen it.

**Decision rules:**

| Situation | Action |
|---|---|
| Bug, null-safety, or correctness fix with a clear mechanical change | **apply** |
| Naming, formatting, or local refactor with clear intent and small blast radius | **apply** |
| Doc/comment fix that matches the code | **apply** |
| Suggestion requires architectural/security/policy judgment, or spans multiple files in non-obvious ways | **skip** — surface to user at end |
| Nit (style preference, ultra-minor) | **skip** by default; apply only if a cluster of nits exists in one file (batch cheap fixes) |
| Codex is wrong (you can verify by reading the file) | **skip**, note why |
| Finding is already fixed in the working tree (Codex reviewed a stale snapshot) | **skip**, note |

**Classify instance vs invariant before applying.** For each row, decide whether it is an instance (one defect at one place; the rules above apply) or an invariant (a rule that must hold on every path reaching a side effect). For an invariant row, **before fixing, list every code path that reaches this side effect. If more than one, propose a single owner**, and apply the owner-plus-enforcement fix (convention: `${AI_TOOLS_HOME:-$HOME/.ai-tools}/instructions/development/shared.md`, *Invariants*; examples: `~/.claude/skills/peer-review/templates/invariants/`) instead of patching only the reported site. Two rounds reporting different sites of one side effect make it an invariant. Picking an owner that needs an architectural decision beyond the branch's scope is **skip** (unresolved), surfaced to the user. This changes the fix, not the finding format, reviewer routing or round limits.

**Two kinds of skip, and only one blocks the push.** A skip is **dismissed** only when you have cited evidence against the finding. That means one of four things: the file on disk contradicts Codex, the finding is already fixed, the user or spec has already decided that exact point (quote where), or it repeats a finding you already declined with a reason (quote that reply). Every other skipped P1/P2 is **unresolved**, including one that "needs a policy call", is a judgment you're unsure of, or is marked "probably fine". Dismissed findings don't gate step 8, but each one's evidence goes in the step 6 report and in the PR comment. When in doubt, it's unresolved.

**Declined findings stand down too.** A finding you decline with a reason (a won't-do: out of scope, a product decision, or evidence against it) is settled for the rest of this PR. In the same round, append `Declined — do not re-report: <concern in a few words, and the reason>` to the focus file and reply in the finding's own review thread with a one-line decline reason (reply first, then resolve). Keep the list for the whole PR: a later finding that restates a declined concern, even on a different line or with a new example, is **dismissed** (resolve its thread with `Repeat of the declined finding above.`, write no new explanation, and do not count it as unresolved). It is a new finding only when it shows the declined concern is materially worse than you judged: a newly established path or evidence of greater harm. Do not re-declare a point you already declined; a round whose only findings are declined repeats is clean and does not trigger another round.

**Carry settled points into later rounds.** When the user decides a finding (accepts a limitation, picks an option), append it to the focus file as `Decided by the owner — do not re-report: <one-line decision and its scope>`. Do the same, in the same round, for every finding you **dismiss by citing the spec or an approved plan** — write `Decided in the plan — do not re-report: <one-line decision and its scope>`. Codex doesn't remember earlier rounds, so a point dismissed only in the step-6 report comes back next round (seen on api #1452: four plan-decided dismissals all returned in round 2). Every later round's prompt then carries these lines, and Codex stops re-raising them. A new finding that is another instance of a decided point, inside the decision's stated scope, is **dismissed** (quote the decision). If it goes beyond that scope, it is **unresolved**. Example: after "ship the trace flush as a best-effort fixed wait", a later round's "the forced-exit deadline can skip the flush" is the same accepted limit, so it is dismissed.

Treat Codex's confidence as a hint, not gospel. Read the actual file before applying anything — Codex sometimes hallucinates line numbers, variable names, or "current behavior" that's already different from what's on disk. Compare current `git rev-parse HEAD` against the `head=` value you recorded in the lock file when you claimed it (step 0) — if it moved, someone else committed while the review ran; some findings are likely already fixed under the "already fixed" rule above, so re-check every finding against the live file, not just the ones that look suspicious.

**Escalation check (skip on round 1 — nothing to compare against yet).** A quiet P1 column is evidence the substantive defects are out, not proof — the effort step-down (step 2) reads it as a signal that this round is mostly follow-ons, and that reading can be wrong. Compare this round's findings against every prior round's step-6 report earlier in this session: if any finding here is a **genuinely new class** — a different subsystem or defect category the earlier round(s) plausibly should have caught but didn't — and this round ran at medium effort, force the *next* round back to high:

```bash
touch "$GIT_DIR/peer-review-escalate"
```

A follow-on or knock-on bug exposed by *this session's own fix* to an earlier finding does not count as new ground — only something that looks like it was already sitting undetected in the diff triggers this. Don't touch the flag for a round that already ran at high; there's nowhere higher to escalate to.

**Record this round's P1 count**, which step 2 reads to pick the next round's effort. Write it from the triage table you just built — the count of rows you classified P1, whether you applied or skipped them, not the count Codex's own prose claimed:

```bash
echo "<number of P1 rows in this round's triage>" > "$GIT_DIR/peer-review-last-p1"
```

Write it on every completed round, including a round that found nothing (`0`). Skipping it leaves the previous round's number in place and picks the next effort off stale evidence.

**Append the round to the metrics ledger** (`~/.claude/state/review-metrics.jsonl`) from the same triage table. The helper reads the round number, start stamp, reviewer model/effort and lens count from `$GIT_DIR`, so you only pass the counts: P1/P2/P3 rows Codex reported, how many you applied vs dismissed, and how many throttled retries this round took (step 2's `rate_limited` handling):

```bash
~/.ai-tools/bin/review-metrics round --p1 <n> --p2 <n> --p3 <n> --applied <n> --dismissed <n> --throttled <n>
```

Run it on every completed round, including a clean one (all zeros). It is append-only and cheap; a failure to write must never fail the round, so ignore a nonzero exit. `~/.ai-tools/bin/review-metrics summary` reads it back (rounds/PR, round duration, findings by round number).

### 4. Apply the fixes

Apply every `apply` row from the working list, in file order (one file at a time, multiple edits per file batched). After each file, re-read it to confirm the edit landed cleanly. If an edit fails because the surrounding code doesn't match Codex's description, downgrade that row to `skip` and continue — don't force it.

**Parallel apply for a wide round.** When the `apply` rows partition into groups touching **disjoint files** (typical after a multi-lens round: row components, an editor, an API type, a doc), dispatch each group via Agent with `subagent_type: "implementer"` in a single message so they run concurrently. Pass the worktree path, `mode: direct`, **"do not commit"** (step 5 owns the single commit), the group's owned files (source + its test), and its triage rows as a self-contained task; keep the triage table as the contract each one reports against. Rules that make this safe:

- A group owns every file it edits **and** the test file that covers it — mutation-checking a new test rewrites the source, so the source and its test must sit in the same group.
- Two groups never share a file. If two findings touch one file, they are one group.
- The orchestrator (you) does not edit while agents run; you re-read each touched file when they report, then run typecheck/lint/tests once over the union before step 5.
- Skip the fan-out for ≤3 applies or when most findings land in one file — a subagent handoff costs more than the edits.

**Do not** add comments referencing Codex, the review, or the finding number ("// per Codex review", "// addresses P1 #3"). The fix should be indistinguishable from any other commit; CLAUDE.md's no-noise-comments rule applies.

### 5. Commit (only if you applied fixes)

If at least one fix landed, commit. Follow the repo's commit conventions — check `CLAUDE.md` / `AGENTS.md` / recent `git log` first. Many repos require a ticket-ID suffix; reuse the ID from the branch name or the most recent commit on this branch.

```bash
git add -A && git commit -m "<short message following repo convention>"
```

Suggested message shape: `Address peer review feedback (CON-1234)` or similar, but defer to repo style.

If zero fixes were applied, do not create an empty commit.

Release the round lock now (`rm -f "$LOCK"`) — the round is committed or concluded, so the next invocation (this session's `/loop` re-entry or another session entirely) is clear to start.

### 6. Report

Always end with a short summary, even if no fixes landed:

```
Peer review summary
- Round: 3 (cumulative for this PR)
- Findings: 5 total (2 P1, 2 P2, 1 nit)
- Applied: 3 (src/foo.ts:42, src/bar.ts:88, docs/api.md:30)
- Skipped: 2
  - src/auth.ts:120 (P1, session TTL) — needs policy decision: <one-line summary>
  - src/x.ts:5 (nit) — too minor
- Committed: yes, <sha>
```

Surface skipped P1/P2 items as a bulleted list with one-line context each, each marked **unresolved** or **dismissed** with its evidence (step 3). Unresolved ones gate step 8 below.

### 7. Decide whether to continue (only under `/loop`)

If invoked under `/loop`:

| State | Next |
|---|---|
| Round ≥3 just completed AND its step-3 P1 count is 0 AND no unresolved P1/P2 findings remain | omit `ScheduleWakeup` — stop after the first P1-free round, even if P2/P3 fixes were applied this round (they go unverified by a further pass); exit `/loop`, proceed to step 8. Rounds 1–2 always follow the rows below |
| Applied ≥1 fix this iteration | `ScheduleWakeup(60s)` — re-run review to confirm convergence or catch second-order issues |
| Zero fixes this iteration AND zero P1/P2 findings | omit `ScheduleWakeup` — clean, exit `/loop`, proceed to step 8 |
| Zero fixes this iteration AND only dismissed P1/P2 findings (step 3) | omit `ScheduleWakeup` — clean, exit `/loop`, proceed to step 8 |
| Zero fixes this iteration AND unresolved P1/P2 findings remain | omit `ScheduleWakeup` — the remaining work needs the user; exit `/loop`, **do not** proceed to step 8 |
| Three consecutive iterations with no progress (same findings keep coming back) | omit `ScheduleWakeup`, escalate to user — Codex disagrees with itself or you're misreading it; **do not** proceed to step 8 |
| Hit the 5-iteration hard ceiling | exit `/loop`; proceed to step 8 only if no unresolved P1/P2 findings remain, otherwise escalate to user |

State the phase in `ScheduleWakeup.reason`, e.g. `"re-running codex review to verify 3 fixes converged"`.

If not invoked under `/loop`, step 6's report is the end of this single pass — proceed straight to step 8 (same gating: only if no unresolved P1/P2 findings remain).

### 8. Push and notify the PR (skipped entirely in `local` mode)

Runs once, at the point this session actually ends — a standalone pass finishing step 6, or `/loop` exiting via step 7. Never runs mid-loop, and never runs at all if `local` was passed in step 1.

**Guards — skip this step (report why, stop) if any of these hold:**
- Unresolved P1/P2 findings remain from step 3/6. Those need the user's judgment before this branch goes near reviewers.
- The current branch is the repo's default branch (the one detected in step 1). Never auto-push `main`/`master`.

Otherwise:

1. Push:
   ```bash
   BRANCH=$(git branch --show-current)
   if git rev-parse --abbrev-ref --symbolic-full-name @{u} >/dev/null 2>&1; then
     git push
   else
     git push -u origin "$BRANCH"
   fi
   ```
   If the push is rejected (diverged, no permissions, etc.), surface the error verbatim and stop. Don't force-push; don't proceed to the PR comment — nothing landed remotely, so there's nothing to notify.

2. Check whether a PR exists for this branch:
   ```bash
   PR_NUM=$(gh pr view --json number -q .number 2>/dev/null)
   ```
   Empty/error → no PR yet. Report that the push succeeded and stop; there's nothing to notify (per the user's "if it exists"). This isn't a permanent skip, though — if a PR for this branch gets opened later in the *same session* (e.g. the user follows up with "now open a PR"), post the comment at that point. The round already happened before that push; the PR simply didn't exist yet when step 8 first ran.

3. Gather what to report:
   ```bash
   ROUNDS=$(cat "$GIT_DIR/peer-review-rounds" 2>/dev/null || echo 0)
   ```
   Read `$GIT_DIR/peer-review-models.tsv` and build the two role summaries from its per-round rows:
   - **Reviewer:** selected reviewer (Claude or Codex), model and reasoning effort captured from each review invocation.
   - **Reviewee / triage:** orchestrating model + effort captured when that round was run.
   - If every recorded round used the same settings for a role, show that model/effort once. If settings changed, list each distinct model/effort pair with its round number(s) or count in the same table cell.
   - If `ROUNDS` is larger than the number of ledger rows (expected on a worktree with rounds from before this metadata existed), explicitly include `unknown for N earlier round(s)`. Never backfill old rounds with today's settings.

4. Post one comment (a fresh comment each time this step runs — not an edit-in-place). The body is three parts, in this order: the round-count line, a two-column model table with the reviewer and reviewee side by side, then a short prose **summary** — the same substance you'd give the user directly in chat, not the raw step-6 table. Reference the specific fix(es) (file:line or a one-line description of the bug) and the commit SHA(s); if a round found nothing, say so plainly ("No issues found."). If step 8 runs after multiple `/loop` rounds, the summary covers the cumulative set of fixes across *all* rounds since the last push/notify, not just the final one — synthesize from every round's step-6 report you generated this session, not only the last.

   Use the actual reviewer command and name in the comment; the example below is for Codex rounds. For Claude rounds, write `claude-reviewer` and Claude's recorded model/effort. If both reviewers have run on this PR, report their rounds separately.

   ```bash
   gh pr comment "$PR_NUM" --body "$(cat <<EOF
Local peer review: $ROUNDS round(s) of \`codex review\` completed before this push.

| Reviewer | Reviewee / triage |
| --- | --- |
| Codex \`<reviewer model>\` · <reviewer effort> effort | <reviewee model> · <reviewee effort> effort |

<summary>
EOF
)"
   ```

   Example:
   ```
   Local peer review: 1 round of `codex review` completed before this push.

   | Reviewer | Reviewee / triage |
   | --- | --- |
   | Codex `<recorded Sol model>` · high effort | Claude Sonnet 5 · high effort |

   Found one real bug: `groupKey` used `??`, which only falls back on null/undefined — so items with `label: ""` (rather than `null`) all collapsed into a single group and got hidden as spurious duplicates of one another. Fixed by falling back with `||` instead, added a regression test for the empty-string case, and re-ran the full suite clean (committed as `abc1234de`).
   ```

The round counter (`$GIT_DIR/peer-review-rounds`) is cumulative for the life of this PR and this step never resets it; only step 0 does, when the PR number changes. If the PR gets more local review rounds later (new commits, another `/peer-review` pass, another push), the next comment reports the new running total — reviewers see the full history of local review on this PR, not just the latest session.

## Anti-loop safeguards

- **Hard ceiling.** Five iterations max under `/loop`. Even if Codex still has findings, stop, report, and skip step 8 if P1/P2 findings remain.
- **Repeated finding.** If the *same* `file:line + summary` finding appears for 3 iterations after you've "fixed" it, stop touching it — your fix isn't what Codex wants. Surface to user.
- **Cost guard.** Each `codex review` invocation is non-trivial. If the diff hasn't changed since the last review (`git diff $BASE...HEAD` digest matches), don't re-run — exit immediately.
- **Round lock.** Never launch `codex review` while another round's lock (step 0) is held — wait it out instead of reviewing a moving target. Waiting on the lock doesn't count toward the hard ceiling or the no-progress escalation above; it's not an iteration, it's a pause before one.

## Common mistakes

- **Running bare generic rounds on a cross-cutting change** — without a focus prompt, Codex surfaces one layer per round and burns the loop ceiling on findings that were predictable cells of the change's interaction matrix (data type × variant × permission state). Enumerate the matrix, self-check the security-shaped cells, and seed every round with the focus prompt (step 2).
- **One giant focus prompt on a 3+-axis matrix** — a single reviewer holding a dozen axes still peels one layer per round. Fan out with `lenses=N` (step 2) so each slice gets undivided attention; the cost is tokens, the saving is rounds.
- **Fanning out lenses on a verification round** — the round after a fix pass only needs the slice the fixes touched. Multi-lens there is pure cost.
- **Parallel apply agents sharing a file** — two agents editing one source (or one editing the source while another mutation-checks its test) clobber each other. Partition by file, source and test together (step 4).
- **Auto-applying every finding** — Codex's job is to be thorough; yours is to be selective. Skipping is fine and often correct.
- **Editing during step 3** — step 3 is planning only. Edits in step 4. Otherwise you'll forget which findings were applied vs. skipped when you write the summary.
- **Trusting Codex's line numbers blindly** — read the file first. Codex reviews diffs and can be off by a few lines or refer to code that was moved/deleted.
- **Adding "// per Codex" comments** — noise; the commit message captures the why, the code shouldn't.
- **Creating empty commits** — if no fixes applied, don't commit. Just report and exit.
- **Running on `main` without `--uncommitted`** — `codex review` with no scope on `main` will fail or review against itself. Always pick a scope in step 1.
- **Letting step 8 push the default branch** — check against the branch detected in step 1, every time; never assume.
- **Pushing (or notifying) with unresolved P1/P2 findings still outstanding** — step 8's first guard exists specifically to stop this. Skipped-but-unresolved findings need a human's eyes before reviewers get told "this is clean."
- **Notifying a PR that doesn't exist** — `gh pr view` returning empty means there's genuinely nothing to notify yet; that's not an error, just report the push and stop. But don't forget about it permanently — if a PR opens later in the same session, go back and post the comment then.
- **Posting the round-count line with no substance** — the comment must include a prose summary of what was actually found/fixed (or "No issues found"), not just the round/model/effort line. A bare round-count line makes reviewers ask "okay, but what did it find?"
- **Calling the orchestrator the reviewer** — the selected reviewer agent supplies the review; the Claude/Codex agent driving the skill is the reviewee and triage/apply side. Capture both independently and show them side by side; the Codex wrapper's model is not the Codex review model.
- **Reading reviewer settings from `config.toml` after the run** — that can miss project, profile, managed, or CLI overrides. Use that round's agents' `reviewer:` lines instead; absent values stay `unknown`.
- **Resetting the round counter** — it's cumulative per PR on purpose. Don't zero `$GIT_DIR/peer-review-rounds` after a successful notify; step 0's PR-change guard is the only place it resets.
- **Reusing a worktree's review state for a new PR** — an earlier PR's round count and focus prompt carry into the next PR's comment and review unless step 0's PR-key guard clears them (seen on api #1461 and #1476: a 1-round PR reported "6 rounds").
- **Forgetting `local` when the user wants the old no-push, no-`gh` behavior** — default mode now pushes and comments; `local` is the opt-out, not the other way around.
- **Skipping the summary** — even on a clean review, report it. The user invoked the skill expecting output.
- **Starting a review without checking the lock** — a round in flight elsewhere means your review's findings go stale mid-run. Check step 0 first, every iteration.
- **Leaving the lock held on exit** — an orphaned lock blocks every future round in this worktree until it ages out (40min). Release it on every path out of an iteration, not just the happy one.

## Why this exists

Codex's GitHub bot review on a PR is the same engine as `codex review` locally. Running it pre-push collapses the feedback loop from "push → wait for bot → babysit-pr → push fixes → wait again" to "review locally → apply → push once." Pushing and notifying automatically (default mode) closes the loop further: human reviewers see up front how many local Codex rounds already ran, which Codex model/effort reviewed them, and which orchestrator model/effort triaged the findings. They can then calibrate how much of their own scrutiny to spend re-checking mechanical stuff Codex already caught. `local` mode keeps the original zero-side-effects behavior for cases where auto-pushing isn't wanted.

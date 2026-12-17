# ai-tools

Personal AI coding tools repo for jake — Claude Code and Cursor skills, hooks, commands, and automations.

Canonical URL: https://github.com/jnelken/ai-tools

## Deploy model (important — read before editing anything under `~/.claude`)

**Which checkout am I in?** Run `pwd`. If it is `~/.ai-tools`, you are in the **deploy
clone — do not edit or commit here**; a `pre-commit` hook will refuse the commit, and while
this clone is dirty `install.sh` silently skips updating this machine. Move the edit to the
dev checkout — wherever this repo is cloned for editing (`~/code/ai-tools` on Jake's Mac;
the deploy guard's refusal message names the resolved path) — and push. Everything below
describes that dev checkout.

The `ai-tools-deploy-guard` hook now enforces this for Claude's file tools (Edit/Write/MultiEdit/NotebookEdit); Codex and other subprocesses must also target `~/code/ai-tools` (e.g. `codex exec -C ~/code/ai-tools`), never the deploy clone.

`~/.ai-tools` is read-only on purpose at the filesystem level. `EACCES` / permission denied there, including through installed symlinks, means the edit belongs in `~/code/ai-tools`. Updates go through `bin/ai-tools-clone-lock run -- <command>`, which re-locks on exit. **To pull a push into the deploy clone, run `~/.ai-tools/bin/ai-tools-clone-lock run -- git -C ~/.ai-tools pull --ff-only`** (or `~/.ai-tools/install.sh`); a bare `git pull` there fails with `Permission denied` and the fix is never `chmod`; `.git/` and existing gitignored runtime files remain writable. For emergency repair: `~/.ai-tools/bin/ai-tools-clone-lock unlock`, repair, then `~/.ai-tools/bin/ai-tools-clone-lock lock`; use `~/.ai-tools/bin/ai-tools-clone-lock status` to check. `rm -rf ~/.ai-tools` needs `unlock` first. The helper honors `AI_TOOLS_HOME`; `install.sh --dev` keeps the dev checkout writable.

**The dev checkout is dev-only.** `~/.claude/*` is symlinked from a separate deploy clone at `~/.ai-tools`, which tracks `origin/main` and is managed entirely by `install.sh` — never hand-edited. Concretely:

- `git push` to `main` from this checkout **is** the deploy step — it doesn't reach any machine until something updates `~/.ai-tools` from origin.
- **Every edit to this repo ends with commit, push, then `./install.sh` from this checkout** (or `~/.ai-tools/install.sh`). That runs the hosted install: it fast-forwards the deploy clone at `~/.ai-tools` from origin and re-links `~/.claude`, so this machine runs the change now. Don't wait for the next session's `ai-tools-sync` SessionStart hook to do it. Verify with `git -C ~/.ai-tools rev-parse --short HEAD` matching your pushed commit.
- Editing through `~/.claude/...` instead of the dev checkout targets the *deployed copy* and fails with permission denied while it's locked. The fix is always: edit here, commit, push. Edits left after an emergency unlock still trigger the dirty-clone checks.

See `README.md`'s Install / Dev workflow sections for the full mechanics (`install.sh --dev` to test an unpushed change, invocation modes, env vars).

## Skills sync rule (standing)

**All skills must be written or edited in this repo under `skills/<name>/`, then committed and pushed.** They are installed by symlink (`~/.ai-tools/install.sh` → `~/.claude/skills/<name>`, sourced from the deploy clone — see Deploy model above). Do not leave a skill only in a one-off project, Cursor cloud workspace, or unpushed branch — copy/update it here before considering the work done.

When authoring a skill elsewhere first (spike, cloud agent, another repo):

1. Copy the skill directory into `skills/<name>/` here (self-contained: `SKILL.md` + any `scripts/`, `reference(s)/`, `templates/`, assets).
2. Add a row to the skills table in `README.md`.
3. Commit and push to `main`.
4. On each machine: run `~/.ai-tools/install.sh` (or wait for the next session's `ai-tools-sync` hook) to pull the push into the deploy clone.

## Automations are a skill plus a schedule (standing)

New automations are skills first: the procedure lives in `skills/<name>/` (with its own `scripts/`), runs
on demand as `/<name>`, and declares its tool allowlist in `allowed-tools`. The automation stores only the
schedule and the skill name, run through `bin/skill-automation`. See "Skill-backed automations" in
`automations/README.md`. Do not add a bespoke `run.sh` that embeds a prompt. A deterministic job with no
model is not a skill: keep its script in `automations/<name>/` and run it through `bin/script-automation`.

**Don't run `automations/*/tests` on native Windows.** They are POSIX-only and the automations are off there; see "Running the tests (POSIX only)" in `automations/README.md`. Only `test_punchin.py` applies on Windows.

## ADRs are required for devx systems (standing)

**Any custom system that affects the long-term usage or scalability of Jake's devx setup gets an ADR in `adr/`, in the same change that builds it.** "Devx setup" covers this repo and `~/dotfiles`; dotfiles decisions are recorded here too. The test: a new or changed format, storage location, cross-tool convention, hook/skill architecture, or migration that later sessions, other machines or other coding tools will depend on. A bug fix, a prose edit or a single-skill tweak doesn't qualify.

Follow the existing records: `adr/NNNN-short-title.md` with `- **Status:**` and `- **Decision date:**` lines, then Context, Decision, Alternatives considered, Consequences and References. Add the row to `adr/README.md`. A later change that reverses or reshapes a decision updates that ADR's status, or supersedes it with a new one.

## Agent permissions

Agents may **commit and push** in this repo without asking first. This is a deliberate standing exception to the default "commit or push only when the user asks" rule. Keep commits small and descriptive; push to `main` is fine.

**Whenever changes are visible in the diff at the end of a task in this repo, commit and push them proactively — don't wait to be asked.** This is important because I work across multiple laptops and rely on this repo (skills, hooks, commands) staying continuously in sync between them; an uncommitted or unpushed change here doesn't propagate. The same rule covers every `jnelken`-owned repo (see the Git section of `instructions/development/personal.md`). Concentro repos (woodrow, api, folio-platform) keep the normal explicit-commit-only policy.

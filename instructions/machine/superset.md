## Superset Workspaces (sswt)

Read `~/.claude/instructions/superset-workspaces.md` before creating, renaming or reasoning about a workspace. Hard rules:

- **Never build a feature in a root checkout** (`/Users/jake/code/woodrow`, `/Users/jake/code/api`) — create a sswt first. Exception: a repo whose own `CLAUDE.md` says to work in its root checkout (folio-platform's batch-branch flow).
- **Never switch branches in a worktree.** In a sswt, new work stays on its branch; a new branch means a new sswt.
- **Use the local `superset` CLI**, not host-scoped `mcp__superset__*` tools — the relay never connects on this machine.
- **Close scratch terminals with `superset panes close`**, not only `superset terminals close`. Closing just the terminal leaves its pane in the desktop layout as a dead "session ended" tab. (Jake, 2026-12-16: two throwaway `cat -v` test terminals left dead tabs that looked like lost sessions.)
- **Title** is `#<pr> <CON-ID or DEVX-ID> <short-slug>`; add the PR number as soon as the PR opens.

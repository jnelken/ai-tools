"""Cards for plain git worktrees that no Superset workspace owns.

Some repos (folio-platform) have no sswts by convention: their only workspace is the root
checkout on main, which the board skips, and the work lives in a plain `git worktree`. For
each root checkout on this Mac, every worktree of that repo on a named non-default branch
that isn't already a workspace gets a card. Focus opens the root workspace; tabs attach by
cwd: a live tab whose session transcript last ran inside the worktree belongs to it.
"""
import json
import os
import re
import uuid

import collect as C

NAMESPACE = uuid.UUID("5b0a7f3e-2c1d-4e8a-9f60-3d7c1b2a9e41")  # fixed: card ids stay stable across runs


def real(path):
    try:
        return os.path.realpath(path)
    except (OSError, TypeError):
        return path


def inside(path, root):
    path, root = real(path), real(root)
    return bool(path and root) and (path == root or path.startswith(root.rstrip(os.sep) + os.sep))


def parse_porcelain(text):
    """[{path, branch, detached, bare, prunable}] from `git worktree list --porcelain`."""
    out = []
    for block in (text or "").strip().split("\n\n"):
        f = {}
        for line in block.splitlines():
            k, _, v = line.partition(" ")
            f[k] = v
        if "worktree" not in f:
            continue
        branch = f.get("branch", "")
        out.append({"path": f["worktree"], "branch": branch[len("refs/heads/"):] if branch.startswith("refs/heads/") else branch,
                    "detached": "detached" in f, "bare": "bare" in f, "prunable": "prunable" in f})
    return out


def plain_worktrees(root, owned):
    """This repo's worktrees on a named non-default branch that no workspace owns (`owned`:
    realpaths of every workspace checkout on the host, the root's included)."""
    rc, out, _ = C.run(["git", "-C", root, "worktree", "list", "--porcelain"], timeout=10)
    if rc != 0:
        return []
    return [w for w in parse_porcelain(out)
            if not (w["bare"] or w["prunable"] or w["detached"]) and w["branch"]
            and w["branch"] not in C.ROOT_BRANCHES and real(w["path"]) not in owned and os.path.isdir(w["path"])]


AGENT_KINDS = [  # (type of agent worktree, path pattern); the first match wins
    ("subagent", re.compile(r"/\.claude/worktrees/")),
    ("job", re.compile(r"/\.claude/jobs/[^/]+/tmp/")),
    ("scratch", re.compile(r"/scratchpad/|^/(private/)?tmp/")),
]


def agent_kind(path):
    """'subagent' (.claude/worktrees), 'job' (.claude/jobs/*/tmp) or 'scratch' (a scratchpad or
    /tmp) for a short-lived agent worktree, else None."""
    for p in (path or "", real(path) or ""):
        for kind, rx in AGENT_KINDS:
            if rx.search(p + "/"):
                return kind
    return None


def agent_path(path):
    """A short-lived agent worktree: Claude's subagent worktrees, a job's tmp, a scratchpad or /tmp."""
    return agent_kind(path) is not None


def hidden_by_default(card):
    """An agent worktree card stays off the board unless 'Show agent worktrees' is on, except
    when it needs Jake or has a live tab. A session card is a live tab by construction."""
    return (bool(card.get("agent_worktree")) and card.get("kind") != "session" and not card.get("needs_jake")
            and not (card.get("terminals") or card.get("ws_terminals")))


def card_id(root_ws_id, path):
    return str(uuid.uuid5(NAMESPACE, f"{root_ws_id}\0{real(path)}"))


def session_cwd(path):
    """The last working directory a session transcript recorded: Claude entries carry `cwd`
    (it follows the session's cd), Codex rollouts carry it in session_meta/turn_context."""
    try:
        entries, _ = C.tail_entries(path)
    except (OSError, TypeError):
        return None
    for e in reversed(entries):
        if not isinstance(e, dict):
            continue
        payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        cwd = e.get("cwd") or payload.get("cwd")
        if cwd:
            return cwd
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = json.loads(f.readline() or "{}")
        return (first.get("payload") or {}).get("cwd") or first.get("cwd")
    except (OSError, ValueError, AttributeError):
        return None


def live_cwds(terms, binds):
    """terminal id -> cwd, for live tabs (in the host snapshot, binding not ended)."""
    out = {}
    for t in terms:
        b = binds.get(t["id"]) or {}
        if b.get("path") and not b.get("ended"):
            cwd = session_cwd(b["path"])
            if cwd:
                out[t["id"]] = cwd
    return out


def cards_for(host, data, roots, owned, all_terms, binds, base):
    """Skeleton cards for the plain worktrees of each root checkout (local host only).
    roots: [(root workspace, project)]; base(ws, proj, branch, path) -> the shared card fields."""
    if not host.local:
        return []
    cwds = live_cwds(all_terms, binds)
    cards, seen = [], set()
    for ws, proj in roots:
        root = ws.get("worktreePath") or proj.get("path")
        if not root or real(root) in seen:
            continue
        seen.add(real(root))
        for w in plain_worktrees(root, owned):
            terms = [t for t in all_terms if inside(cwds.get(t["id"]), w["path"])]
            card = base(ws, proj, w["branch"], w["path"])
            ats = [(binds.get(t["id"]) or {}).get("at", 0) / 1000 for t in terms]
            card.update(id=card_id(ws["id"], w["path"]), workspace_id=ws["id"], kind="git_worktree", name=w["branch"], agent_worktree=agent_path(w["path"]), agent_wt_kind=agent_kind(w["path"]),
                        terminals=terms, last_activity=max(ats + [index_mtime(w["path"])]))
            cards.append(card)
    return cards


def index_mtime(path):
    rc, gd, _ = C.run(["git", "-C", path, "rev-parse", "--absolute-git-dir"], timeout=5)
    try:
        return os.path.getmtime(os.path.join(gd.strip(), "index")) if rc == 0 else 0
    except OSError:
        return 0

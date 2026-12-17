"""One card per live agent terminal; work items without sessions retain a worktree card."""
import glob
from contextlib import closing
import json
import os
import sqlite3

import attribute as A
import collect as C
import stages as S
import worktrees as W


def bindings():
    """Latest terminal binding across orgs, excluding ended/disposed terminal sessions."""
    out = {}
    for db in glob.glob(os.path.join(C.HOME, ".superset", "host", "*", "host.db")):
        try:
            with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
                rows = conn.execute("select b.terminal_id, b.workspace_id, b.transcript_path, b.agent_session_id, "
                                    "b.last_event_type, b.ended_at, b.last_event_at, t.ended_at, t.dispose_requested_at "
                                    "from terminal_agent_bindings b left join terminal_sessions t on t.id=b.terminal_id").fetchall()
        except sqlite3.Error:
            continue
        for term, ws, path, sid, event, ended, at, terminal_end, disposing in rows:
            if term not in out or (at or 0) > out[term]["at"]:
                out[term] = {"workspace": ws, "path": path, "session": sid, "event": event,
                             "ended": ended or terminal_end or disposing, "at": at or 0}
    return out


def registry():
    """Live Claude session metadata, keyed by exact session id (never by terminal title)."""
    out = {}
    for path in glob.glob(os.path.join(C.HOME, ".claude", "sessions", "*.json")):
        try:
            with open(path) as f:
                row = json.load(f)
            if isinstance(row, dict) and row.get("sessionId"):
                out[row["sessionId"]] = row
        except (OSError, ValueError):
            continue
    return out


def split_glyph(title):
    glyph = C.glyph_of(title)
    return glyph, title[len(glyph):].strip() if glyph else title.strip()


def terminals(ws):
    return [{"id": t["id"], "title": t.get("title") or "", "glyph": C.glyph_of(t.get("title")),
             "agent": (t.get("agent") or {}).get("id"), "state": (t.get("agent") or {}).get("state"),
             "ws": ws["id"]} for t in ws.get("terminals") or []]


def reference_catalog(host, data, prs, errors, catalog):
    """PR references can link a session even after its worktree is gone. They aren't vacant cards."""
    out = list(catalog)
    known = {(t.get('repo'), (t.get('pr') or {}).get('number')) for t in catalog}
    for proj in data['projects']:
        slug = C.repo_slug(proj.get('repo'))
        for branch, rows in (prs.get(slug) or {}).items():
            for pr in rows:
                if (slug, pr['number']) in known:
                    continue
                known.add((slug, pr['number']))
                out.append({'id': W.card_id(host.id, f"{slug}#{pr['number']}"), 'kind': 'pr',
                            'workspace_id': None, 'name': pr.get('title') or branch, 'branch': branch,
                            'project': proj.get('name'), 'repo': slug, 'pr': pr, 'path': None,
                            'root': proj.get('path'), 'local': host.local, 'git': None,
                            'column': S.classify({'pr': pr, 'repo': slug, 'git': None}),
                            'terminals': [], 'complete': not errors.get(slug) and not data.get('stale')})
    return out


def apply_handoff(card, host_id, receipt):
    """Attach the IDs from an already verified, host-scoped receipt."""
    if (not receipt or card["agent"] != "codex" or card["stale"]
            or receipt.get("hostId") not in (None, host_id)
            or receipt["workspace"] != card["workspace_id"] or receipt["terminal"] != card["id"]):
        return
    successor = receipt["codexSessionId"]
    if card["session"] not in (None, "", successor):
        return
    card["session"] = successor
    card["handoff"] = {"source_claude_session_id": receipt["sourceClaudeSessionId"]}


def cards_for(host, data, catalog, binds, live_registry, refs=None):
    metas = {w["id"]: w for w in data["workspaces"]}
    projects = {p["id"]: p for p in data["projects"]}
    receipts = data.get("handoff_receipts", {})
    cards, occupied = [], set()
    for ws in data["snapshot"].get("workspaces", []):
        meta = metas.get(ws["id"], ws)
        proj = projects.get(meta.get("projectId")) or {}
        if meta.get("archivedAt"):
            continue
        terms = terminals(ws)
        for t in terms:
            b = (binds.get(t["id"]) or {}) if host.local else {}
            if not t["agent"] or b.get("ended"):
                continue
            sid = b.get("session")
            live = live_registry.get(sid) or {} if host.local else {}
            glyph, title = split_glyph(t["title"])
            info = {"workspace_id": ws["id"], "cwd": live.get("cwd"), "title": t["title"], "local": host.local,
                    "entries": A.scan(b.get("path")) if host.local and b.get("path") else [],
                    "session_name": live.get("name"), "name_source": live.get("nameSource")}
            targets, link = A.resolve(info, refs if refs is not None else catalog)
            occupied.update(x["id"] for x in targets)
            role = "worker" if len(targets) == 1 else "orchestrator" if targets else "unlinked"
            primary = targets[0] if len(targets) == 1 else {}
            card = {"branch": "", "repo": None, "path": None, "root": None, "pr": None,
                    "project": proj.get("name") or ws.get("project"), "complete": not data.get("stale"), **primary}
            card.update(id=t["id"], kind="session", session=sid, agent=t["agent"], state=t["state"],
                        name=title or live.get("name") or t["agent"], glyph=glyph,
                        session_name=live.get("name"), workspace_id=ws["id"],
                        workspace={"id": ws["id"], "name": meta.get("name") or ws.get("name"),
                                   "type": meta.get("type") or "session", "host": host.name},
                        worktree_kind=primary.get("kind"), worktree_id=primary.get("id"),
                        host=host.name, host_id="local" if host.local else host.id, local=host.local,
                        url=f"superset://v2-workspace/{ws['id']}",
                        role=role, targets=[dict(x) for x in targets], link=link,
                        terminals=[t], ws_terminals=terms, turn_failed=b.get("event") == "Failed",
                        stale=bool(data.get("stale")),
                        last_activity=(b.get("at") or meta.get("lastActivityAt") or 0) / 1000)
            apply_handoff(card, host.id, receipts.get((ws["id"], t["id"])))
            cards.append(card)
    for target in catalog:
        if target["id"] not in occupied:
            cards.append(dict(target, kind="worktree", worktree_kind=target["kind"], worktree_id=target["id"],
                              ws_terminals=target.get("terminals") or [], terminals=[]))
    return cards

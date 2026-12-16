"""Assemble cards from collect.py's facts, classify them, apply overrides, and keep the latest
board in memory. A background thread recomputes it at most every 15 s; /api/board serves
the last result immediately.
"""
import os
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import collect as C
import leases as L
import marks as M
import models as MO
import notify as N
import snooze as Z
import stages as S
import sessions as SS
import worktrees as W
import workitems as WI

INTERVAL_S = 15
IDLE_S = 45  # no page has asked for the board this long: pause refreshing until one does
_state = {"board": None, "at": 0.0, "error": None, "requested": 0, "completed": 0, "seen": 0.0}
_cond = threading.Condition()
_kick = threading.Event()


def same_path(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, TypeError):
        return a == b


def terminals_of(ws):
    out = []
    for t in ws.get("terminals") or []:
        agent = t.get("agent") or {}
        out.append({"id": t["id"], "title": t.get("title") or "", "glyph": C.glyph_of(t.get("title")),
                    "agent": agent.get("id"), "state": agent.get("state"), "ws": ws.get("id")})
    return out


def is_root(m, proj):
    """The repo's own checkout (type local, or its path is the project path), not an sswt."""
    wt = m.get("worktreePath")
    return m.get("type") == "local" or bool(wt and proj.get("path") and same_path(wt, proj["path"]))


def skeletons(host, data, prs_by_slug, pr_errors, binds=None):
    """One card per sswt (worktree workspace, not a root checkout) on this host, plus one per
    plain git worktree of a root checkout (worktrees.py)."""
    projects = {p["id"]: p for p in data["projects"]}
    snap = {w["id"]: w for w in data["snapshot"].get("workspaces", [])}

    def base(m, proj, branch, path):
        slug = C.repo_slug(proj.get("repo"))
        prs = (prs_by_slug.get(slug) or {}).get(branch, []) if slug else []
        best = C.best_pr(prs)
        return {
            "id": m["id"], "workspace_id": m["id"], "kind": "sswt", "name": m.get("name") or branch, "branch": branch,
            "project": m.get("projectName") or proj.get("name"),
            "repo": slug, "host": host.name, "host_id": "local" if host.local else host.id, "local": host.local,
            "path": path, "root": proj.get("path"), "url": m.get("url") or f"superset://v2-workspace/{m['id']}",
            "last_activity": (m.get("lastActivityAt") or 0) / 1000, "terminals": terminals_of(snap.get(m["id"], {})),
            "pr": best if best and best["state"] != "CLOSED" else None,
            "closed_pr": best["number"] if best and best["state"] == "CLOSED" else None,
            "pr_unknown": bool(slug and pr_errors.get(slug) and prs_by_slug.get(slug) is None),
            "complete": not (slug and pr_errors.get(slug)) and not data.get("stale"),
            "stale": bool(data.get("stale")),
        }

    cards, roots = [], []
    for m in data["workspaces"]:
        proj = projects.get(m.get("projectId")) or {}
        branch, wt = m.get("branch") or "", m.get("worktreePath")
        if m.get("archivedAt"):
            continue
        if is_root(m, proj):
            roots.append((m, proj))
            continue
        if m.get("type") != "worktree" or branch in C.ROOT_BRANCHES:
            continue
        cards.append(base(m, proj, branch, wt))
    owned = {W.real(m["worktreePath"]) for m in data["workspaces"] if m.get("worktreePath")}
    all_terms = [t for w in snap.values() for t in terminals_of(w)]
    cards += W.cards_for(host, data, roots, owned, all_terms, binds or {}, base)
    return cards


def target_facts(card, host):
    """Git and stage belong to the work item; all sessions sharing it reuse these facts."""
    card["git"] = C.git_facts(card.get("path"), card.get("branch"), need_net_new=not card.get("pr")) if host.local else None
    card["column"] = S.classify(card)
    return card


def enrich(card, host, binds):
    """Local git facts, host.db prompts and the Decisions block of the most relevant agent tab."""
    agents = [t for t in card["terminals"] if t["agent"]]
    if "git" not in card and host.local and card.get("path"):
        card["git"] = C.git_facts(card["path"], card["branch"], need_net_new=not card["pr"])
    if host.local:
        card["permission_request"] = any(
            (binds.get(t["id"]) or {}).get("event") == "PermissionRequest" and not (binds.get(t["id"]) or {}).get("ended")
            for t in agents)
    if not host.local or not card.get("path"):
        card["git"] = None
    found, tails, said, raw_model = [], [], {}, None
    for t in agents:
        b = binds.get(t["id"]) or {}
        facts = C.transcript_facts(b.get("path")) if host.local and t["agent"] == "claude" and b.get("path") else None
        if host.local and b.get("path") and not raw_model:  # the model of the first tab that names one (a session card has one agent tab)
            raw_model = (facts or {}).get("model") or (C.codex_model(b["path"]) if t["agent"] == "codex" else None)
        if facts:
            card["plan"] = card.get("plan") or facts["plan"]
            if facts.get("error") and card.get("turn_failed"):
                card["turn_error"] = facts["error"]
            if facts["ask_user"] and t["state"] != "working":
                card["ask_user"] = facts["ask_user"]
        if t["state"] not in ("idle", "blocked"):
            continue
        got = facts or C.screen_facts(host, t.get("ws") or card["workspace_id"], t)
        at = facts["at"] if facts else 0
        said[t["id"]] = (at, got.get("sections") or [])
        if got["decisions"]:
            found.append((at, t["id"], got["decisions"]))
        elif got["tail"]:
            tails.append((at, t["id"], got["tail"]))
    if agents:
        card.update(MO.tag(agents[0]["agent"], raw_model))
    if found:
        found.sort(key=lambda x: x[0], reverse=True)
        card["decisions"], card["decisions_terminal"] = found[0][2], found[0][1]
        card["decision_tabs"] = len(found)
    elif tails:  # no Decisions anywhere: show the newest reply's last section instead
        tails.sort(key=lambda x: x[0], reverse=True)
        card["tail"] = dict(tails[0][2], terminal=tails[0][1])
    # the reply's Notes / Verdict / Next, from the tab that owns the Decisions or tail, else the newest
    own = card.get("decisions_terminal") or (card.get("tail") or {}).get("terminal")
    newest = sorted((v for v in said.values() if v[1]), key=lambda v: v[0], reverse=True)
    card["sections"] = (said[own][1] if own in said else newest[0][1] if newest else [])
    pick = ([t for t in agents if t["id"] == card.get("decisions_terminal")]
            or [t for t in agents if t["agent"] == "claude" and t["state"] == "idle"]
            or [t for t in agents if t["agent"] == "claude"] or agents)
    card["agent_terminal"] = pick[0]["id"] if pick else None
    # every deploy-preview link from any turn of this card's Claude sessions (newest first), then those
    # in the PR body. A card with its own PR only takes previews that fit it; a shared (orchestrator)
    # session lists them all.
    own = None if card.get("role") == "orchestrator" else (card.get("pr") or {}).get("number")
    mine = []
    if host.local:
        for t in agents:
            b = binds.get(t["id"]) or {}
            if t["agent"] == "claude" and b.get("path"):
                mine += C.preview_entries(b.get("session"), b["path"])
    previews = C.list_previews(mine, C.body_previews((card.get("pr") or {}).get("body")), pr_number=own)
    if previews:
        card["previews"] = previews
        card["preview_url"] = previews[0]["url"]
    return card


def collect_cards(now):
    banners, hosts_info, cards = [], [], []
    hosts = C.list_hosts()
    datas = {}
    with ThreadPoolExecutor(max(1, len(hosts))) as pool:
        futs = {h.id: pool.submit(C.host_data, h) for h in hosts if h.online}
        for h in hosts:
            try:
                if not h.online:
                    raise RuntimeError("offline" if h.online is False else "status unknown")
                datas[h.id] = futs[h.id].result(timeout=60)
                C._host_cache[h.id] = datas[h.id]
            except Exception as e:  # one bad host must not take the board down
                if h.online is not False:  # an offline host has no banner: the board shows its pill struck through
                    banners.append({"kind": "host", "host": h.name, "error": str(e)[:200]})
                if h.id in C._host_cache:
                    datas[h.id] = dict(C._host_cache[h.id], stale=True)
            hosts_info.append({"name": h.name, "local": h.local, "online": h.online, "ok": h.id in datas and not datas[h.id].get("stale")})
    slugs = {C.repo_slug(p.get("repo")) for d in datas.values() for p in d["projects"]} - {None}
    prs, errors, limited = {}, {}, []
    with ThreadPoolExecutor(max(1, min(8, len(slugs)))) as pool:
        for slug, (data, err) in zip(sorted(slugs), pool.map(lambda s: C.prs_for(s, now), sorted(slugs))):
            prs[slug] = data
            if err:
                errors[slug] = err
                if C.is_rate_limited(err):
                    limited.append(slug)
                else:
                    banners.append({"kind": "github", "repo": slug, "error": err})
    if limited:  # one banner for the whole rate limit, not one per repo
        banners.append({"kind": "github-rate", "repos": len(limited), "until": C._rate_until})
    binds, registry = C.bindings(), SS.registry()
    by_host = {h.id: h for h in hosts}
    catalogs = {hid: skeletons(by_host[hid], d, prs, errors, binds) for hid, d in datas.items()}
    targets = [(c, by_host[hid]) for hid, catalog in catalogs.items() for c in catalog]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda j: target_facts(*j), targets))
    jobs = [(c, by_host[hid]) for hid, d in datas.items()
            for c in SS.cards_for(by_host[hid], d, catalogs[hid], binds, registry,
                                  SS.reference_catalog(by_host[hid], d, prs, errors, catalogs[hid]))]
    with ThreadPoolExecutor(8) as pool:
        cards = list(pool.map(lambda j: enrich(j[0], j[1], binds), jobs))
    roots = L.roots_of((by_host[hid].local, d) for hid, d in datas.items())
    return cards, banners, hosts_info, roots


def build(cards, overrides, now):
    """Classify, merge overrides, and lay the cards out. Returns (board, override changes):
    changes maps key -> (set_at of the override it applied to, the filled override or None to drop).
    `overrides` is updated in place."""
    workitems = WI.decorate(cards)
    changed = {}
    for card in workitems + cards:
        derived = S.classify(card)
        key, ov = S.match_override(overrides, card)
        col, kept, change = S.resolve_override(derived, ov, now, card.get("complete", True))
        if change == "drop":
            overrides.pop(key, None)
            changed[key] = (ov.get("set_at"), None)
        elif change == "fill":
            overrides[key] = kept
            changed[key] = (ov.get("set_at"), kept)
        card.update(column=col, derived=derived, manual=({"key": key, **kept} if kept else None))
        card["ticket"] = S.ticket_of(card)
        card["needs_jake"] = S.needs_jake(card)
        card["agent_hidden"] = W.hidden_by_default(card)
        card["actions"] = S.actions_for(card)
        if card.get("kind") == "session" and card.get("agent_terminal"):
            card["actions"].append("reply")  # a hand-written reply to this session's agent tab
        card["chips"] = S.chips(card)
        for target in card.get("targets") or []:
            target["column"] = S.classify(target)
            if target.get("pr"):
                target["pr"] = {k: v for k, v in target["pr"].items() if k != "body"}
        if card.get("pr"):
            card["pr"] = {k: v for k, v in card["pr"].items() if k != "body"}
    for item in workitems:
        if item.get("pr"):
            item["pr"] = {k: v for k, v in item["pr"].items() if k != "body"}
    order = {cid: i for i, (cid, _) in enumerate(S.COLUMNS)}
    cards.sort(key=lambda c: (order[c["column"]], not c["needs_jake"], -(c.get("last_activity") or 0)))
    columns = [{"id": cid, "label": label, "cards": [c for c in cards if c["column"] == cid]} for cid, label in S.COLUMNS]
    counts = {"total": len(cards), "needs_jake": sum(1 for c in cards if c["needs_jake"]),
              "manual": sum(1 for c in cards if c["manual"]),
              "reapable": sum(1 for c in cards if "reap" in c["actions"])}
    return {"columns": columns, "counts": counts, "worktrees": workitems}, changed


def compute(now=None):
    now = now or time.time()
    cards, banners, hosts, roots = collect_cards(now)
    overrides = S.load_overrides()
    board, changed = build(cards, overrides, now)
    if changed:
        # Re-read first: a `sswt-board set` during the slow collect must not be clobbered.
        latest = S.load_overrides()
        for key, (set_at, ov) in changed.items():
            if key not in latest or latest[key].get("set_at") != set_at:
                continue  # replaced or cleared meanwhile; leave it be
            if ov is None:
                del latest[key]
            else:
                latest[key] = ov
        S.save_overrides(latest)
    fresh = [h["name"] for h in hosts if h["ok"]]
    M.sync(board, now, fresh, not any(b["kind"].startswith("github") for b in banners))
    Z.sync(board, now, fresh)
    N.check(board)
    board.update(generatedAt=now, banners=banners, hosts=hosts, leases=L.cached(roots, now))
    return board


def find_card(workspace_id):
    board = _state["board"] or {}
    for col in board.get("columns", []):
        for c in col["cards"]:
            if c["id"] == workspace_id:
                return c
    return next((w for w in board.get("worktrees", []) if w["id"] == workspace_id), None)


def host_offline(name):
    """True when the last collection found this host offline (its cards are last-known ones; nothing can be sent to it)."""
    return any(h.get("name") == name and h.get("online") is False for h in (_state["board"] or {}).get("hosts", []))


def get(wait_s=90):
    with _cond:
        _state["seen"] = time.time()
        if _state["board"] is not None and _state["seen"] - _state["at"] > 2 * INTERVAL_S:
            _kick.set()  # a page is back after a pause: refresh now
        if _state["board"] is None:
            _kick.set()
            _cond.wait_for(lambda: _state["board"] is not None or _state["error"], timeout=wait_s)
        return _state["board"], _state["error"]


def refresh_soon():
    with _cond:
        _state["requested"] += 1
        _kick.set()
        _cond.notify_all()
        return _state["requested"]


def refresh_now(wait_s=90):
    ticket = refresh_soon()
    with _cond:
        if not _cond.wait_for(lambda: _state["completed"] >= ticket, timeout=wait_s):
            return None, "Refresh is still running; please try again."
        return (_state["board"], None) if not _state["error"] else (None, _state["error"])


def loop():
    while True:
        with _cond:
            _kick.clear()
            ticket = _state["requested"]
        try:
            board = compute()
            with _cond:
                _state.update(board=board, at=time.time(), error=None, completed=ticket)
                _cond.notify_all()
        except Exception as e:
            traceback.print_exc()
            with _cond:
                _state.update(error=str(e)[:300], completed=ticket)
                _cond.notify_all()
        _kick.wait(INTERVAL_S)
        while not _kick.is_set() and time.time() - _state["seen"] > IDLE_S:
            _kick.wait(INTERVAL_S)  # nothing is looking (tab hidden): spend no GitHub quota


def start():
    threading.Thread(target=loop, name="sswt-board-refresh", daemon=True).start()

"""Priority marks (★): Jake stars a session, a worktree (its branch), a PR or a ticket, and every
card carrying that key floats to the top of its lane and of the Priority sort.

Keys are typed strings: session:<terminal id>, branch:<branch>, pr:<owner/repo>#<n>,
ticket:<CON-123>. A ticket or branch can be starred before any card carries it.
Stored in state.py's `marks` file as {key: {set_at, label, seen, open, hosts, gone_since}}.

A mark clears itself once its work is done, judged only on a poll without GitHub errors: when
every card it matches has merged since it was seen open (a star put on an already merged card
stays until that card goes), or when it was seen on a card and then no card has matched it
for GONE_S (the worktree was reaped, the session closed) while the hosts it was seen on answered
fresh. A host that is down or served from cache never counts as the work being gone.
"""
import re
import time

import collect as C
import stages as S
import state

NAME = "marks"
GONE_S = 600
KEY = re.compile(r"^(session|branch|pr|ticket):[\x21-\x7e]{1,200}$")


def keys_of(card):
    """[(key, label)] a card can be starred by, narrowest first."""
    out = []
    if card.get("kind") == "session":
        out.append(("session:" + card["id"], "This session"))
    branch = card.get("branch")
    if branch and branch not in C.ROOT_BRANCHES and card.get("role") not in ("unlinked", "orchestrator"):
        out.append(("branch:" + branch, "Worktree " + branch))
    pr = card.get("pr") or {}
    if pr.get("number") and card.get("repo"):
        out.append((f"pr:{card['repo']}#{pr['number']}", f"PR #{pr['number']}"))
    ticket = card.get("ticket") or S.ticket_of(card)
    if ticket:
        out.append(("ticket:" + ticket.upper(), "Ticket " + ticket.upper()))
    return out


def parse(text):
    """A typed key from what Jake types: CON-123, owner/repo#12, a typed key, or a branch."""
    text = (text or "").strip()
    if KEY.match(text):
        return text
    m = S.TICKET.fullmatch(text)
    if m and text.split("-")[0].upper() not in S.NOT_TICKETS:
        return "ticket:" + text.upper()
    if re.fullmatch(r"[\w.-]+/[\w.-]+#\d+", text):
        return "pr:" + text
    key = "branch:" + text
    if not KEY.match(key):
        raise ValueError(f"not a session, branch, PR or ticket: {text!r}")
    return key


def valid(key):
    return isinstance(key, str) and bool(KEY.match(key))


def new_mark(label=None, now=None):
    return {"set_at": now if now is not None else time.time(), "label": label, "seen": False, "open": False, "hosts": [], "gone_since": None}


def done(card):
    return card.get("column") == "merged" or (card.get("pr") or {}).get("state") == "MERGED"


def all_cards(board):
    return [c for col in board.get("columns", []) for c in col["cards"]] + list(board.get("worktrees") or [])


def apply(board, marks):
    """Set mark_keys and starred on every card and work item; return {key: [matched cards]}."""
    hits = {k: [] for k in marks}
    for card in all_cards(board):
        card["mark_keys"] = [{"key": k, "label": label} for k, label in keys_of(card)]
        card["starred"] = [k["key"] for k in card["mark_keys"] if k["key"] in marks]
        for k in card["starred"]:
            hits[k].append(card)
    board.setdefault("counts", {})["starred"] = sum(1 for col in board.get("columns", []) for c in col["cards"] if c["starred"])
    return hits


def lifecycle(marks, hits, now, fresh_hosts):
    """{key: (set_at, new mark or None to drop)} for marks whose bookkeeping changes."""
    changes = {}
    for key, mark in marks.items():
        cards = hits.get(key) or []
        hosts = sorted({c.get("host") or "?" for c in cards})
        is_open = any(not done(c) for c in cards)
        if cards and not is_open and mark.get("open"):
            changes[key] = (mark.get("set_at"), None)  # it merged while starred
        elif cards:
            seen = dict(mark, seen=True, gone_since=None, hosts=hosts, open=bool(mark.get("open") or is_open))
            if any(seen.get(k) != mark.get(k) for k in ("seen", "gone_since", "hosts", "open")):
                changes[key] = (mark.get("set_at"), seen)
        elif mark.get("seen") and all(h in fresh_hosts for h in mark.get("hosts") or []):
            gone = mark.get("gone_since")
            if gone is None:
                changes[key] = (mark.get("set_at"), dict(mark, gone_since=now))
            elif now - gone >= GONE_S:
                changes[key] = (mark.get("set_at"), None)
    return changes


def sync(board, now, fresh_hosts, github_ok=True):
    """After a poll: star the cards, then record seen/gone and drop done marks (never on a poll
    with GitHub errors). A mark set or cleared while the poll ran is left alone."""
    marks = state.load(NAME)
    hits = apply(board, marks)
    if not github_ok:
        return
    changes = lifecycle(marks, hits, now, set(fresh_hosts))
    if not changes:
        return

    def write(latest):
        for key, (set_at, mark) in changes.items():
            if key not in latest or latest[key].get("set_at") != set_at:
                continue
            if mark is None:
                del latest[key]
            else:
                latest[key] = mark
    state.update(NAME, write)
    if any(m is None for _, m in changes.values()):
        apply(board, state.load(NAME))


def set_mark(key, on, label=None, now=None):
    """Star or unstar one key; returns the marks after."""
    if not valid(key):
        raise ValueError("bad mark key")

    def write(data):
        if on:
            if key not in data:
                data[key] = new_mark(label if isinstance(label, str) and len(label) <= 200 else None, now)
        else:
            data.pop(key, None)
        return dict(data)
    return state.update(NAME, write)

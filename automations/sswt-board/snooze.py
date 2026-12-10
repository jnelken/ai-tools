"""Snooze: Jake hides a card until a time, or until its stage changes. The opposite of a star.

Stored in state.py's `snoozes` file as {card id: {set_at, until, column, needs, host}}: `until` is
an epoch (None for "until its stage changes"), `column` and `needs` are the card's stage and
whether it needed Jake when snoozed. A snooze ends when its time passes, when a stage snooze's
card changes stage, or whenever a card that didn't need Jake starts to: a snoozed card never
hides a question. A snooze whose card is gone is dropped once that card's host answers fresh.
Snoozed cards carry `snoozed` = {until, column}; the page hides them unless "Show snoozed" is on.
"""
import re
import time

import marks as M
import state

NAME = "snoozes"
MAX_S = 30 * 86400
ID = re.compile(r"^[\x21-\x7e]{1,200}$")


def awake(s, card, now):
    """Whether this snooze is over for the card."""
    if card.get("needs_jake") and not s.get("needs"):
        return True
    if s.get("until") is not None:
        return now >= s["until"]
    return card.get("column") != s.get("column")


def apply(board, snoozes, now):
    """Set `snoozed` on every card and work item; return (ids woken, ids matched, ids whose
    question was answered: their next one wakes them)."""
    woke, seen, answered = set(), set(), set()
    for card in M.all_cards(board):
        s = snoozes.get(card.get("id"))
        card["snoozed"] = None
        if not s:
            continue
        seen.add(card["id"])
        if awake(s, card, now):
            woke.add(card["id"])
        else:
            card["snoozed"] = {"until": s.get("until"), "column": s.get("column")}
            if s.get("needs") and not card.get("needs_jake"):
                answered.add(card["id"])
    board.setdefault("counts", {})["snoozed"] = sum(1 for col in board.get("columns", []) for c in col["cards"] if c["snoozed"])
    return woke, seen, answered


def sync(board, now, fresh_hosts):
    """After a poll: mark snoozed cards, drop snoozes that ended or whose card is gone, and note
    when a card snoozed while needing Jake no longer does, so its next question wakes it."""
    snoozes = state.load(NAME)
    woke, seen, answered = apply(board, snoozes, now)
    ended = {k: s.get("set_at") for k, s in snoozes.items()
             if k in woke or (k not in seen and s.get("host") in fresh_hosts)}
    if not ended and not answered:
        return

    def write(latest):
        for k, set_at in ended.items():
            if k in latest and latest[k].get("set_at") == set_at:  # not re-snoozed meanwhile
                del latest[k]
        for k in answered:
            if k in latest and latest[k].get("set_at") == snoozes[k].get("set_at"):
                latest[k]["needs"] = False
    state.update(NAME, write)


def set_snooze(card_id, on, until=None, card=None, now=None):
    """Snooze or wake one card; `card` is the board's current copy of it. Returns the snoozes."""
    now = now if now is not None else time.time()
    if not isinstance(card_id, str) or not ID.match(card_id):
        raise ValueError("bad card id")
    if on:
        if card is None:
            raise ValueError("no such card on the board")
        if until is not None and (isinstance(until, bool) or not isinstance(until, (int, float)) or not now < until <= now + MAX_S):
            raise ValueError("snooze until a time within 30 days")
        entry = {"set_at": now, "until": until, "column": card.get("column"),
                 "needs": bool(card.get("needs_jake")), "host": card.get("host")}

    def write(data):
        if on:
            data[card_id] = entry
        else:
            data.pop(card_id, None)
        return dict(data)
    return state.update(NAME, write)

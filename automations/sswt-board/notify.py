"""A macOS notification when a starred (★) card starts needing Jake.

Runs after every poll, from the server, so it works with no page open. It fires only on the
transition: state.py's `notified` file keeps the ids of every card that needed Jake on the last
poll (starred or not), so a restart doesn't re-alert and starring a card that already needs him
doesn't either. Under dry run it logs instead. Card text is untrusted: it reaches osascript as
argv, never inside the script.
"""
import subprocess

import actions
import state

NAME = "notified"
SCRIPT = ["-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run"]


def needing(board):
    return {c["id"]: c for col in board.get("columns", []) for c in col["cards"] if c.get("needs_jake")}


def message(card):
    title = "★ " + (card.get("name") or card["id"]) + " needs you"
    body = card.get("ask_user") or " · ".join(card.get("needs_jake") or [])
    return title[:120], body[:240]


def post(title, body):
    if actions.dry_run():
        return actions.log(f"dry run: would notify: {title}: {body}")
    try:
        r = subprocess.run(["osascript", *SCRIPT, "--", title, body], capture_output=True, text=True, timeout=10, check=False)
        if r.returncode:
            actions.log(f"notify failed ({r.returncode}): {r.stderr.strip()[:300]}")
    except (OSError, subprocess.SubprocessError) as e:
        actions.log(f"notify failed: {e!r}")


def check(board, send=post):
    """Notify for starred cards that newly need Jake; returns their ids."""
    now = needing(board)
    before = state.load(NAME).get("ids")
    fresh = [cid for cid, c in now.items() if before is not None and cid not in before and c.get("starred")]
    for cid in fresh:
        send(*message(now[cid]))
    if before is None or set(before) != set(now):
        state.save(NAME, {"ids": sorted(now)})
    return fresh

"""The board's one-click actions: a fixed allowlist, each turned into argv lists (never a shell).

    SSWT_BOARD_DRY_RUN=1   log and return each command instead of running it

Every action is checked against the card's own `actions` list (stages.actions_for) and,
for anything typed into a session, against fresh state: the agent must not be working, and
a Decisions reply must match the block the page rendered (same hash, letters that exist).
"""
import json
import os
import re
import sys
import time

import board
import collect as C
import decisions as D
import stages as S

HOME = os.path.expanduser("~")
REAP_PY = os.environ.get("SSWT_BOARD_REAP", os.path.join(HOME, ".claude/automations/reap-sswts/reap.py"))
RELEASE_PY = os.environ.get("SSWT_BOARD_RELEASE", os.path.join(HOME, ".claude/skills/release/scripts/release.py"))
PYTHON = os.environ.get("SSWT_BOARD_PYTHON", sys.executable or "python3")
LOG = os.environ.get("SSWT_BOARD_ACTION_LOG", os.path.join(HOME, ".claude/automations/sswt-board/actions.log"))
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ALLOWED = {"focus", "post_pr", "send", "reply", "reap", "release", "clear_hold"}
MAX_REPLY = 2000
SEND_TIMEOUT_S = 30
FOCUS_SETTLE_S = 0.7


class Refused(Exception):
    pass


# reap.py refuses for a pending owner or lease in the primary checkout's .in-progress/. A lease belongs
# to a session, so one that doesn't name this card is not its reap gate: it is listed once, in the
# header's lease issues (leases.py), and a card only shows the refusal when the text names the card.
OWNER_REFUSAL = re.compile(r"pending owner|\bleases?\b", re.I)
UNRELATED_LEASE = "ownership issue that doesn't name this workspace; see lease issues in the header"


def names_card(card, text):
    """Does a refusal's text mention this card: its workspace or card id, worktree path or folder
    name, branch, or session id? Short values are ignored so a word like 'fix' can't match."""
    path = (card.get("path") or "").rstrip("/")
    needles = [card.get("id"), card.get("workspace_id"), card.get("worktree_id"), card.get("session"), card.get("branch"),
               path, os.path.basename(path)]
    return any(isinstance(n, str) and len(n) >= 4 and n in text for n in needles)


def scope_refusal(card, text):
    """`text` for this card's reap gate, or UNRELATED_LEASE when it is the generic owner/lease
    refusal and doesn't concern the card. Any other refusal reason is returned unchanged."""
    if isinstance(text, str) and OWNER_REFUSAL.search(text) and not names_card(card, text):
        return UNRELATED_LEASE
    return text


def dry_run():
    return os.environ.get("SSWT_BOARD_DRY_RUN") == "1"


def log(msg):
    line = f"{time.strftime('%F %T')} {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def host_of(card):
    local = card["host_id"] == "local"
    return C.Host(card["host_id"], card["host"], local, True)


def workspace_of(card):
    """The Superset workspace that holds the card's tabs: the sswt itself, or for a plain git
    worktree the repo's root workspace."""
    return card.get("workspace_id") or card["id"]


def fresh_terminal(card, term_id):
    """The tab's state right now, from a fresh snapshot of its host. A git worktree card's
    tab can sit in any workspace, so look it up by id; it must still be one of the card's."""
    if term_id not in {t["id"] for t in card.get("terminals") or []}:
        raise Refused("that tab isn't on this card")
    snap = C.cli_snapshot(host_of(card))
    found = [(w["id"], t) for w in snap.get("workspaces", []) for t in w.get("terminals", []) if t["id"] == term_id]
    if not found:
        raise Refused("that tab is gone; refreshed")
    ws, t = found[0]
    agent = t.get("agent") or {}
    return {"id": t["id"], "title": t.get("title") or "", "agent": agent.get("id"), "state": agent.get("state"), "ws": ws}


def fresh_decisions(card, term):
    if card["local"] and term["agent"] == "claude":
        b = C.bindings().get(term["id"]) or {}
        facts = C.transcript_facts(b.get("path")) if b.get("path") else None
        if facts:
            return facts["decisions"]
    return C.screen_decisions(host_of(card), term.get("ws") or workspace_of(card), term, refresh=True)


def fresh_tail(card, term):
    if card["local"] and term["agent"] == "claude":
        b = C.bindings().get(term["id"]) or {}
        facts = C.transcript_facts(b.get("path")) if b.get("path") else None
        if facts:
            return facts["tail"]
    return C.screen_facts(host_of(card), term.get("ws") or workspace_of(card), term, refresh=True)["tail"]


def send_cmds(card, term_id, text, ws=None):
    """Type text, then press Enter: two calls, each under a 30 s kill timer."""
    base = [C.PARADEV, "terminals", "send", *host_of(card).flags, "--workspace", ws or workspace_of(card), "--terminal", term_id]
    return [[*base, "--text", text, "--no-submit"], [*base, "--keys", "enter"]]


def question_open(card, term):
    """True when this tab is waiting on an AskUserQuestion dialog (read from its own transcript)."""
    if not (card["local"] and term["agent"] == "claude"):
        return False
    b = C.bindings().get(term["id"]) or {}
    facts = C.transcript_facts(b.get("path")) if b.get("path") else None
    return bool(facts and facts["ask_user"])


def typed_into(card, term_id, text, need_hash=None, need_tail=None, dialog_ok=False, queue_ok=False):
    term = fresh_terminal(card, term_id)
    if term["state"] == "blocked" and dialog_ok and question_open(card, term):
        pass  # a hand-written reply may answer a question dialog; permission prompts stay refused
    elif term["state"] == "working" and queue_ok:
        pass  # the agent's own input queue takes a follow-up: Enter while it works queues or steers it
    elif term["state"] != "idle":
        # A blocked tab has a dialog open: typed text plus Enter would answer it, not the session.
        raise Refused(f"the agent is {term['state'] or 'not running'}; only an idle tab takes typed input")
    if need_hash is not None:
        parsed = fresh_decisions(card, term)
        if not parsed or parsed["hash"] != need_hash:
            board.refresh_soon()
            raise Refused("question moved on, refreshed")
        text = D.reply_text(text, parsed)
        if not text:
            raise Refused("those letters aren't options in this block")
    if need_tail:  # "go" answers the Next list the page rendered; refuse if the session moved on
        tail = fresh_tail(card, term)
        if not tail or tail["hash"] != need_tail:
            board.refresh_soon()
            raise Refused("that reply moved on, refreshed")
    return send_cmds(card, term_id, text, term.get("ws")), text


def focus_commands(card):
    """Open the workspace (the deeplink brings it to the front), then, for a session, focus its pane.
    `panes focus` alone only moves the active pane inside a workspace the app is not showing."""
    deeplink = ["open", f"superset://v2-workspace/{workspace_of(card)}"]
    if card.get("kind") == "session":
        try:
            snap = C.cli_snapshot(host_of(card))
            for ws in snap.get("workspaces", []):
                for tab in (ws.get("layout") or {}).get("tabs") or []:
                    for pane in tab.get("panes") or []:
                        if pane.get("terminalId") == card["id"]:
                            flags = [] if card["local"] else ["--host", card["host_id"]]
                            return [deeplink, [C.PARADEV, "panes", "focus", *flags, "--workspace", ws["id"], "--pane", pane["id"]]]
        except (RuntimeError, ValueError):
            pass
    return [deeplink]


def clean_reply(text):
    """A hand-written reply: printable text, line breaks allowed (typed as a newline, not Enter).
    A leading '-' could be read as a CLI flag."""
    if not isinstance(text, str) or not text.strip():
        raise Refused("nothing to send")
    text = text.replace("\r\n", "\n").strip()
    if len(text) > MAX_REPLY:
        raise Refused(f"replies are limited to {MAX_REPLY} characters")
    if re.search(r"[\x00-\x09\x0b-\x1f\x7f]", text):
        raise Refused("no control characters")
    if text.startswith("-"):
        raise Refused("a reply can't start with '-'")
    return text


def plan(card, action, payload):
    """(argv lists, note). Raises Refused when the action may not run."""
    if action == "focus":
        return focus_commands(card), "focus"
    if action == "post_pr":
        cmds, _ = typed_into(card, card["agent_terminal"], "/post-pr")
        return cmds, "/post-pr"
    if action == "send":
        letters = payload.get("letters") or []
        if not isinstance(letters, list) or len(letters) > 26:
            raise Refused("bad letters")
        cmds, text = typed_into(card, card["decisions_terminal"], [str(x) for x in letters], payload.get("hash") or "")
        return cmds, text
    if action == "reply":
        text = clean_reply(payload.get("text"))
        tail = payload.get("tail")
        if tail and (not isinstance(tail, str) or text != "go" or (card.get("tail") or {}).get("kind") != "next"):
            raise Refused("go needs the Next list the page rendered")
        cmds, _ = typed_into(card, card["tail"]["terminal"] if tail else card["agent_terminal"], text, need_tail=tail, dialog_ok=not tail, queue_ok=not tail)
        return cmds, text
    if action == "reap":
        return [[PYTHON, REAP_PY, "--workspace", workspace_of(card)]], "reap"
    if action == "release":
        url = (card.get("pr") or {}).get("url") or ""
        if not re.match(r"^https://github\.com/[\w.-]+/[\w.-]+/pull/\d+$", url):
            raise Refused("no PR url")
        return [[PYTHON, "-I", RELEASE_PY, url]], "release"
    if action == "clear_hold":
        return [], "clear hold " + ((card.get("manual") or {}).get("key") or "?")
    raise Refused("unknown action")


def check(workspace_id, action):
    if action not in ALLOWED:
        raise Refused("action not allowed")
    if not UUID.match(workspace_id or ""):
        raise Refused("bad workspace id")
    card = board.find_card(workspace_id)
    if not card:
        raise Refused("no such card; refreshed")
    if action not in card.get("actions", []):
        raise Refused(f"{action} isn't available on this card")
    if action != "clear_hold" and board.host_offline(card.get("host")):
        raise Refused(f"{card.get('host')} is offline: {action} can't be sent to it")
    if action == "reap" and card.get("worktree_kind", card.get("kind")) == "git_worktree":
        raise Refused("reap only removes sswts; a plain git worktree is removed by hand")
    if action in ("reap", "release") and not card["local"]:
        raise Refused(f"{action} runs on this Mac only")
    if action == "reap" and card.get("kind") in ("session", "worktree"):
        item = board.find_card(card.get("worktree_id") or card["id"])
        if not item or item.get("kind") != "worktree":
            raise Refused("no worktree for this card")
        if item.get("workspace_id") != workspace_of(item) or not item.get("path"):
            raise Refused("no reapable workspace")
        snap = C.cli_snapshot(host_of(item))
        # Recheck every workspace sibling as well as linked terminals in other workspaces.
        watched = {t["id"] for t in item.get("ws_terminals") or []}
        terms = [dict(t, agent=(t.get("agent") or {}).get("id"), state=(t.get("agent") or {}).get("state"))
                 for w in snap.get("workspaces", []) for t in w.get("terminals", [])
                 if w["id"] == workspace_of(item) or t["id"] in watched]
        fresh = dict(item, ws_terminals=terms, git=C.git_facts(item["path"], item["branch"], need_net_new=False))
        if not any(w["id"] == workspace_of(item) for w in snap.get("workspaces", [])) or not S.reap_ready(fresh):
            raise Refused("worktree gates changed; refreshed")
        return fresh
    return card


def run_action(workspace_id, action, payload):
    card = check(workspace_id, action)
    cmds, note = plan(card, action, payload)
    label = f"{action} {card['host']}/{card['project']}/{card['branch']}"
    if dry_run():
        for c in cmds:
            log(f"DRY {label}: {json.dumps(c)}")
        if action == "clear_hold":
            log(f"DRY {label}: {note}")
        return {"ok": True, "dryRun": True, "commands": cmds, "note": note}
    if action == "clear_hold":
        data = S.load_overrides()
        data.pop((card.get("manual") or {}).get("key"), None)
        S.save_overrides(data)
        log(f"{label}: {note}")
        board.refresh_soon()
        return {"ok": True, "commands": [], "note": note}
    outputs = []
    for i, c in enumerate(cmds):
        if action == "focus" and i:
            time.sleep(FOCUS_SETTLE_S)  # let the app switch workspaces before the pane is focused
        rc, out, err = C.run(c, timeout=SEND_TIMEOUT_S if action in ("send", "post_pr", "focus") else 300)
        log(f"{label}: {json.dumps(c)} -> {rc}")
        shown = (out + err).strip()[-2000:]
        outputs.append({"argv": c, "rc": rc, "out": scope_refusal(card, shown) if action == "reap" else shown})
        if rc != 0 and action == "focus" and i:
            continue  # the workspace is already in front; the pane step is best effort
        if rc != 0:
            board.refresh_soon()
            why = (err or out).strip()[:300]
            return {"ok": False, "error": f"{c[0]} failed ({rc}): {scope_refusal(card, why) if action == 'reap' else why}", "outputs": outputs}
    board.refresh_soon()
    return {"ok": True, "commands": cmds, "note": note, "outputs": outputs}


def preview(workspace_id, action):
    """What an action would run, and for Reap the live gate checklist (read-only)."""
    card = check(workspace_id, action)
    out = {"action": action, "dryRun": dry_run(), "workspace": card["name"], "branch": card["branch"]}
    if action == "reap":
        rc, stdout, err = C.run([PYTHON, REAP_PY, "--workspace", workspace_of(card), "--check"], timeout=90)
        line = next((ln for ln in stdout.splitlines() if ln.startswith("{")), None)
        try:
            res = json.loads(line) if line else None
        except ValueError:
            res = None
        gates = (res or {}).get("gates") or [["gate check ran", False, (err or stdout).strip()[-300:] or f"exit {rc}"]]
        out["gates"] = [[name, ok, detail if ok else scope_refusal(card, detail)] for name, ok, detail in gates]
        out["ok"] = bool(res and res.get("ok"))
        out["commands"] = [[PYTHON, REAP_PY, "--workspace", workspace_of(card)]]
        out["tabs"] = len(card.get("ws_terminals", card.get("terminals")) or [])
    else:
        try:
            out["commands"], out["note"] = plan(card, action, {}) if action not in ("send", "reply") else ([], action)
            out["ok"] = True
        except Refused as e:
            out.update(ok=False, error=str(e))
    return out

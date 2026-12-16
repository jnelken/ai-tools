"""Lifecycle stage for one sswt card: the ordered RULES table, Needs-Jake, overrides, actions.

A card is a plain dict built by collect.py (facts only). Everything here is a pure function
of that dict plus the overrides file, so the tests drive it with JSON fixtures.

Card keys read here: project, repo, branch, local (bool), pr (dict | None: state, isDraft,
body, autoMerge, reviewDecision, labels, baseRefName, checks), git (dict | None on remote
hosts: dirty, net_new, post_pr_marks), terminals ([{glyph, state}]), permission_request,
ask_user, decisions, plan.
"""
import json
import os
import re
import tempfile
import time

OVERRIDES = os.environ.get("SSWT_BOARD_OVERRIDES",
                           os.path.expanduser("~/.claude/state/sswt-board/overrides.json"))

# Display order (left to right / top to bottom).
COLUMNS = [
    ("orchestrating", "Orchestrating / unlinked"),
    ("planning", "Planning"),
    ("prepr", "Pre-PR"),
    ("implementing", "Implementing"),
    ("pr_open", "PR open"),
    ("postpr", "/post-pr running"),
    ("queued", "Queued for #pr-review"),
    ("posted", "Posted + auto-merge"),
    ("merged", "Merged"),
]
LABELS = dict(COLUMNS)

BADGE = "📣 **Posted to Slack**"
QUEUED = "<!-- pr-review-queued -->"
DEFERRED = "<!-- pr-review-deferred -->"
MAIN_BRANCHES = {"main", "master"}
# Sign-offs that stop a session on Jake: 🙏 hands-on, 🤷 blocked, and the retired 🛑.
NEEDS_JAKE = ("🙏", "🤷", "🛑")


NOT_TICKETS = {"PR", "RC", "UTF", "SHA", "ISO", "TOP", "PART", "STEP", "ROUND"}  # pr-1-2-api is not a ticket
TICKET = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,10}-\d{1,6})(?![0-9])")


def ticket_of(card):
    """'CON-1234' from the branch (jake/con-1234-slug), else the PR title, else the name; None if none."""
    for text in (card.get("branch"), (card.get("pr") or {}).get("title"), card.get("name")):
        for m in TICKET.finditer(text or ""):
            if m.group(1).split("-")[0].upper() not in NOT_TICKETS:
                return m.group(1).upper()
    return None


def pr_open(c):
    return bool(c.get("pr")) and c["pr"].get("state") == "OPEN"


def sub_pr(c):
    """A PR into a trunk branch rather than main: it skips #pr-review and goes straight to Merged."""
    return bool(c.get("pr")) and (c["pr"].get("baseRefName") or "main") not in MAIN_BRANCHES


SHELL_PROMPT = re.compile(r"^\S+@\S+:")  # zsh's idle-prompt tab title; copied from automations/reap-sswts/reap.py


def busy_tab(t):
    """reap.py's busy gate: an agent working, starting or blocked, or a plain tab running a
    command (its title isn't the idle shell prompt)."""
    if t.get("agent"):
        return t.get("state") in ("working", "starting", "blocked")
    return not SHELL_PROMPT.match(t.get("title") or "")


def reap_ready(card):
    """Reap is offered (and counted) only when reap.py's local gates would pass: an sswt on
    this Mac, Merged, a clean worktree, and no busy tab. reap.py still re-checks the PR."""
    return (card.get("column") == "merged" and bool(card.get("local")) and card.get("worktree_kind", card.get("kind")) != "git_worktree"
            and (card.get("kind") != "session" or card.get("reap_rep"))
            and (card.get("kind") not in ("session", "worktree") or (card.get("pr") or {}).get("state") == "MERGED")
            and (card.get("git") or {}).get("dirty") is False
            and not any(busy_tab(t) for t in card.get("ws_terminals", card.get("terminals")) or []))


def internal_tools(c):
    return (c.get("repo") or "").endswith("/internal-tools") or c.get("project") == "internal-tools"


def body(c):
    return (c.get("pr") or {}).get("body") or ""


def labels(c):
    return set((c.get("pr") or {}).get("labels") or [])


def git(c):
    return c.get("git") or {}


# First match wins. Jake can reorder or redefine columns here.
RULES = [
    ("orchestrating", lambda c: c.get("role") in ("orchestrator", "unlinked")),
    ("merged", lambda c: bool(c.get("pr")) and c["pr"].get("state") == "MERGED"),
    ("posted", lambda c: pr_open(c) and not sub_pr(c)
        and (BADGE in body(c) or (not internal_tools(c) and bool(c["pr"].get("autoMerge"))))),
    ("queued", lambda c: pr_open(c) and not sub_pr(c)
        and (QUEUED in body(c) or (internal_tools(c) and "merge-queued" in labels(c)))),
    ("postpr", lambda c: c.get("git") is not None and bool(git(c).get("post_pr_marks"))
        and (not c.get("pr") or pr_open(c))),
    ("pr_open", pr_open),
    # A remote host's disk is out of reach, so its no-PR workspaces can't be split into 1 / 2.
    ("prepr", lambda c: c.get("git") is None),
    ("implementing", lambda c: bool(git(c).get("dirty")) or git(c).get("net_new") in ("net-new", "conflicts")),
    ("planning", lambda c: True),
]


def classify(card):
    for column, rule in RULES:
        if rule(card):
            return column
    return "planning"


def strip_vs(s):
    return (s or "").replace("\ufe0f", "")


def needs_jake(card):
    """Reasons this card waits on Jake (empty list = not waiting)."""
    why = []
    terms = card.get("terminals") or []
    stopped = [g for g in (strip_vs(t.get("glyph")) for t in terms) if g in NEEDS_JAKE]
    if stopped:
        why.append(stopped[0] + " in the tab title")
    if any(t.get("state") == "blocked" for t in terms):
        why.append("agent blocked")
    if card.get("turn_failed"):
        why.append("turn failed: " + card["turn_error"] if card.get("turn_error") else "turn failed")
    if card.get("permission_request"):
        why.append("permission prompt")
    if card.get("ask_user"):
        why.append("question dialog")
    if (card.get("pr") or {}).get("reviewDecision") == "CHANGES_REQUESTED" and pr_open(card):
        why.append("changes requested")
    if (card.get("decisions") or {}).get("questions"):
        why.append("decisions pending")
    return why


# ── overrides ────────────────────────────────────────────────────────────────

def column_id(name):
    """'PR open', 'pr_open' or 'pr-open' -> 'pr_open'; None if unknown."""
    key = (name or "").strip().lower()
    for cid, label in COLUMNS:
        if key in (cid, cid.replace("_", "-"), label.lower()):
            return cid
    return None


def resolve_override(derived, ov, now, complete=True):
    """(column, override_or_None, change). change is None, 'drop' or 'fill'.

    The override holds until the derived stage moves off `derived_at_set`, or its TTL
    passes. A null `derived_at_set` (the CLI couldn't know it) is filled from this poll.
    Incomplete data (a host or gh down) never counts as the stage changing."""
    if not ov:
        return derived, None, None
    exp = ov.get("expires_at")
    if exp is not None and now >= exp:
        return derived, None, "drop"
    if ov.get("derived_at_set") is None:
        if not complete:
            return ov["column"], ov, None
        return ov["column"], dict(ov, derived_at_set=derived), "fill"
    if complete and derived != ov["derived_at_set"]:
        return derived, None, "drop"
    return ov["column"], ov, None


def match_override(overrides, card):
    """Session id, terminal id, worktree workspace id, linked branch, then name."""
    workspace = card.get("workspace") or {}
    ws_key = card.get("workspace_id") if ((card.get("kind") == "worktree" and card.get("worktree_kind") == "sswt") or workspace.get("type") == "worktree") else None
    branch = card.get("branch") if card.get("role") not in ("unlinked", "orchestrator") else None
    for key in (card.get("session"), card.get("id"), ws_key, branch, card.get("name")):
        if key and key in overrides:
            return key, overrides[key]
    return None, None


def load_overrides(path=None):
    try:
        with open(path or OVERRIDES) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_overrides(data, path=None):
    path = path or OVERRIDES
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".overrides.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def new_override(column, reason=None, ttl_s=None, now=None):
    now = now if now is not None else time.time()
    return {"column": column, "reason": reason, "set_at": now, "derived_at_set": None,
            "expires_at": now + ttl_s if ttl_s else None}


# ── actions and chips ────────────────────────────────────────────────────────

def primary_state(card):
    states = [t.get("state") for t in card.get("terminals") or [] if t.get("state")]
    for s in ("blocked", "working", "starting", "idle"):
        if s in states:
            return s
    return None


def actions_for(card):
    """Allowed actions, primary first. Allowlisted again server-side before anything runs."""
    acts = []
    col = card.get("column")
    if card.get("needs_jake"):
        acts.append("focus")
    if card.get("role") in ("orchestrator", "unlinked"):
        return ["focus"] + (["send"] if (card.get("decisions") or {}).get("questions") and card.get("decisions_terminal") else [])
    if card.get("manual"):
        acts.append("clear_hold")
    if reap_ready(card):
        acts.append("reap")
    if col == "queued" and card.get("local") and (not internal_tools(card) or QUEUED in body(card)):
        acts.append("release")
    if (col == "implementing" and primary_state(card) == "idle" and card.get("agent_terminal")
            and (card.get("kind") not in ("session", "worktree") or (card.get("role") == "worker"
                 and (card.get("link") or {}).get("confidence") in ("certain", "high")))):
        acts.append("post_pr")
    if (card.get("decisions") or {}).get("questions") and card.get("decisions_terminal"):
        acts.append("send")
    if card.get("pr") and card["pr"].get("url"):
        acts.append("open_pr")
    if card.get("preview_url"):
        acts.append("open_preview")  # a link, like open_pr: nothing to POST
    if "focus" not in acts:
        acts.append("focus")
    return acts


def chips(card):
    """[(label, tone)] for the card's chip row. Tones: m muted, g green, r red, a amber, b blue, p purple."""
    out = [(card.get("project") or "no repo", "m")]
    if card.get("worktree_kind", card.get("kind")) == "git_worktree":
        out.append(("git worktree", "b"))
    if card.get("agent_worktree"):  # which kind of short-lived session this is, and its agent
        out.append((f"{card.get('agent_wt_kind') or 'agent'} worktree" + (f" · {card['agent']}" if card.get("agent") else ""), "a"))
    if not card.get("local"):
        out.append((card.get("host") or "remote", "p"))
    pr = card.get("pr")
    if pr:
        out.append((f"#{pr.get('number')}", "m"))
        if pr.get("isDraft") and pr.get("state") == "OPEN":
            out.append(("draft", "m"))
        ci = pr.get("checks")
        if ci and pr.get("state") == "OPEN":
            out.append(({"pass": "CI ✓", "fail": "CI ✗", "pending": "CI …"}[ci], {"pass": "g", "fail": "r", "pending": "a"}[ci]))
        rd = pr.get("reviewDecision")
        if rd == "APPROVED":
            out.append(("approved", "g"))
        elif rd == "CHANGES_REQUESTED" and pr.get("state") == "OPEN":
            out.append(("changes requested", "r"))
        if sub_pr(card):
            out.append((f"→ {pr.get('baseRefName')}", "b"))
        if DEFERRED in (pr.get("body") or ""):
            out.append(("4 PM", "a"))
        if pr.get("autoMerge") and pr.get("state") == "OPEN":
            out.append(("auto-merge", "b"))
    elif card.get("closed_pr"):
        out.append((f"closed #{card['closed_pr']}", "m"))
    if card.get("pr_unknown"):
        out.append(("PR ?", "a"))
    g = card.get("git") or {}
    if g.get("dirty"):
        out.append(("dirty", "a"))
    if g.get("net_new") == "conflicts":
        out.append(("conflicts", "r"))
    if card.get("plan") and card.get("column") in ("planning", "prepr"):
        out.append(("plan", "b"))
    if card.get("manual"):
        out.append(("✋ manual", "p"))
    return out

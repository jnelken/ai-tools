#!/usr/bin/env python3
"""Keep the Superset terminal tab named after the work in it.

Wired as a UserPromptSubmit and Stop hook for Claude Code and Codex. On the
first prompt of a session it derives a kebab slug from the prompt and names
the tab "<slug>"; every later prompt clears the glyph (Paradev's own tab
spinner shows the turn is running); every Stop puts the sign-off glyph from
the final assistant line in front (🙏 🤷 ⚠️ 🟡 🟢 ⬜ 🏁 ⛏️, see
instructions/providers/claude-development.md), or leaves the bare name when
there is none. Retired glyphs from sessions started before the change are
mapped to their successors. A name Jake typed in the app's rename dialog is
kept as the base; only the glyph changes.

The write goes to the Superset host service's loopback tRPC `terminal.rename`
(unsupported internal API, Superset ≥1.35; see memory note
superset-terminal-rename-local-trpc). Endpoint + bearer token come from
~/.superset/host/<orgId>/manifest.json, read at call time because the env's
SUPERSET_HOST_AGENT_HOOK_URL goes stale when the host restarts.

Always exits 0 and prints nothing on success: UserPromptSubmit stdout is
injected into the agent's context and Stop stdout is parsed as a decision.

    superset-tab-title.py --event prompt|stop [--harness claude|codex]

Env:
  SUPERSET_TAB_TITLE_DRY_RUN=1   print the title it would set, skip the write
  SUPERSET_TAB_TITLE_DEBUG=path  append raw stdin + decisions to that file
  SUPERSET_TAB_TITLE_STATE_DIR   override ~/.cache/superset-tab-title
"""

import json
import os
import re
import sys

from superset_tab_title_io import (
    debug, read_stdin, extract_prompt, last_assistant_entry, final_text_and_tool,
    claude_session_name, manifests, trpc, current_custom_title, rename,
    state_path, load_state, save_state,
)

FE0F = "\ufe0f"
BLOCKED = "\U0001f937"  # 🤷 — also what a turn ending on a blocking dialog gets
SIGNOFF = ["\U0001f64f", BLOCKED, "⚠", "\U0001f7e1", "\U0001f7e2", "⬜", "\U0001f3c1", "⛏"]
# Retired sign-offs (🛑 ⏳ 💡 ✅ 💬) from sessions started before the change.
LEGACY = {"\U0001f6d1": BLOCKED, "⏳": "\U0001f7e2", "\U0001f4a1": "\U0001f3c1",
          "✅": "\U0001f3c1", "\U0001f4ac": "\U0001f3c1"}
# Old in-progress / no-sign-off marks, stripped from titles but never written.
OLD_MARKS = ["◐", "◑", "○"]
GLYPH_CHARS = set(SIGNOFF + list(LEGACY) + OLD_MARKS + [FE0F])
BLOCKING_TOOLS = {"AskUserQuestion", "ExitPlanMode"}
STOPWORDS = set(
    """a an and another are at be been being can could did do does doing for
    from get got here how i implement implemented implementing in into is it
    its just let lets make making may me might must my of on or our please
    push shall should that the then there these this those to us use using
    was we were what when where why will with within would you your again
    now s re ve ll d t m""".split()
)
MAX_SLUG_WORDS = 5
MAX_SLUG_LEN = 32
TIMEOUT = 2.0


# ── input ────────────────────────────────────────────────────────────────────


# ── title pieces ─────────────────────────────────────────────────────────────


def signoff_glyphs(text):
    """The sign-off glyph leading the last non-blank line, e.g. '🤷', or ''.

    One glyph only: a legacy combo like '⏳💡' keeps its primary, and a retired
    glyph is mapped to its successor. ⚠ and ⛏ keep their FE0F.
    """
    lines = [ln.rstrip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln.strip()]
    if not lines:
        return ""
    line = re.sub(r"^[—–-]\s*", "", lines[-1].strip())
    first = line[:1]
    glyph = LEGACY.get(first, first)
    if glyph not in SIGNOFF:
        return ""
    return glyph + FE0F if glyph in ("⚠", "⛏") else glyph


def split_glyph(title):
    """'🟢 foo' -> ('🟢', 'foo'); 'foo' -> ('', 'foo')."""
    i = 0
    while i < len(title) and title[i] in GLYPH_CHARS:
        i += 1
    return title[:i], title[i:].strip()


def slugify(text):
    text = text.lower()
    text = re.sub(r"[^\x00-\x7f]+", " ", text)
    text = re.sub(r"[`\"']", "", text)
    text = re.sub(r"[^a-z0-9-]+", " ", text)
    words = []
    for word in text.split():
        word = re.sub(r"-{2,}", "-", word.strip("-"))
        if not word or word in STOPWORDS:
            continue
        words.append(word)
        if len(words) == MAX_SLUG_WORDS:
            break
    if not words:
        return ""
    slug = "-".join(words)
    while len(slug) > MAX_SLUG_LEN and len(words) > 2:
        words.pop()
        slug = "-".join(words)
    if len(slug) > MAX_SLUG_LEN:
        slug = slug[:MAX_SLUG_LEN].rstrip("-")
    return slug


def fallback_slug(cwd):
    branch = ""
    try:
        import subprocess

        branch = subprocess.run(
            ["git", "-C", cwd or os.getcwd(), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=TIMEOUT,
        ).stdout.strip()
    except Exception:
        branch = ""
    if not branch or branch == "HEAD":
        branch = os.path.basename((cwd or os.getcwd()).rstrip("/"))
    return slugify(branch)


# ── host service ─────────────────────────────────────────────────────────────


# ── state ────────────────────────────────────────────────────────────────────


# ── main ─────────────────────────────────────────────────────────────────────


def mirror_claude_name(harness, session_id, base, ours, data):
    """Claude's session name to use as the tab's base, or ''.

    A `/rename` ("user") always wins, including over a name typed in Superset's
    dialog. Claude's own "auto" title replaces our slug but not a manual name.
    A `/rename <name>` prompt is honoured immediately, before Claude Code has
    written the sessions file.
    """
    if harness != "claude":
        return ""
    manual = bool(base) and base != ours
    prompt = extract_prompt(data)
    m = re.match(r"^/rename\s+(.+?)\s*$", prompt or "")
    if m:
        return m.group(1)
    name, source = claude_session_name(session_id)
    if not name:
        return ""
    if source == "hook":
        # Keep a human's tab name while exposing the PR tag to remote snapshots.
        tagged = re.match(r"^[\w.-]+(?:/[\w.-]+)?#\d+\s+(.+)$", base)
        if tagged:
            return name + " " + tagged.group(1)
        return name + " " + base if manual else name
    if source == "user" or not manual:
        return name
    return ""


def decide(event, harness, data, existing, state):
    """Return (new_title or None, new_state). Pure, so tests can cover it."""
    # No session key in the payload (Codex shape unverified): one terminal is one session.
    raw_session = str(data.get("session_id") or data.get("resourceId") or data.get("resource_id") or "")
    session_id = raw_session or os.environ.get("SUPERSET_TERMINAL_ID", "")
    glyph, base = split_glyph(existing or "")
    ours = state.get("slug", "")
    new_state = dict(state)

    pinned = state.get("session_id", "")
    # Unknown (no id in the payload) is not foreign; only a different id is.
    foreign = bool(pinned) and bool(raw_session) and raw_session != pinned
    if event == "prompt":
        # Codex sub-agents (spawned agents, the memory-writing agent) run hooks
        # inside the parent's terminal with their own session_id: ignore them
        # once the tab is named, else every sub-agent re-slugs the tab. Claude
        # sub-agents never fire UserPromptSubmit, so a new id there is a real
        # new session (resume, /clear) and re-slugs.
        if harness == "codex" and foreign and base:
            return None, new_state
        same_session = session_id and not foreign
        manual = base and base != ours  # a name we didn't set: keep it
        mirrored = mirror_claude_name(harness, raw_session, base, ours, data)
        if mirrored:
            slug = new_state["slug"] = mirrored
        elif manual or (base and same_session):
            slug = base
        else:
            slug = slugify(extract_prompt(data)) or fallback_slug(data.get("cwd", "")) or base
            if not slug:
                return None, new_state
            new_state["slug"] = slug
        if session_id:
            new_state["session_id"] = session_id
        return slug, new_state  # bare name: Paradev's tab spinner shows the turn running

    # stop
    if foreign:
        return None, new_state  # a sub-agent finishing is not the session finishing
    mirrored = mirror_claude_name(harness, raw_session, base, ours, data)
    if mirrored:
        base = new_state["slug"] = mirrored  # Claude's auto name often lands after turn 1
    if not base:
        return None, new_state  # nothing was ever named; a stop alone names nothing
    text, tool = final_text_and_tool(data)
    if not text.strip() and not tool:
        # No information about how the turn ended. Claude: a transcript hiccup,
        # leave it. Codex: may be its normal Stop payload, so show the bare name.
        if harness != "codex":
            return None, new_state
        return base, new_state
    run = signoff_glyphs(text)
    if not run and tool in BLOCKING_TOOLS:
        run = BLOCKED  # a dialog is waiting on Jake
    # No sign-off: nothing re-asks for one, so leave the bare name.
    return (run + " " + base) if run else base, new_state


def main(argv):
    event = "prompt"
    harness = "claude"
    set_title = None
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--event" and args:
            event = args.pop(0)
        elif a == "--harness" and args:
            harness = args.pop(0)
        elif a == "--set" and args:
            set_title = args.pop(0).strip()  # direct rename, e.g. from a skill; keeps the glyph
    terminal_id = os.environ.get("SUPERSET_TERMINAL_ID", "")
    workspace_id = os.environ.get("SUPERSET_WORKSPACE_ID", "")
    if not terminal_id or not workspace_id:
        return 0

    if set_title is not None:
        dry = os.environ.get("SUPERSET_TAB_TITLE_DRY_RUN") == "1"
        spath = state_path(terminal_id)
        state = load_state(spath) if spath else {}
        existing = os.environ.get("SUPERSET_TAB_TITLE_EXISTING", "") if dry else (current_custom_title(terminal_id, workspace_id)[0] or state.get("last_title", ""))
        glyph, _ = split_glyph(existing or "")
        title = (glyph + " " + set_title).strip() if set_title else ""
        if dry:
            sys.stdout.write(title + "\n")
        elif not rename(terminal_id, workspace_id, title):
            return 0
        state.update({"slug": set_title, "last_title": title})
        save_state(spath, state)
        return 0

    data, raw = read_stdin()
    debug("event=%s harness=%s terminal=%s stdin=%s" % (event, harness, terminal_id, raw.strip()[:2000]))
    if not data:
        return 0  # empty or malformed payload: nothing to name the tab after

    dry = os.environ.get("SUPERSET_TAB_TITLE_DRY_RUN") == "1"
    spath = state_path(terminal_id)
    state = load_state(spath) if spath else {}

    if dry:
        existing = os.environ.get("SUPERSET_TAB_TITLE_EXISTING", "")
        preferred = None
    else:
        existing, preferred = current_custom_title(terminal_id, workspace_id)
        if existing is None:
            # Host unreachable or terminal unknown; fall back to what we last set.
            existing = state.get("last_title", "")

    title, new_state = decide(event, harness, data, existing, state)
    if title is None or title == existing:
        save_state(spath, new_state)
        return 0
    if dry:
        sys.stdout.write(title + "\n")
    elif not rename(terminal_id, workspace_id, title, preferred):
        return 0
    new_state["last_title"] = title
    save_state(spath, new_state)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 — never block a prompt or a stop
        debug("crashed: %r" % (exc,))
        sys.exit(0)

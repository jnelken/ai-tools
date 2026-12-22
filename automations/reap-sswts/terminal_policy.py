"""Local terminal proof for reaping. Unknown, partial and conflicting evidence blocks."""
import datetime as dt
import glob
import json
import os
import re
import sqlite3

TAIL_BYTES = 2 * 1024 * 1024
SHELL_PROMPT = re.compile(r"^\S+@\S+:")
STATUS_FOOTERS = {
    'codex': re.compile(r'^(?:(?:[Gg][Pp][Tt]-\S+) (?:minimal|low|medium|high|xhigh|max|ultra)'
                        r'(?:\s+·.*)?|(?:← for agents\s+·\s+)?\? for shortcuts(?:\s+.*)?'
                        r'|[0-9]+% context left(?:\s+.*)?|[─━]+)$'),
    'claude': re.compile(r'^(?:[─━]+|🤖\s+.*|⽊(?:\s+|U/).*|🧠 Context\s+.*|🚀 Usage 5H\s+.*'
                         r'|⭐ Usage 7D\s+.*|⏵⏵?\s+(?:bypass permissions|accept edits) on '
                         r'\(shift\+tab to cycle\)(?:\s+·\s+PR #\d+)?)$'),
}
# Right-aligned prompt segments: an optional exit status (`х 254`, `✘ TERM`), the last
# command's duration (`19s`, `10d 1h 19m 21s`) and the clock.
SHELL_RIGHT_PROMPT = re.compile(r'\s{2,}(?:\S\s+(?:\d+|[A-Z]+)\s+)?(?:\d+[dhms]\s*)*\s*\d{2}:\d{2}:\d{2}(?: [AP]M)?$')


def epoch(value):
    try:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return None


def host_dbs(home):
    return sorted({os.path.realpath(p) for base in ('.paradev', '.superset')
                   for p in glob.glob(os.path.join(home, base, 'host', '*', 'host.db'))})


def bindings(home):
    out = {}
    for db in host_dbs(home):
        try:
            with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
                conn.row_factory = sqlite3.Row
                rows = [dict(r) for r in conn.execute('select * from terminal_agent_bindings')]
        except sqlite3.Error as exc:
            raise ValueError(f'terminal bindings unreadable: {exc}') from exc
        for row in rows:
            term = row['terminal_id']
            if term in out and out[term] != row:
                raise ValueError(f'conflicting bindings for terminal {term}')
            out[term] = row
    return out


def dormant_tabs(home, ws_id, listed_ids, bind):
    """Tabs Paradev still holds open for a workspace but has no live terminal for.

    After the GUI restarts it reattaches only some tabs. The rest stay in the pane layout
    with no PTY, absent from `snapshot` and `terminals list`, until Jake visits the pane,
    which runs the agent's `--resume`. host.db keeps them as `status='active'` rows. A
    missing table or column is unknown state, never "no tabs".
    """
    rows = {}
    for db in host_dbs(home):
        try:
            with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
                found = conn.execute(
                    "select id, custom_title from terminal_sessions where origin_workspace_id = ? "
                    "and status = 'active' and dispose_requested_at is null", (ws_id,)).fetchall()
        except sqlite3.Error as exc:
            raise ValueError(f'terminal sessions unreadable: {exc}') from exc
        for tid, title in found:
            rows[tid] = dict(id=tid, title=title, dormant=True)
    listed = set(listed_ids)
    # A tab already resumed into a live terminal is that terminal, not a second tab.
    return [t for tid, t in sorted(rows.items()) if tid not in listed
            and (bind.get(tid) or {}).get('resumed_into_terminal_id') not in listed]


def transcript_path(binding, provider, home):
    path, sid = binding.get('transcript_path'), binding.get('agent_session_id')
    if not path and sid:
        pattern = (os.path.join(home, '.claude', 'projects', '*', f'{sid}.jsonl') if provider == 'claude'
                   else os.path.join(home, '.codex', 'sessions', '*', '*', '*', f'*{sid}.jsonl'))
        hits = glob.glob(pattern)
        path = hits[0] if len(hits) == 1 else None
    if not path or not os.path.isfile(path):
        raise ValueError('no bound transcript; restore the exact terminal binding')
    return path


def transcript(path, provider, session=None):
    """Return final text and last activity only after a provably completed turn."""
    entries = []
    with open(path, 'rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        if size > TAIL_BYTES:
            stream.seek(size - TAIL_BYTES)
            stream.readline()
        for raw in stream:
            if raw.strip():
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise ValueError('invalid transcript entry')
                entries.append(row)
    text, when, complete = '', None, False
    for row in entries:
        kind, payload = row.get('type'), row.get('payload') or {}
        if not isinstance(payload, dict):
            raise ValueError('invalid transcript payload')
        if provider == 'claude':
            # An idle session can auto-compact after its last turn. The summary row is
            # bookkeeping, not input; the pre-compaction rows still hold the final reply.
            if row.get('isSidechain') or row.get('isMeta') or row.get('isCompactSummary'):
                continue
            if session and row.get('sessionId') and row['sessionId'] != session:
                raise ValueError('transcript session differs from terminal binding')
            if kind not in ('user', 'assistant'):
                continue
            when = epoch(row.get('timestamp'))
            msg = row.get('message') or {}
            content = msg.get('content') or []
            text = '\n'.join(b.get('text', '') for b in content
                             if isinstance(b, dict) and b.get('type') == 'text')
            complete = (kind == 'assistant' and bool(text.strip())
                        and msg.get('stop_reason') == 'end_turn'
                        and not any(b.get('type') == 'tool_use' for b in content if isinstance(b, dict)))
        else:
            if kind == 'session_meta' and session and payload.get('id') != session:
                raise ValueError('transcript session differs from terminal binding')
            subtype = payload.get('type')
            if kind == 'response_item':
                when, complete = epoch(row.get('timestamp')), False
                if subtype == 'message' and payload.get('role') == 'assistant':
                    text = '\n'.join(b.get('text', '') for b in payload.get('content', [])
                                     if isinstance(b, dict) and b.get('type') in ('output_text', 'text'))
                    # A commentary message is never a completed turn, even if followed by an abort.
                    if payload.get('phase') not in ('final_answer', 'final', None):
                        text = ''
                else:
                    text = ''
            elif kind == 'event_msg':
                if subtype in ('task_complete', 'turn_complete'):
                    complete = bool(text.strip())
                    when = epoch(row.get('timestamp'))
                elif subtype in ('task_started', 'turn_started', 'user_message', 'turn_aborted',
                                 'task_failed', 'agent_reasoning', 'agent_message'):
                    when, complete, text = epoch(row.get('timestamp')), False, ''
    if not complete or when is None:
        raise ValueError('transcript has an incomplete turn or pending input; finish the turn first')
    return text, max(when, os.path.getmtime(path))



def last_prompt_at(path, provider):
    """Epoch of the newest prompt typed into the session (Jake's or any injected text), or 0.

    Tool results, meta rows and compaction summaries are not prompts. Anything else a
    person or tool wrote into the conversation counts, so it errs toward holding the tab.
    """
    newest = 0.0
    with open(path, 'rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        if size > TAIL_BYTES:
            stream.seek(size - TAIL_BYTES)
            stream.readline()
        for raw in stream:
            if not raw.strip():
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError('invalid transcript entry')
            if provider == 'claude':
                if (row.get('type') != 'user' or row.get('isSidechain') or row.get('isMeta')
                        or row.get('isCompactSummary')):
                    continue
                content = (row.get('message') or {}).get('content')
                if isinstance(content, list) and all(isinstance(b, dict) and b.get('type') == 'tool_result'
                                                     for b in content):
                    continue
            elif not (row.get('type') == 'event_msg'
                      and (row.get('payload') or {}).get('type') == 'user_message'):
                continue
            when = epoch(row.get('timestamp'))
            if when is None:
                raise ValueError('transcript prompt has no timestamp')
            newest = max(newest, when)
    return newest

def reconcile(snapshot, listed, ws_id):
    """Join exact IDs; missing snapshot is never an empty terminal list."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('terminals'), list):
        raise ValueError('workspace terminal snapshot missing')
    if not isinstance(listed, dict) or not isinstance(listed.get('sessions'), list):
        raise ValueError('terminal list missing sessions')
    def index(rows, key):
        result = {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get(key), str) or row[key] in result:
                raise ValueError('terminal IDs missing or duplicated')
            result[row[key]] = row
        return result
    snap, live = index(snapshot['terminals'], 'id'), index(listed['sessions'], 'terminalId')
    if set(snap) - set(live):
        raise ValueError('snapshot terminal missing from terminals list; refresh host state')
    terms = []
    for tid, entry in live.items():
        if entry.get('workspaceId', ws_id) != ws_id:
            raise ValueError('terminal workspace identity changed')
        # Cross-host queue transport leaves a short, exited auxiliary terminal.
        if entry.get('exited') is True:
            continue
        if tid not in snap:
            raise ValueError('live terminal missing from snapshot; refresh host state')
        term = dict(snap[tid])
        term['title'] = term.get('title') or entry.get('title')
        for key in ('pendingInput', 'pending_input', 'queuedInput'):
            if entry.get(key):
                term[key] = entry[key]
        term['_listed_title'] = entry.get('title')
        term['_custom_title'] = entry.get('customTitle')
        terms.append(term)
    return terms


def empty_prompt(screen, provider=None):
    """The CLI exposes rendered text, not an input buffer. Require a known empty prompt."""
    if not isinstance(screen, dict) or not isinstance(screen.get('text'), str):
        return False
    if any(screen.get(k) for k in ('pendingInput', 'pending_input', 'queuedInput')):
        return False
    lines = screen['text'].splitlines()
    if provider:
        prompts = [i for i, line in enumerate(lines) if re.match(r'^\s*[›❯>]($|\s)', line)]
        if not prompts:
            return False
        prompt = lines[prompts[-1]].strip()
        placeholders = ('› Ask Codex to do anything',) if provider == 'codex' else ()
        if prompt not in ('›', '❯', '>', *placeholders):
            return False
        # Multiline drafts can start below an empty first prompt line. Ignore
        # only known UI footers; an unfamiliar continuation is pending input.
        footer = STATUS_FOOTERS[provider]
        below = [line.strip() for line in lines[prompts[-1] + 1:] if line.strip()]
        # Claude closes its input box with a rule; anything between is a typed continuation.
        if provider == 'claude' and below and not re.fullmatch(r'[─━]+', below[0]):
            return False
        return all(footer.fullmatch(line) for line in below)
    lines = [line.rstrip() for line in lines if line.strip()]
    if not lines:
        return False
    last = SHELL_RIGHT_PROMPT.sub('', lines[-1])
    return bool(re.search(r'(?:^|\s|\S@\S)[^\n]*[$%#❯]\s*$', last))


def idle_shell(screen):
    """An empty shell prompt the shell itself drew: the right-aligned clock segment is
    only rendered while the shell waits for input, so program output ending in `%` or
    `$` cannot pass for it."""
    if not empty_prompt(screen):
        return False
    lines = [line.rstrip() for line in screen['text'].splitlines() if line.strip()]
    return bool(SHELL_RIGHT_PROMPT.search(lines[-1]))


# Only ⛏️ says nothing is left (🏁 may carry follow-ups); a headless worker says it
# with SUPERSET_WORKER_DONE. The retired ✅ and 💬, from sessions started before
# the glyph change, meant nothing pending. Any other last line, including one with
# no sign-off, keeps the tab.
REAPABLE = ('⛏', 'SUPERSET_WORKER_DONE', '✅', '💬')


def settled(text, last_line):
    """True when the final message leaves nothing that must be settled first.

    A `❖ Decisions` block normally keeps the tab. Under ⛏️ the questions are optional
    and droppable by definition (nothing is left that needs this context), so the
    block alone no longer blocks a reap. SUPERSET_WORKER_BLOCKED always does.
    """
    if 'SUPERSET_WORKER_BLOCKED' in text or not last_line.startswith(REAPABLE):
        return False
    return '❖ Decisions' not in text or last_line.startswith('⛏')


# Sign-offs a session writes while its merge is still pending: something else (the watch,
# the flusher) carries it from there. 🙏 🤷 ⚠️ 🟡 owe Jake something and never release.
MERGE_PENDING = ('🟢', '⏳', '🏁')


def watch_released(tid, path, provider, watcher, text, last_line):
    """A merge watch registered from this tab (`jobs.py submit --watch --current`) speaks for
    it: once the PR merged, a pre-merge 🟢/⏳/🏁 sign-off no longer holds the tab, provided
    the reply carries no Decisions block or worker block and nothing was typed into the
    session after the watch was registered."""
    if not watcher or watcher[0] != tid or not last_line.startswith(MERGE_PENDING):
        return False
    if '❖ Decisions' in text or 'SUPERSET_WORKER_BLOCKED' in text:
        return False
    return last_prompt_at(path, provider) < watcher[1]


def classify_dormant(term, bind, home, now, grace, caller=None, watcher=None):
    """A dormant tab is judged on its transcript, the same evidence as a live one.

    No PTY means no screen to read and no live state, so the bound transcript is the
    only proof. Paradev resumes a bound session when its pane is visited, so anything
    short of a finished, reapable sign-off keeps the workspace. Only an untitled tab with
    no agent binding has nothing to resume.
    """
    tid, binding = term['id'], bind.get(term['id'])
    if not binding:
        if term.get('title'):
            raise ValueError(f'dormant tab {tid} {term["title"]!r} has no agent binding; visit or close it')
        return 'shell', None
    provider = binding.get('agent_id')
    if provider not in ('claude', 'codex'):
        raise ValueError(f'dormant tab {tid} has an unknown agent')
    try:
        path = transcript_path(binding, provider, home)
        text, when = transcript(path, provider, binding.get('agent_session_id'))
    except ValueError as exc:
        raise ValueError(f'dormant {provider} tab {tid} is resumable: {exc}') from exc
    if tid == caller:
        return 'caller', 'explicit caller terminal (dormant)'
    last_line = text.strip().splitlines()[-1].strip()
    if not settled(text, last_line) and not watch_released(tid, path, provider, watcher, text, last_line):
        raise ValueError(f'dormant {provider} tab {tid} is resumable and not signed off reapable; '
                         'visit it to settle it first')
    if now - when < grace:
        raise ValueError(f'dormant tab {tid} active within grace period')
    return 'reapable', last_line


def classify(term, bind, home, now, grace, read_screen, caller=None, watcher=None):
    tid = term['id']
    if term.get('dormant'):
        return classify_dormant(term, bind, home, now, grace, caller, watcher)
    if tid == caller:
        return 'caller', 'explicit caller terminal'
    if any(term.get(k) for k in ('pendingInput', 'pending_input', 'queuedInput')):
        raise ValueError(f'terminal {tid} has pending input')
    agent = term.get('agent')
    if not agent:
        titles = [term.get('title'), term.get('_listed_title')]
        custom = term.get('_custom_title')
        if custom and all(title in (None, custom) for title in titles):
            # An agent, a hook or Jake renamed the tab. Paradev shows that name instead of
            # the shell's own title and keeps it after the agent exits, so the title says
            # nothing about the foreground. Only the shell's own idle prompt proves it empty.
            if not idle_shell(read_screen(tid)):
                raise ValueError(f'renamed tab {tid} {custom!r} is not at an idle shell prompt')
            return 'shell', None
        if not titles[0] or any(title and not SHELL_PROMPT.match(title) for title in titles):
            raise ValueError(f'other tab not reapable: non-agent tab {titles[0]!r}')
        if not empty_prompt(read_screen(tid)):
            raise ValueError(f'shell terminal {tid} has input or an unknown prompt')
        return 'shell', None
    if not isinstance(agent, dict) or agent.get('id') not in ('claude', 'codex'):
        raise ValueError(f'terminal {tid} has an unknown agent')
    provider = agent['id']
    if agent.get('state') != 'idle':
        raise ValueError(f'terminal {tid}: {provider} {agent.get("state", "unknown")}')
    binding = bind.get(tid)
    if not binding or binding.get('agent_id', provider) != provider or binding.get('ended_at'):
        raise ValueError(f'terminal {tid} has no matching live provider binding')
    path = transcript_path(binding, provider, home)
    text, when = transcript(path, provider, binding.get('agent_session_id'))
    last_line = text.strip().splitlines()[-1].strip()
    if not settled(text, last_line) and not watch_released(tid, path, provider, watcher, text, last_line):
        raise ValueError(f'terminal {tid} has an active follow-up or pending decision; settle it first')
    if now - when < grace:
        raise ValueError(f'terminal {tid} active within grace period')
    screen = read_screen(tid)
    # An agent that was killed or exited leaves the tab at an empty shell prompt; nothing
    # can be typed into it, so its settled transcript is the whole story.
    if not empty_prompt(screen, provider) and not empty_prompt(screen):
        raise ValueError(f'terminal {tid} has pending input or an unknown prompt')
    return 'reapable', last_line

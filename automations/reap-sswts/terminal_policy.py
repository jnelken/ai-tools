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
    'claude': re.compile(r'^(?:[─━]+|🤖\s+.*|⽊\s+.*|🧠 Context\s+.*|🚀 Usage 5H\s+.*'
                         r'|⭐ Usage 7D\s+.*|⏵⏵?\s+(?:bypass permissions|accept edits) on '
                         r'\(shift\+tab to cycle\))$'),
}
SHELL_RIGHT_PROMPT = re.compile(r'\s{2,}(?:(?:\d+[hms])+\s+)?\d{2}:\d{2}:\d{2}(?: [AP]M)?$')


def epoch(value):
    try:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return None


def bindings(home):
    out = {}
    dbs = {os.path.realpath(p) for base in ('.paradev', '.superset')
           for p in glob.glob(os.path.join(home, base, 'host', '*', 'host.db'))}
    for db in sorted(dbs):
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
            if row.get('isSidechain') or row.get('isMeta'):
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
        return all(not line.strip() or footer.fullmatch(line.strip()) for line in lines[prompts[-1] + 1:])
    lines = [line.rstrip() for line in lines if line.strip()]
    if not lines:
        return False
    last = SHELL_RIGHT_PROMPT.sub('', lines[-1])
    return bool(re.search(r'(?:^|\s|\S@\S)[^\n]*[$%#❯]\s*$', last))


# Only ⛏️ says nothing is left (🏁 may carry follow-ups); a headless worker says it
# with SUPERSET_WORKER_DONE. The retired ✅ and 💬, from sessions started before
# the glyph change, meant nothing pending. Any other last line, including one with
# no sign-off, keeps the tab.
REAPABLE = ('⛏', 'SUPERSET_WORKER_DONE', '✅', '💬')


def classify(term, bind, home, now, grace, read_screen, caller=None):
    tid = term['id']
    if tid == caller:
        return 'caller', 'explicit caller terminal'
    if any(term.get(k) for k in ('pendingInput', 'pending_input', 'queuedInput')):
        raise ValueError(f'terminal {tid} has pending input')
    agent = term.get('agent')
    if not agent:
        titles = [term.get('title'), term.get('_listed_title')]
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
    text, when = transcript(transcript_path(binding, provider, home), provider,
                            binding.get('agent_session_id'))
    last_line = text.strip().splitlines()[-1].strip()
    if ('❖ Decisions' in text or 'SUPERSET_WORKER_BLOCKED' in text
            or not last_line.startswith(REAPABLE)):
        raise ValueError(f'terminal {tid} has an active follow-up or pending decision; settle it first')
    if now - when < grace:
        raise ValueError(f'terminal {tid} active within grace period')
    if not empty_prompt(read_screen(tid), provider):
        raise ValueError(f'terminal {tid} has pending input or an unknown prompt')
    return 'reapable', last_line

"""Pure, ordered session attribution plus a bounded transcript cache. No root-main fallback."""
import datetime
import json
import os
import re
import shlex
import time
from collections import OrderedDict, defaultdict

import collect as C
import worktrees as W

URL = re.compile(r'https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)')
TAG = re.compile(r'(?<![\w./-])([\w.-]+(?:/[\w.-]+)?)#(\d+)\b')
WINDOW = 6 * 3600
_cache = OrderedDict()


def scan(path):
    """Read the same bounded tail as reap.py; unchanged files never get re-read."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if path in _cache and _cache[path][0] == key:
            _cache.move_to_end(path)
            return _cache[path][1]
        entries, _ = C.tail_entries(path)
        entries = [e for e in entries if isinstance(e, dict)]
        latest = max((stamp(e) for e in entries), default=0)
        entries = [e for e in entries if e.get('type') in ('assistant', 'response_item', 'pr-link')]
        entries.append({'type': '_activity', 'timestamp': latest})
        _cache[path] = key, entries
        if len(_cache) > 64:
            _cache.popitem(last=False)
        return entries
    except (OSError, TypeError):
        return []


def stamp(entry):
    value = entry.get('timestamp')
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else value
    try:
        return datetime.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, AttributeError):
        return 0


def ref(catalog, repo, number):
    found = [t for t in catalog if (t.get('repo') or '').lower() in (repo.lower(),)
             or (t.get('repo') or '').lower().endswith('/' + repo.lower())]
    found = [t for t in found if str((t.get('pr') or {}).get('number')) == str(number)]
    # Several clones of the same PR are still one work item; choose the first known worktree.
    if len({t.get('repo') for t in found}) == 1:
        return found[:1]
    return []


def under(catalog, cwd):
    found = [t for t in catalog if t.get('path') and W.inside(cwd, t['path'])]
    return sorted(found, key=lambda t: -len(t['path']))[:1]


def path_hits(text, catalog):
    return [t for t in catalog if t.get('path') and re.search(
        re.escape(t['path'].rstrip('/')) + r'(?=$|[/\s\x22\x27;)&|])', text)]


def command_hits(text, catalog, cwd=None):
    hits = path_hits(text, catalog)
    for repo, number in URL.findall(text):
        hits += ref(catalog, repo, number)
    try:
        words = shlex.split(text)
    except ValueError:
        words = text.split()
    for i in range(len(words) - 3):
        if words[i:i+2] != ['gh', 'pr']:
            continue
        args = []
        for w in words[i+3:]:
            if w in ('&&', '||', ';', '|'):
                break
            args.append(w)
        repo = next((w.split('=', 1)[1] for w in args if w.startswith('--repo=')), None)
        for flag in ('--repo', '-R'):
            if flag in args and args.index(flag) + 1 < len(args):
                repo = args[args.index(flag) + 1]
        numbers = [w for w in args if w.isdigit()]
        if numbers:
            context = hits or under(catalog, cwd)
            repos = {t.get('repo') for t in context if t.get('repo')}
            if repo:
                hits += ref(catalog, repo, numbers[0])
            elif len(repos) == 1:
                hits += ref(catalog, next(iter(repos)), numbers[0])
    return {t['id']: t for t in hits}.values()


def blocks(entry):
    """(text, weight, tool) from Claude and Codex tool calls and assistant messages."""
    payload = entry.get('payload') or {}
    if entry.get('type') == 'response_item' and payload.get('type') == 'function_call':
        try:
            args = json.loads(payload.get('arguments') or '{}')
        except (ValueError, TypeError):
            args = {}
        if payload.get('name') in ('exec_command', 'shell_command'):
            yield args.get('cmd') or args.get('command') or '', 3, 'command'
    if entry.get('type') != 'assistant':
        return
    content = (entry.get('message') or {}).get('content') or []
    if isinstance(content, str):
        content = [{'type': 'text', 'text': content}]
    for b in content:
        if not isinstance(b, dict):
            continue
        inp = b.get('input') or {}
        if b.get('type') == 'tool_use' and b.get('name') in ('Bash', 'Monitor'):
            yield inp.get('command') or inp.get('cmd') or '', 3, 'command'
        elif b.get('type') == 'tool_use' and b.get('name') in ('Edit', 'Write'):
            yield inp.get('file_path') or inp.get('path') or '', 3, 'path'
        elif b.get('type') == 'tool_use':
            yield json.dumps(inp), 3, 'tool_url'
        elif b.get('type') == 'text':
            yield b.get('text') or '', 1, 'text'


def transcript(entries, catalog, cwd, now):
    scores, evidence, targets = defaultdict(int), defaultdict(list), {}
    for e in entries:
        if e.get('isSidechain') or e.get('isMeta') or not now - WINDOW <= stamp(e) <= now + 60:
            continue
        for text, weight, kind in blocks(e):
            if kind == 'command':
                hits = command_hits(text, catalog, e.get('cwd') or cwd)
            elif kind == 'path':
                hits = path_hits(text, catalog)
            else:
                hits = [t for repo, num in URL.findall(text) for t in ref(catalog, repo, num)]
            for t in {t['id']: t for t in hits}.values():
                key = t['id']
                targets[key] = t
                scores[key] += weight
                # Evidence reports the matching target, never unrelated transcript text or credentials.
                line = f"{kind} (+{weight}): {t.get('repo')} {t.get('branch') or ''}"
                if line not in evidence[key]:
                    evidence[key].append(line)
    if not scores:
        return [], []
    leader = max(scores.values())
    keys = sorted((k for k in scores if scores[k] >= leader / 2), key=lambda k: (-scores[k], k))
    return [targets[k] for k in keys], [f"score {scores[k]}: {line}" for k in keys for line in evidence[k]]


def linked(targets, source, confidence, evidence):
    return targets, {'source': source, 'confidence': confidence, 'evidence': evidence}


def resolve(session, catalog):
    """First hit wins. Scan the last six hours of session activity, retaining idle attribution."""
    targets = [t for t in catalog if t.get('kind') == 'sswt' and t.get('workspace_id') == session.get('workspace_id')]
    if targets:
        return linked(targets[:1], 'workspace', 'certain', ['Terminal belongs to this worktree workspace'])
    local = session.get('local', True)
    entries = session.get('entries') or [] if local else []
    if local:
        targets = under(catalog, session.get('cwd'))
        if targets:
            return linked(targets, 'cwd', 'certain', ['Session cwd is inside ' + targets[0]['path']])
        targets, evidence = transcript(entries, catalog, session.get('cwd'), session.get('now') or max((stamp(e) for e in entries), default=0) or time.time())
        if targets:
            return linked(targets, 'transcript', 'high', evidence)
    for source, text in [('title', session.get('title')),
                         ('hook_name', session.get('session_name') if local and session.get('name_source') == 'hook' else None)]:
        hits = [t for repo, num in TAG.findall(text or '') for t in ref(catalog, repo, num)]
        targets = list({t['id']: t for t in hits}.values())
        if targets:
            return linked(targets, source, 'high', [text])
    for e in reversed(entries):
        if e.get('type') == 'pr-link':
            targets = ref(catalog, e.get('prRepository') or '', e.get('prNumber'))
            if not targets and e.get('prUrl'):
                targets = [t for repo, num in URL.findall(e['prUrl']) for t in ref(catalog, repo, num)]
            return linked(targets, 'pr_link' if targets else 'none', 'medium' if targets else None,
                          [e.get('prUrl') or str(e.get('prNumber'))] if targets else [])
    return linked([], 'none', None, [])

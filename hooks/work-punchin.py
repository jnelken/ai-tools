#!/usr/bin/env python3
"""Record ownership before supported native edits and explicit shell redirects."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'automations/advance-roadmap/lib'))
from punchin import punch_in


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True)


def claude_model_cache(session):
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', session) or session in ('.', '..'):
        raise ValueError('invalid session ID')
    return Path.home() / '.cache/agent-punchin/claude' / session


def claude_lifecycle(data, session):
    event = data.get('hook_event_name')
    if event not in ('SessionStart', 'PostModelSwitch', 'SessionEnd'):
        return False
    path = claude_model_cache(session)
    model = data.get('to_model') or data.get('model')
    if event == 'SessionEnd' or not model:
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            try:
                out.write(model)
                out.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    return True


def claude_model(data, session):
    model = transcript_model(data)
    if model:
        return model
    try:
        return claude_model_cache(session).read_text()
    except FileNotFoundError:
        return None


def transcript_model(data):
    transcript = data.get('transcript_path')
    tool_id = data.get('tool_use_id')
    if not transcript or not tool_id:
        return None
    with open(transcript, 'rb') as source:
        size = source.seek(0, os.SEEK_END)
        source.seek(max(0, size - 8_388_608))
        for line in reversed(source.read().splitlines()):
            if tool_id.encode() not in line:
                continue
            try:
                message = json.loads(line).get('message', {})
            except ValueError:
                continue
            if any(isinstance(item, dict) and item.get('id') == tool_id
                   for item in message.get('content', [])):
                return message.get('model')
    return None


def targets(tool, args):
    command = args.get('command', '')
    if tool == 'apply_patch':
        yield from re.findall(r'^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$',
                              command or args.get('patch', ''), re.M)
    elif tool in ('Bash', 'Shell'):
        # Shell programs can write indirectly. Only recognize literal output paths
        # on simple commands, with no cwd changes or dynamic path expansion.
        if not command or re.search(r'[\n`$;&|()]', command):
            return
        lexer = shlex.shlex(command, posix=False, punctuation_chars='<>')
        lexer.whitespace_split = True
        tokens = list(lexer)
        for left, right in zip(tokens, tokens[1:]):
            if left in ('>', '>>') and not right.startswith(('<', '>', '/dev/')):
                paths = shlex.split(right)
                if len(paths) == 1 and not paths[0].startswith('/dev/'):
                    yield paths[0]
    else:
        path = next((args[key] for key in ('file_path', 'notebook_path', 'path', 'target_file')
                     if args.get(key)), None)
        if path:
            yield path


def record(provider, data):
    if os.environ.get('AGENT_PROFILE', '').startswith('runtime/'):
        return
    # Cursor may also run this command as an imported Claude Code hook.
    if data.get('cursor_version') and data.get('conversation_id'):
        provider = 'cursor'
    session = data.get('conversation_id') if provider == 'cursor' else data.get('session_id')
    if not session:
        return
    if provider == 'claude' and claude_lifecycle(data, session):
        return
    args = data.get('tool_input') or {}
    roots = data.get('workspace_roots') or []
    cwd = args.get('working_directory') or args.get('workdir') or data.get('cwd')
    if not cwd and len(roots) == 1:
        cwd = roots[0]
    workspaces = set()
    for name in targets(data.get('tool_name'), args):
        path = Path(name)
        if not path.is_absolute():
            if not cwd:
                continue
            path = Path(cwd) / path
        parent = path.resolve().parent
        while not parent.is_dir() and parent != parent.parent:
            parent = parent.parent
        result = git(parent, 'rev-parse', '--show-toplevel')
        if not result.returncode:
            workspaces.add(result.stdout.strip())
    if not workspaces:
        return
    model = data.get('model_id') or data.get('model')
    if not model and provider == 'claude':
        model = claude_model(data, session)
    for workspace in workspaces:
        if provider == 'claude' and data.get('hook_event_name') == 'PostToolUse':
            if model:
                punch_in(workspace, 'none', session, model, provider, automatic=True, enrich_only=True)
        else:
            punch_in(workspace, 'none', session, model or 'unknown', provider, automatic=True)


if __name__ == '__main__':
    provider = sys.argv[1]
    try:
        record(provider, json.load(sys.stdin))
    except (OSError, ValueError, TypeError) as exc:
        print(f'Work punch-in: {exc}', file=sys.stderr)
    if provider == 'cursor':
        print('{"permission":"allow"}')

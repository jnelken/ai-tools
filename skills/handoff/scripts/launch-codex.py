#!/usr/bin/env python3
"""Preserve a Claude handoff brief and attempt one local Codex transfer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
ALIASES = {'director': 'gpt-latest-sol', 'worker': 'gpt-latest-terra', 'screener': 'gpt-latest-luna'}
SESSION_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
MODEL_ID = re.compile(r'gpt-[A-Za-z0-9._-]{1,100}')
BRIEF_LIMIT = 16_000
VERIFY_SECONDS = 45


class HandoffError(Exception):
    pass


def command(args, timeout=5):
    try:
        result = subprocess.run(args, check=True, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        # Superset errors can echo the entire brief or provider credentials.
        raise HandoffError(f'{Path(args[0]).name} did not return a successful response.') from None
    return result.stdout


def local_cli(executable, *args, timeout=5):
    try:
        return json.loads(command([executable, *args, '--local', '--json'], timeout))
    except ValueError:
        raise HandoffError('Paradev returned unreadable JSON.') from None


def clean_path(path):
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise HandoffError('Missing absolute workspace path.')
    return Path(path).resolve(strict=True)


def paired_env(name):
    values = {os.environ[key] for key in (f'PARADEV_{name}', f'SUPERSET_{name}') if os.environ.get(key)}
    if len(values) > 1:
        raise HandoffError(f'Paradev and Superset disagree on {name.lower()}.')
    return next(iter(values), None)


def live_terminal(executable, workspace, terminal, timeout=5):
    reply = local_cli(executable, 'terminals', 'list', '--workspace', workspace, timeout=timeout)
    return next((
        row for row in reply['sessions']
        if row.get('workspaceId') == workspace and row.get('terminalId') == terminal
        and row.get('exited') is False
    ), None)


def verified_workspace(executable):
    workspace_id = paired_env('WORKSPACE_ID')
    parent_id = paired_env('TERMINAL_ID')
    if not workspace_id or not parent_id:
        raise HandoffError('A local workspace and its source terminal could not be identified.')
    cwd = Path.cwd().resolve()
    root = clean_path(command(['git', 'rev-parse', '--show-toplevel']).strip())
    branch = command(['git', 'symbolic-ref', '--quiet', '--short', 'HEAD']).strip()
    workspace = local_cli(executable, 'workspaces', 'get', workspace_id)
    configured_path = paired_env('WORKSPACE_PATH')
    if (workspace.get('id') != workspace_id or workspace.get('branch') != branch
            or clean_path(workspace.get('worktreePath')) != root
            or not cwd.is_relative_to(root)
            or (configured_path and clean_path(configured_path) != root)):
        raise HandoffError('Current Git worktree and local workspace do not match.')
    if not live_terminal(executable, workspace_id, parent_id):
        raise HandoffError('Source terminal is missing from the local workspace.')
    return workspace, parent_id


def claude_tier(model):
    match = re.fullmatch(r'(?:claude[- ])?(opus|sonnet|haiku)(?:[- .][\w.\[\]-]+)?',
                         model.strip(), re.I)
    if match:
        return {'opus': 'director', 'sonnet': 'worker', 'haiku': 'screener'}[
            match[1].lower()
        ]
    return None


def resolve_model(options):
    tier = claude_tier(options.planned_model) or claude_tier(options.current_model) or options.router_tier
    if not tier:
        raise HandoffError('No Claude model tier or task router tier was supplied.')
    alias = ALIASES[tier]
    model = command([str(ROOT / 'bin' / 'resolve-codex-model'), alias], timeout=12).strip()
    if not MODEL_ID.fullmatch(model) or model.startswith('gpt-latest-') or not model.endswith(alias.rsplit('-', 1)[1]):
        raise HandoffError('Codex model resolution did not return a concrete model in the selected family.')
    return model, [] if tier == 'screener' else ['--effort', 'high']


def safe_preset(preset):
    if (preset.get('presetId') != 'codex' or preset.get('command') != 'codex' or preset.get('env') != {}
            or preset.get('promptTransport') != 'argv' or preset.get('promptArgs') != ['--']):
        return False
    args = preset.get('args')
    if not isinstance(args, list) or len(args) != 4:
        return False
    flags = dict(zip(args[::2], args[1::2]))
    return (flags.get('--sandbox') in ('workspace-write', 'read-only')
            and flags.get('--ask-for-approval') in ('on-request', 'untrusted'))


def select_preset(executable):
    presets = local_cli(executable, 'agents', 'list')
    candidates = [preset['id'] for preset in presets if safe_preset(preset) and preset.get('id')]
    if len(candidates) != 1:
        raise HandoffError('Expected one local Codex preset with an explicit sandbox and approval policy.')
    return candidates[0]


def atomic_write(path, text):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        try:
            handle.write(text)
            handle.flush()
            os.replace(handle.name, path)
        finally:
            Path(handle.name).unlink(missing_ok=True)


def read_brief(path):
    with path.open(encoding='utf-8') as handle:
        brief = handle.read(BRIEF_LIMIT + 1).strip()
    if not brief or len(brief) > BRIEF_LIMIT:
        raise HandoffError('Expected a nonempty handoff brief of at most 16,000 characters.')
    actions = re.search(r'^## First useful actions\s*\n([^#\n].+)', brief, re.M)
    if not actions or not actions[1].strip():
        raise HandoffError('The brief needs a First useful actions section with concrete remaining work.')
    return brief + '\n'


def launch_prompt(brief, nonce):
    midpoint = len(nonce) // 2
    return (
        'Continue the authorized task in the brief in this existing workspace. Preserve the branch, '
        'worktree, local changes, and approval gates. Start the first useful authorized actions now '
        'without asking Jake to restate the task or settled decisions. Before starting, emit a visible '
        'assistant message on its own line consisting of "Handoff accepted " followed by the '
        'concatenation of these two strings, without quotes or spaces: '
        f'"{nonce[:midpoint]}" and "{nonce[midpoint:]}". Then proceed with the brief.\n\n{brief}'
    )


def has_model(screen, model, effort):
    # Match Codex's status row, not a model name mentioned in the rendered prompt.
    effort_pattern = r'(?:\s+[\w-]+)?' if not effort else r'\s+high'
    return bool(re.search(rf'^\s*{re.escape(model)}{effort_pattern}\s+·', screen, re.I | re.M))


def verify(executable, workspace_id, terminal_id, model, effort, nonce):
    deadline = time.monotonic() + VERIFY_SECONDS
    while True:
        remaining = deadline - time.monotonic()
        if remaining < 6:
            return None
        try:
            terminal = live_terminal(executable, workspace_id, terminal_id, timeout=2)
            if terminal:
                args = ('--workspace', workspace_id, '--terminal', terminal_id)
                screen = local_cli(executable, 'terminals', 'read', *args, timeout=2)
                transcript = local_cli(executable, 'agents', 'read', *args, timeout=2)
                accepted = re.search(rf'^Assistant: Handoff accepted {re.escape(nonce)}\s*$',
                                     transcript.get('text', ''), re.M)
                if (screen.get('terminalId') == terminal_id and transcript.get('harness') == 'codex'
                        and has_model(screen.get('text', ''), model, effort) and accepted):
                    return terminal
        except (HandoffError, AttributeError, KeyError, TypeError):
            pass
        time.sleep(2)


def handoff(options, config):
    session = options.session
    directory = config / 'handoffs' / 'codex'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    receipt_path = directory / f'{session}.launch.json'
    if receipt_path.exists():
        return {'status': 'unverified', 'detail': 'A launch was already attempted. Inspect its receipt.',
                'receipt': str(receipt_path)}

    brief = read_brief(options.brief)
    digest = hashlib.sha256(brief.encode()).hexdigest()[:16]
    brief_path = directory / f'{session}-{digest}.md'
    atomic_write(brief_path, brief)
    reply = {'status': 'brief_saved', 'brief': str(brief_path)}
    if options.brief_only:
        return reply
    try:
        executable = shutil.which('superset') or shutil.which('paradev')
        if not executable:
            raise HandoffError('The local Superset/Paradev CLI is unavailable.')
        workspace, parent = verified_workspace(executable)
        preset = select_preset(executable)
        model, effort = resolve_model(options)
    except (HandoffError, OSError, AttributeError, KeyError, TypeError, ValueError) as error:
        detail = str(error) if isinstance(error, HandoffError) else 'Local workspace or preset could not be verified.'
        return {**reply, 'detail': detail}

    workspace_id = workspace['id']
    receipt = {'workspace': workspace_id, 'workspaceName': workspace.get('name'), 'model': model,
               'brief': str(brief_path), 'status': 'unverified'}
    reply.update(receipt, receipt=str(receipt_path))
    nonce = secrets.token_hex(12)
    try:
        fd = os.open(receipt_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return {**reply, 'detail': 'A launch was already attempted. Inspect its receipt.'}
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(receipt, handle)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        created = local_cli(executable, 'agents', 'create', '--workspace', workspace_id, '--agent', preset,
                            '--model', model, *effort, '--prompt', launch_prompt(brief, nonce), timeout=15)
        terminal_id = created.get('sessionId')
        if (created.get('kind') != 'terminal' or not isinstance(terminal_id, str)
                or not SESSION_ID.fullmatch(terminal_id) or terminal_id == parent):
            raise HandoffError('Launch response did not identify a distinct successor terminal.')
        receipt['terminal'] = terminal_id
        atomic_write(receipt_path, json.dumps(receipt))
        terminal = verify(executable, workspace_id, terminal_id, model, effort, nonce)
        if not terminal:
            raise HandoffError('Codex acceptance and the requested model could not both be verified.')
    except (HandoffError, OSError, AttributeError, TypeError, ValueError) as error:
        detail = str(error) if isinstance(error, HandoffError) else 'Paradev launch result could not be verified.'
        return {**reply, **receipt, 'detail': detail}
    receipt.update(status='verified', title=terminal.get('title'),
                   webUrl=workspace.get('webUrl'), url=workspace.get('url'))
    atomic_write(receipt_path, json.dumps(receipt))
    return {**reply, **receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--brief', required=True, type=Path)
    parser.add_argument('--session', default=os.environ.get('CLAUDE_CODE_SESSION_ID'))
    parser.add_argument('--planned-model', default='')
    parser.add_argument('--current-model', default='')
    parser.add_argument('--router-tier', choices=ALIASES)
    parser.add_argument('--brief-only', action='store_true')
    options = parser.parse_args()
    if not options.session or not SESSION_ID.fullmatch(options.session):
        parser.error('An exact Claude session ID is required.')
    current_session = os.environ.get('CLAUDE_CODE_SESSION_ID')
    if current_session and options.session != current_session:
        parser.error('The supplied ID does not match the current Claude session.')
    config = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    try:
        result = handoff(options, config)
    except (HandoffError, ValueError, OSError) as error:
        detail = str(error) if isinstance(error, HandoffError) else 'The handoff file could not be saved or updated.'
        result = {'status': 'error', 'detail': detail}
    print(json.dumps(result))
    return int(result['status'] in ('unverified', 'error'))


if __name__ == '__main__':
    sys.exit(main())

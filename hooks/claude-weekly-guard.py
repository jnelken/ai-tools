#!/usr/bin/env python3
"""Soft weekly quota guidance for the interactive Claude terminal."""
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import claude_quota  # noqa: E402

EVENTS = {'SessionStart', 'UserPromptSubmit', 'PostToolUse', 'Stop'}
SESSION_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
OPT_OUT = re.compile(
    r'\b(?:no |(?:do not|don.t|never)\s+(?:[^.?!\n]{1,120}(?:,|\bor\b)\s*)?)(?:auto[- ]?)?'
    r'(?:hand[ -]?off|hand over|spawn|launch (?:an? )?(?:agent|successor|codex))\b|'
    r'\b(?:stay|keep (?:working|this)) (?:in|on) claude\b', re.I,
)
UNFINISHED = re.compile(
    r'^\s*⬜|\b(?:I (?:still )?need to|I still have to|I have yet to|'
    r'(?:implementation|verification|testing) (?:is |remains )?(?:unfinished|incomplete|pending))\b',
    re.I | re.M,
)
STOPPED = re.compile(r'^\s*(?:🏁|⛏|🙏|🤷|🟢|🟡)|\b(?:handoff (?:complete|attempted)|'
                     r'waiting (?:for|on) (?:Jake|you|your approval)|all (?:requested )?work (?:is )?(?:done|complete))\b',
                     re.I | re.M)

GUIDANCE = (
    'For a concrete unfinished task Jake has authorized you to continue, invoke the handoff skill '
    'with `--codex` now, before more task work. Follow its Codex path only. Preserve the current task, '
    'local changes, settled decisions, and pending approvals. Honor any instruction to stay in Claude, '
    'stop, avoid spawning, or wait for approval. For a finished task, casual prompt, or work waiting '
    'solely on Jake, finish normally without launching. When live transfer is unavailable, preserve '
    'a durable brief for unfinished work. Make one launch attempt at most, using the skill helper. '
    'The quota guard is soft and grants no additional permissions.'
)


def interactive(env):
    if (env.get('CLAUDE_CODE_ENTRYPOINT', 'cli') != 'cli'
            or env.get('AGENT_PROFILE', '').startswith('runtime/')
            or not claude_quota.subscription_env(env)):
        return False
    if any(env.get(key, '').lower() not in ('', '0', 'false') for key in (
        'CI', 'CLAUDE_CODE_REMOTE', 'CLAUDE_CODE_NON_INTERACTIVE',
    )):
        return False
    # Hooks get piped stdin even in a human session. Inspect the Claude process
    # owning the hook, since a direct "claude -p" may inherit a controlling tty.
    pid = os.getppid()
    for _ in range(5):
        proc = subprocess.run(
            ['ps', '-p', str(pid), '-o', 'ppid=', '-o', 'tty=', '-o', 'command='],
            capture_output=True, text=True, timeout=0.4, check=True,
        )
        parent, tty, command = proc.stdout.strip().split(None, 2)
        binary, *args = command.split()
        if Path(binary).name == 'claude' or '/claude/versions/' in binary:
            return tty not in ('?', '??', '-') and not any(
                arg.split('=', 1)[0] in ('-p', '--print', '--headless', '--sdk-url', '--input-format', '--output-format')
                for arg in args
            )
        if int(parent) <= 1:
            break
        pid = int(parent)
    return False


def eligible_prompt(prompt):
    if not isinstance(prompt, str):
        return False
    prompt = prompt.strip()
    return bool(prompt and not prompt.startswith('/') and not OPT_OUT.search(prompt)
                and not re.fullmatch(r'(?:done\??|stop|cancel|pause|hold|thanks|thank you|hi|hello|ok)[.! ]*',
                                     prompt, re.I))


def interrupted_stop(payload):
    final = payload.get('last_assistant_message')
    return (isinstance(final, str) and not STOPPED.search(final) and bool(UNFINISHED.search(final))
            and not payload.get('background_tasks') and not payload.get('session_crons'))


def quota_notice(result):
    used = result.get('used_percentage')
    if type(used) in (int, float) and 0 <= used <= 100:
        return f'Claude weekly usage is {used:g}% (soft limit 85%).'
    return 'Claude weekly usage has reached the soft limit.'


def window_key(result):
    identity = result.get('identity')
    reset = result.get('reset_epoch')
    if not isinstance(identity, str) or not identity or type(reset) not in (int, float) or not math.isfinite(reset):
        return None
    return hashlib.sha256(json.dumps([identity, float(reset)]).encode()).hexdigest()


def update_state(path, state):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        try:
            json.dump(state, handle)
            handle.flush()
            os.replace(handle.name, path)
        finally:
            Path(handle.name).unlink(missing_ok=True)


def guidance(event, message):
    return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': message}}


def handle(payload, env, *, quota_check=None, is_interactive=None):
    event, session = payload.get('hook_event_name'), payload.get('session_id')
    if (event not in EVENTS or not isinstance(session, str) or not SESSION_ID.fullmatch(session)
            or payload.get('agent_id') or (event == 'Stop' and payload.get('stop_hook_active'))
            or (event == 'SessionStart' and payload.get('source') == 'compact')
            or not (is_interactive or interactive)(env)):
        return None
    config = Path(env.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    if (config / 'handoffs' / 'codex' / f'{session}.launch.json').exists():
        return None
    # The library owns machine/account eligibility and the shared refresh budget.
    result = (quota_check or claude_quota.weekly_guard)(refresh=True, env=env)
    if result['state'] == 'ineligible':
        return None
    if event == 'SessionStart':
        if result['state'] == 'over':
            reset = datetime.fromtimestamp(result['reset_epoch']).astimezone().strftime('%a %b %d, %I:%M %p %Z')
            return {'systemMessage': quota_notice(result) + f' Start new work in Codex until the reset on {reset}.'
                    ' Unfinished work can continue with /handoff --codex.'}
        return None

    import fcntl  # Interactive guard runs only on eligible POSIX hosts.

    state_dir = config / 'state' / 'weekly-guard'
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = state_dir / f'{session}.json'
    lock_fd = os.open(state_dir / f'{session}.lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(lock_fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle_turn(event, payload, result, path)


def handle_turn(event, payload, result, path):
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        state = {}
    if event == 'UserPromptSubmit':
        prompt = payload.get('prompt')
        active = eligible_prompt(prompt) and payload.get('permission_mode') != 'plan'
        turn = hashlib.sha256(prompt.encode()).hexdigest() if active else None
        if turn != state.get('turn'):
            state.update(turn=turn, guided=None)
            update_state(path, state)
    if not state.get('turn') or payload.get('permission_mode') == 'plan' or result['state'] != 'over':
        return None
    window = window_key(result)
    if not window:
        return None
    message = f'{quota_notice(result)} {GUIDANCE}'
    if event == 'Stop':
        if not interrupted_stop(payload) or window in state.get('stops', []):
            return None
        state.setdefault('stops', []).append(window)
        update_state(path, state)
        return {'decision': 'block', 'reason': message + ' This is the only quota Stop follow-up for this window.'}
    if state.get('guided') != window:
        state['guided'] = window
        update_state(path, state)
        return guidance(event, message)
    return None


def main():
    try:
        payload = json.load(sys.stdin)
        output = handle(payload, os.environ)
        if output:
            print(json.dumps(output))
    except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError):
        # Cache and probe failures must never block a human turn or print credentials.
        pass


if __name__ == '__main__':
    main()

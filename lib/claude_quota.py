"""Best-effort, account-wide quota snapshots; never invokes a model or refreshes OAuth."""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.request
from contextlib import contextmanager


WEEKLY_GUARD_PCT = 85
WEEKLY_MAX_AGE_S = 15 * 60
WORK_HOSTS = frozenset({"jake1", "jake2"})


def work_machine():
    return socket.gethostname().split(".", 1)[0].lower() in WORK_HOSTS


def subscription_env(env):
    return not any(env.get(key) for key in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    ))


@contextmanager
def locked(path, bounded=False):
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as handle:
        mode = fcntl.LOCK_EX | (fcntl.LOCK_NB if bounded else 0)
        fcntl.flock(handle, mode)
        yield


def state_dir():
    return Path.home() / '.claude' / 'state'


def token(env=None):
    env = os.environ if env is None else env
    # Respect the CLI's explicit authentication override. Never print credentials.
    if not subscription_env(env):
        return None
    if env.get('CLAUDE_CODE_OAUTH_TOKEN'):
        return env['CLAUDE_CODE_OAUTH_TOKEN']
    # macOS CLI authentication lives in Keychain; the old file can remain expired.
    if sys.platform == 'darwin' and not env.get('CLAUDE_CONFIG_DIR'):
        try:
            result = subprocess.run(['security', 'find-generic-password', '-s', 'Claude Code-credentials', '-w'],
                                    capture_output=True, text=True, timeout=2)
            if result.returncode == 0:
                value = json.loads(result.stdout).get('claudeAiOauth', {}).get('accessToken')
                if value:
                    return value
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    config = Path(env.get('CLAUDE_CONFIG_DIR', str(Path.home() / '.claude')))
    try:
        data = json.loads((config / '.credentials.json').read_text()).get('claudeAiOauth', {})
        if data.get('expiresAt', float('inf')) / 1000 > time.time():
            return data.get('accessToken')
    except (OSError, ValueError):
        pass
    return None


def windows(data):
    result = {}
    for name, value in data.items():
        if name.startswith(('five_hour', 'seven_day')) and isinstance(value, dict):
            pct = value.get('utilization', value.get('used_percentage'))
            if isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 <= pct <= 100:
                result[name] = {'used_percentage': pct, 'resets_at': value.get('resets_at', value.get('reset_epoch'))}
    return result


def load(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def probe(credential):
    if not credential:
        return None, 'no_subscription_credentials'
    request = urllib.request.Request('https://api.anthropic.com/api/oauth/usage', headers={
        'Authorization': 'Bearer ' + credential, 'anthropic-beta': 'oauth-2025-04-20',
        'User-Agent': 'ai-tools-quota-snapshot/1',
    })
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            data = windows(json.load(response))
        return (data, None) if data else (None, 'missing_quota_windows')
    except urllib.error.HTTPError as error:
        return None, 'http_' + str(error.code)
    except Exception:
        return None, 'probe_failed'  # Never log a response body, headers, token or exception string.


def write_cache(path, cache):
    fd, temp_path = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.')
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(cache, handle)
        os.replace(temp_path, path)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def quota(*, refresh=True, env=None, for_guard=False):
    state = state_dir()
    cache_path = state / 'quota-snapshot-cache.json'
    credential = token() if env is None else token(env)
    try:
        return read_quota(cache_path, credential, refresh=refresh, for_guard=for_guard)
    except BlockingIOError:
        # Another session already owns the network refresh. The prior cache is atomic.
        return read_quota(cache_path, credential, refresh=False, for_guard=for_guard)


@contextmanager
def quota_lock(cache_path, refresh, for_guard):
    if refresh:
        with locked(cache_path.parent / 'quota-probe.lock', bounded=for_guard):
            yield
    else:
        yield


def read_quota(cache_path, credential, *, refresh, for_guard):
    with quota_lock(cache_path, refresh, for_guard):
        now = time.time()
        identity = hashlib.sha256((credential or 'no-subscription').encode()).hexdigest()
        cache = load(cache_path)
        if cache.get('identity') != identity:
            cache = {'identity': identity}
        # Share a bounded-age observation across sessions. A rate-limited quota
        # endpoint needs its own cooldown; retrying it every few seconds can
        # keep an otherwise healthy account permanently stale.
        next_probe = cache.get('next_probe_at')
        if not isinstance(next_probe, (int, float)):
            next_probe = cache.get('attempted_at', 0) + (300 if cache.get('error') == 'http_429' else 120)
        if cache.get('error') != 'http_429':
            next_probe = max(next_probe, cache.get('attempted_at', 0) + 120)
        if refresh and now >= next_probe:
            value, error = probe(credential)
            cache['attempted_at'] = now
            cache['error'] = error
            if value:
                cache.update(observed_at=time.time(), windows=value, source='oauth_usage',
                             rate_limit_failures=0, next_probe_at=now + 120)
            elif error == 'http_429':
                failures = min(int(cache.get('rate_limit_failures', 0)) + 1, 4)
                cache.update(rate_limit_failures=failures, next_probe_at=now + min(1800, 300 * 2 ** (failures - 1)))
            else:
                cache['next_probe_at'] = now + 120
            write_cache(cache_path, cache)
        if not for_guard and not cache.get('windows'):
            cached = load(cache_path.parent / 'claude-usage.json')
            value = windows(cached)
            if credential and value and isinstance(cached.get('timestamp'), (int, float)):
                cache.update(windows=value, observed_at=cached['timestamp'], source='statusline_cache')
        observed = cache.get('observed_at')
        return {
            'source': cache.get('source', 'unavailable'), 'observed_at': observed,
            'age_seconds': max(0, round(time.time() - observed, 3)) if observed else None,
            'status': ('unavailable' if not cache.get('windows') else
                       'stale' if cache.get('error') or cache.get('source') != 'oauth_usage' or now - observed > 120 else 'fresh'),
            'windows': cache.get('windows', {}), 'error': cache.get('error'),
            **({'identity': identity if credential else None} if for_guard else {}),
        }


def reset_epoch(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            reset = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
            return reset.timestamp() if reset.tzinfo else None
        except (ValueError, OSError, OverflowError):
            pass
    return None


def weekly_guard(refresh=False, env=None):
    env = os.environ if env is None else env
    result = dict(state='unknown', used_percentage=None, reset_epoch=None, identity=None)
    if not work_machine() or not subscription_env(env):
        return dict(result, state='ineligible')
    try:
        reading = quota(refresh=refresh, env=env, for_guard=True)
        if not reading['identity']:
            return dict(result, state='ineligible')
        if reading['source'] != 'oauth_usage':
            return result
        now = time.time()
        observed = reading['observed_at']
        window = reading['windows'].get('seven_day', {})
        pct = window.get('used_percentage')
        reset = reset_epoch(window.get('resets_at'))
        if (not isinstance(observed, (int, float)) or isinstance(observed, bool)
                or not 0 <= now - observed <= WEEKLY_MAX_AGE_S
                or reset is None or reset <= now
                or not isinstance(pct, (int, float)) or isinstance(pct, bool)
                or not 0 <= pct <= 100):
            return result
        return dict(state='over' if pct >= WEEKLY_GUARD_PCT else 'ok',
                    used_percentage=pct, reset_epoch=reset, identity=reading['identity'])
    except (OSError, AttributeError, ValueError, TypeError, KeyError):
        return result


def snapshot(event, **context):
    try:
        record = dict(timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      event=event, pid=os.getpid(), cwd=os.getcwd(),
                      profile=os.environ.get('AGENT_PROFILE'), **context, quota=quota())
        state = state_dir()
        with locked(state / 'quota-log.lock'):
            fd = os.open(state / 'quota-snapshots.jsonl', os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a') as handle:
                handle.write(json.dumps(record, separators=(',', ':')) + '\n')
    except Exception:
        print('claude-quota: snapshot could not be recorded', file=sys.stderr)


def run(command, label=None, env=None):
    # Headless callers retain their output contract and see the existing quota exit
    # status before any model starts. Interactive Claude remains advisory.
    options = command[1:command.index('--')] if '--' in command else command[1:]
    if '-p' in options or '--print' in options:
        guard = weekly_guard(refresh=True, env=env)
        if guard['state'] == 'over':
            reset = datetime.datetime.fromtimestamp(guard['reset_epoch']).astimezone().isoformat()
            print(f"claude-session: weekly quota guard ({guard['used_percentage']:g}% >= "
                  f"{WEEKLY_GUARD_PCT}%, resets {reset}); deferred", file=sys.stderr)
            return 3
    launch_id = str(uuid.uuid4())
    context = {'launch_id': launch_id, 'label': label, 'session_id': None}
    snapshot('start', **context)
    child = None
    received = []
    previous = {}

    def forward(signum, _frame):
        received.append(signum)
        if child is not None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        previous[signum] = signal.signal(signum, forward)
    code = 127
    try:
        child_env = dict(os.environ if env is None else env, CLAUDE_QUOTA_MANAGED=launch_id)
        child = subprocess.Popen(command, env=child_env)
        if received:
            child.send_signal(received[-1])
        code = child.wait()
    except OSError:
        print('claude-session: unable to start CLI', file=sys.stderr)
    finally:
        # Keep forwarding while the end probe runs; do not turn a timeout into a missing end row.
        snapshot('finish', **context, exit_code=code, signal=received[-1] if received else None)
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return code if code >= 0 else 128 - code


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['hook', 'run', 'weekly-guard'])
    parser.add_argument('--label')
    argv = sys.argv[1:]
    split = argv.index('--') if '--' in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.command = argv[split + 1:]
    if args.mode == 'weekly-guard':
        guard = weekly_guard(refresh=True)
        guard.pop('identity')
        print(json.dumps(guard))
        return 0
    if args.mode == 'hook':
        if os.environ.get('CLAUDE_QUOTA_MANAGED'):
            return 0
        data = json.load(sys.stdin)
        event = {'SessionStart': 'start', 'SessionEnd': 'finish'}.get(data.get('hook_event_name'))
        if event:
            snapshot(event, session_id=data.get('session_id'), launch_id=None,
                     label='interactive', reason=data.get('reason'), transcript_path=data.get('transcript_path'))
        return 0
    command = args.command
    if command[:1] == ['--']:
        command = command[1:]
    if not command:
        parser.error('run requires -- CLI [arguments]')
    return run(command, args.label)


if __name__ == '__main__':
    sys.exit(main())

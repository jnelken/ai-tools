"""Sample macOS memory locally or on the jake2 Paradev host."""
import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

JAKE1_ID = '896a8c9f35f5ec59973774b4262feb71'
JAKE2_ID = '5f5aff3dec6113da62545abf567f8d10'
FRESH_SECONDS = 120
GIB = 1024 ** 3
PRESSURE = {1: 'normal', 2: 'warn', 4: 'critical'}
SYSCTLS = ('hw.memsize', 'kern.memorystatus_vm_pressure_level', 'vm.swapusage')
START = 'HOST_MEM_SAMPLE_START'
END = 'HOST_MEM_SAMPLE_END'


def work_laptop():
    hostname = subprocess.run(['hostname', '-s'], capture_output=True, text=True, timeout=1)
    if hostname.stdout.strip() != 'jake1':
        return False
    machine = os.environ.get('AGENT_MACHINE')
    if not machine:
        config = Path(os.environ.get('AGENT_PROFILE_CONFIG') or os.environ.get('AGENT_PROFILES_CONFIG')
                      or Path.home() / '.config/agent-profiles/config.json')
        try:
            machine = json.loads(config.read_text()).get('machine')
        except (OSError, ValueError, AttributeError):
            return False
    return machine == 'work-mac'


def number(name, default):
    value = float(os.environ.get(name, default))
    if not math.isfinite(value):
        raise ValueError(f'{name} must be finite')
    return value


def fake_sample():
    fake = os.environ.get('HOST_MEM_FAKE_USED')
    if fake is None:
        return None
    if fake.startswith('@'):
        fake = Path(fake[1:]).read_text().strip()
    used = float(fake)
    if not 0 <= used <= 100:
        raise ValueError('HOST_MEM_FAKE_USED must be from 0 to 100')
    return {'used_pct': used, 'free_gb': 20 * (1 - used / 100), 'pressure': 'normal'}


def parse_sample(output):
    free = re.search(r'^System-wide memory free percentage:\s*(\d+)%', output, re.M)
    total = re.search(r'^hw\.memsize:\s*(\d+)', output, re.M)
    level = re.search(r'^kern\.memorystatus_vm_pressure_level:\s*(\d+)', output, re.M)
    swap = re.search(r'^vm\.swapusage:.*?\bused = ([\d.]+[KMGTP])', output, re.M)
    free_pct = int(free[1]) if free and 0 <= int(free[1]) <= 100 else None
    return {
        'used_pct': 100 - free_pct if free_pct is not None else None,
        'free_gb': int(total[1]) / GIB * free_pct / 100 if total and free_pct is not None else None,
        'pressure': PRESSURE.get(int(level[1]), 'unknown') if level else 'unknown',
        'swap_used': swap[1] if swap else None,
    }


def local_sample():
    fake = fake_sample()
    if fake is not None:
        return fake
    if sys.platform != 'darwin':
        return parse_sample('')
    output = []
    for command in (['/usr/sbin/sysctl', *SYSCTLS], ['/usr/bin/memory_pressure']):
        try:
            output.append(subprocess.run(command, capture_output=True, text=True, timeout=1).stdout)
        except (OSError, subprocess.TimeoutExpired):
            continue
    return parse_sample('\n'.join(output))


def local_hot(sample):
    used = sample['used_pct']
    return (sample['pressure'] in ('warn', 'critical')
            or (used is not None and used >= number('HOST_MEM_LOCAL_HOLD', 90)))


def cli(*args, timeout=5):
    # The host service may respond with JSON or plain text.
    executable = shutil.which('superset') or str(Path.home() / 'superset/bin/superset')
    result = subprocess.run([executable, *args, '--json'], capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise OSError(result.stderr.strip() or result.stdout.strip() or 'Superset CLI failed')
    try:
        return json.loads(result.stdout)
    except ValueError:
        return result.stdout


def screen_text(data):
    if isinstance(data, str):
        return data
    for key in ('text', 'screen', 'content', 'output'):
        if isinstance(data.get(key), str):
            return data[key]
    return '\n'.join(data.get('lines', []))


def close_remote(flag, terminal, pane):
    if pane:
        try:
            cli('panes', 'close', *flag, '--pane', pane)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    if terminal:
        cli('terminals', 'close', *flag, '--terminal', terminal)


def remote_sample():
    fake = fake_sample()
    if fake is not None:
        return fake
    host = ['--host', JAKE2_ID]
    workspaces = cli('workspaces', 'list', *host)
    if not isinstance(workspaces, list) or not workspaces:
        raise OSError('no workspace on jake2')
    # Prefer the ai-tools checkout so probes stay away from active project workspaces.
    workspace = next((row for row in workspaces if row.get('worktreePath', '').endswith('/code/ai-tools')),
                     workspaces[0])
    flag = [*host, '--workspace', workspace['id']]
    command = (f"echo {START}; /usr/bin/memory_pressure | /usr/bin/tail -1; "
               f"/usr/sbin/sysctl {' '.join(SYSCTLS)}; echo {END}; sleep 30")
    terminal = pane = None
    try:
        try:
            made = cli('panes', 'new-tab', *flag, '--command', command)
            pane = made['paneId']
            terminal = made['terminalId']
        except OSError as error:
            if 'no pane layout' not in str(error):
                raise
            # A headless host has no pane to close.
            made = cli('terminals', 'create', *flag, '--command', command)
            terminal = made['terminalId']
        terminal_flag = [*flag, '--terminal', terminal]
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            screen = screen_text(cli('terminals', 'read', *terminal_flag, '--max-lines', '25'))
            framed = re.search(rf'^{START}\s*\n(.*?)^{END}\s*$', screen, re.M | re.S)
            if framed:
                return parse_sample(framed[1])
            time.sleep(0.25)
        raise OSError('no complete jake2 memory sample')
    finally:
        close_remote(flag, terminal, pane)


def state_path(host):
    return Path.home() / '.claude/state/host-mem' / f'{host}.json'


def read_state(host):
    try:
        value = json.loads(state_path(host).read_text())
        if (value.get('verdict') not in ('unknown', 'ok', 'hot')
                or type(value.get('held')) is not bool
                or type(value.get('ts')) not in (int, float)
                or not math.isfinite(value['ts'])):
            return {}
        return value
    except (OSError, ValueError, AttributeError):
        return {}


def assess(host, sample, previous, ts, below=None):
    used, free = sample['used_pct'], sample['free_gb']
    if host == 'local':
        held = local_hot(sample)
    else:
        hold = number('HOST_MEM_HOLD', 90)
        resume = below if below is not None else number('HOST_MEM_RESUME', 80)
        if not 0 < resume <= hold <= 100:
            raise ValueError('resume threshold must be positive and at most the hold threshold')
        held = previous.get('held', False) if used is None else (
            used >= hold or (previous.get('held', False) and used >= resume))
    reserve = number('HOST_MEM_RESERVE_GB', 4)
    per_agent = number('HOST_MEM_AGENT_GB', 4)
    if reserve < 0 or per_agent <= 0:
        raise ValueError('reserve must be nonnegative and per-agent memory must be positive')
    verdict = 'unknown' if used is None or free is None else 'hot' if held else 'ok'
    if host == 'local' and held:
        verdict = 'hot'
    slots = max(0, math.floor((free - reserve) / per_agent)) if verdict == 'ok' else 0
    return {**sample, 'held': held, 'verdict': verdict, 'slots': slots, 'ts': ts}


def check(host, below=None):
    try:
        sample = local_sample() if host == 'local' else remote_sample()
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, ValueError) as error:
        sample = {**parse_sample(''), 'detail': str(error)}
    ts = time.time()
    destination = state_path(host)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Serialize the state transition so simultaneous probes don't lose a hold.
    with destination.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_state(host)
        if previous.get('ts', 0) > ts:
            return previous
        result = assess(host, sample, previous, ts, below)
        with tempfile.NamedTemporaryFile(mode='w', dir=destination.parent, delete=False) as out:
            temporary = Path(out.name)
            try:
                json.dump(result, out)
                out.write('\n')
                out.close()
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        return result


def print_sample(host, sample, as_json=False):
    if as_json:
        print(json.dumps(sample), flush=True)
    elif sample['verdict'] == 'unknown':
        print(f'{host}: memory unknown ({sample.get("detail", "incomplete macOS reading")})', flush=True)
    elif sample['used_pct'] is None:
        print(f'{host}: {sample["verdict"]}, pressure {sample["pressure"]}, slots {sample["slots"]}', flush=True)
    else:
        print(f'{host}: {sample["verdict"]}, {sample["used_pct"]:g}% used, {sample["free_gb"]:.2f} GiB free, '
              f'pressure {sample["pressure"]}, held {str(sample["held"]).lower()}, slots {sample["slots"]}', flush=True)


def duration(value):
    match = re.fullmatch(r'(\d+(?:\.\d+)?)([smh]?)', value)
    if not match or float(match[1]) <= 0:
        raise argparse.ArgumentTypeError('expected positive seconds, or a duration like 30m')
    return float(match[1]) * {'': 1, 's': 1, 'm': 60, 'h': 3600}[match[2]]


def wait(host, below, interval, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sample = check(host, below if host == 'jake2' else None)
        print_sample(host, sample)
        remaining = deadline - time.monotonic()
        if remaining > 0 and sample['verdict'] == 'ok' and sample['used_pct'] < below:
            return 0
        if remaining > 0:
            time.sleep(min(remaining, interval))
    return 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    probe = commands.add_parser('check', help='sample memory and write the dispatch cache')
    probe.add_argument('--host', choices=['jake2', 'local'], default='local')
    probe.add_argument('--json', action='store_true')
    watcher = commands.add_parser('wait', help='sample until the host is below the resume threshold')
    watcher.add_argument('--host', choices=['jake2', 'local'], required=True)
    watcher.add_argument('--below', type=float, default=None)
    watcher.add_argument('--interval', type=duration, default=120)
    watcher.add_argument('--timeout', type=duration, default=1800)
    args = parser.parse_args()
    try:
        if args.command == 'check':
            print_sample(args.host, check(args.host), args.json)
            return 0
        below = args.below if args.below is not None else number('HOST_MEM_RESUME', 80)
        if not 0 < below <= 100:
            raise ValueError('--below must be greater than 0 and at most 100')
        return wait(args.host, below, args.interval, args.timeout)
    except (OSError, ValueError) as error:
        print(f'host-mem: {error}', file=sys.stderr)
        return 2

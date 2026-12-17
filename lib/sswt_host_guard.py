"""Check host choice and memory before a Superset workspace create on jake1."""
import json
import os
from pathlib import PurePath
import re
import shlex
import subprocess
import sys
import time

from host_mem import FRESH_SECONDS, JAKE1_ID, JAKE2_ID, local_hot, local_sample, read_state, work_laptop


SHELL_TOKEN = re.compile(r"(?P<comment>\#[^\n]*)|(?P<separator>[;&|\n()]+)|"
                         r"""(?P<word>(?:'[^']*'|"(?:[^"\\]|\\.)*"|\\.|[^\s;&|()'"\\])+)""")


def creates(command):
    """Find top-level CLI invocations while keeping quoted flag values intact."""
    words = []
    for token in SHELL_TOKEN.finditer(command.replace('\\\n', '') + '\n'):
        if token.lastgroup == 'word':
            words.append(shlex.split(token[0])[0])
            continue
        if token.lastgroup == 'comment':
            continue
        # Commands may be prefixed by env assignments or the command builtin.
        while words and (words[0] in ('command', 'env') or re.match(r'^[A-Za-z_]\w*=', words[0])):
            words.pop(0)
        if words and PurePath(words.pop(0)).name in ('superset', 'paradev'):
            while words and words[0] in ('--json', '--quiet', '-q'):
                words.pop(0)
            if len(words) >= 2 and words[0] in ('ws', 'workspaces') and words[1] == 'create':
                yield words[2:]
        words = []


def choices(args):
    # Only inspect top-level options. The prompt/command may itself contain flags.
    value_options = {'--host', '--agent', '--environment', '--machine-size', '--project', '--name',
                     '--checkout', '--branch', '--pr', '--task', '--base-branch', '--prompt',
                     '--model', '--effort', '--command', '--attachment', '--tag', '--api-key'}
    values = {}
    arguments = iter(args)
    for arg in arguments:
        key, equal, value = arg.partition('=')
        if key in value_options:
            values[key] = value if equal else next(arguments, '')
    return values


def policy(options):
    host = options.get('--host', '')
    if not host or host.startswith('-'):
        return (f"Pass --host when creating a Superset workspace on jake1. Use --host {JAKE2_ID} "
                f"for jake2 or --host {JAKE1_ID} for jake1."), None
    if host in (JAKE2_ID, 'jake2'):
        reading = read_state('jake2')
        age = time.time() - reading.get('ts', 0)
        if not 0 <= age < FRESH_SECONDS:
            return 'Refresh the jake2 memory reading with host-mem check --host jake2.', None
        if reading.get('verdict') == 'unknown':
            return None, 'jake2 memory is unknown. Use a small wave and recheck before the next wave.'
        if reading.get('held'):
            return 'jake2 is held for memory. Run host-mem wait --host jake2.', None
    if host in (JAKE1_ID, 'jake1') and options.get('--agent') and local_hot(local_sample()):
        return 'jake1 is under memory pressure. Run host-mem check --host local before launching an agent.', None
    return None, None


def main():
    try:
        if not (os.environ.get('SSWT_GUARD_FORCE') or work_laptop()):
            return 0
        data = json.load(sys.stdin)
        command = data.get('tool_input', {}).get('command', '')
        if not command or any(
            token.lastgroup == 'comment' and token[0].startswith('# sswt-host-ok')
            for token in SHELL_TOKEN.finditer(command.replace('\\\n', ''))
        ):
            return 0
        warnings = set()
        for args in creates(command):
            reason, warning = policy(choices(args))
            if reason:
                print(f"Blocked by sswt-host-guard: {reason} Append '# sswt-host-ok' to bypass.", file=sys.stderr)
                return 2
            if warning:
                warnings.add(warning)
        if warnings:
            print(json.dumps({'systemMessage': ' '.join(sorted(warnings))}))
    except (AttributeError, OSError, TypeError, ValueError, subprocess.TimeoutExpired):
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())

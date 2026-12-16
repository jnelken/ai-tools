#!/usr/bin/env python3
"""List the open plan threads this machine can act on, for /pick-up.

Collects unchecked `- [ ]` items under `## Open threads` in a repo's top-level
`docs/plans/*.md` (never `archive/`), the primary checkout's gitignored `.in-progress/plans/*.md`
(scratch plans in Concentro repos) and in harness plans (`~/.claude/plans/*.md`)
modified in the last N days. In ai-tools and dotfiles (by origin), the only repos checked
out on both work and personal machines, it then drops plans and threads scoped to other
machines (ADR 0005). Other repos and harness plans are listed whole, tags or not:

    > **Machines:** personal — <why>     plan-wide, in the preamble before the first `## `
    - [ ] [work] <thread>                one thread; overrides the plan's line
    - [ ] [on jake2] <thread>            one machine: short hostname or ADR 0002 machine id

`work` matches the work-mac machine, `personal` any personal-* machine. Several values
can be comma-separated. Untagged means every machine. A machine whose kind can't be
told (unconfigured, invalid config, no dotfiles predicate) sees everything, because
hiding on a guess strands a thread on every machine.

    plan_threads.py --workspace <repo-or-worktree> [--days 7] [--all]   # JSON
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

MACHINES_LINE = re.compile(r'^(?:>\s*)?\*\*Machines:\*\*\s*(?P<value>.+?)\s*$')
THREAD = re.compile(r'^\s*- \[ \] (?P<text>.*)$')
THREAD_TAG = re.compile(r'^\[(?P<tag>work|personal|on\s+[^\]]+)\]\s*', re.I)
SCOPED_REPO = re.compile(r'[:/]jnelken/(?:ai-tools|dotfiles)(?:\.git)?/?$')
IS_PERSONAL = os.environ.get('IS_PERSONAL_MACHINE_BIN', str(Path.home() / 'dotfiles/bin/is-personal-machine'))


def _agent_profiles():
    """ai-tools' lib/agent_profiles.py owns machine identity (ADR 0002); find it from this
    file's real location, else the deploy clone."""
    root = Path(os.path.realpath(__file__)).parents[3]
    if not (root / 'lib' / 'agent_profiles.py').is_file():
        root = Path(os.environ.get('AI_TOOLS_HOME', Path.home() / '.ai-tools'))
    sys.path.insert(0, str(root / 'lib'))
    import agent_profiles
    return agent_profiles


def identity():
    """(kind, names, reason): kind is 'work', 'personal' or None (unknown); names are the
    lowercase ids an `[on X]` scope can match (machine id and short hostname)."""
    names = {socket.gethostname().split('.')[0].lower()}
    try:
        profiles = _agent_profiles()
        name, reason = profiles.machine(profiles.configuration()[0])
    except (ValueError, OSError, ImportError) as error:
        name, reason = None, f'machine unreadable: {error}'
    if name:
        names.add(name.lower())
    if name == 'work-mac':
        return 'work', names, reason
    if name and name.startswith('personal-'):
        return 'personal', names, reason
    # Unconfigured: ask the predicate that decides PERSONAL_ONLY installs.
    if os.access(IS_PERSONAL, os.X_OK):
        try:
            code = subprocess.run([IS_PERSONAL], capture_output=True, timeout=10).returncode
        except (OSError, subprocess.TimeoutExpired):
            code = None
        if code in (0, 1):
            return ('personal' if code == 0 else 'work'), names, f'{reason}; is-personal-machine exit {code}'
    return None, names, reason


def tokens(value):
    """Scope values from a Machines line or tag, ignoring a trailing ` — why` or `(why)`."""
    value = re.split(r'\s+[—–-]\s+|\(', value, maxsplit=1)[0]
    return {t.lower().strip('.') for t in re.split(r'[,\s]+', value) if t.strip('.')}


def visible(scope, kind, names):
    if not scope or kind is None:
        return True
    return any(t == kind if t in ('work', 'personal') else t in names for t in scope)


def threads(path):
    """(plan scope, [(line number, text, thread scope)]) for one plan file."""
    plan_scope, found, section = None, [], None
    for number, line in enumerate(path.read_text(encoding='utf8').split('\n'), 1):
        if line.startswith('## '):
            section = line[3:].strip().lower()
            continue
        if section is None:
            match = MACHINES_LINE.match(line)
            if match and plan_scope is None:
                plan_scope = tokens(match['value'])
        elif section == 'open threads':
            match = THREAD.match(line)
            if match:
                text, tag = match['text'], THREAD_TAG.match(match['text'])
                scope = tokens(re.sub(r'^on\s+', '', tag['tag'], flags=re.I)) if tag else None
                found.append((number, text, scope))
    return plan_scope, found


def collect(workspace, harness_dir, days, show_all=False, ident=None):
    kind, names, reason = ident or identity()
    root = subprocess.run(['git', '-C', str(workspace), 'rev-parse', '--show-toplevel'],
                          capture_output=True, text=True).stdout.strip()
    origin = subprocess.run(['git', '-C', str(workspace), 'remote', 'get-url', 'origin'],
                            capture_output=True, text=True).stdout.strip() if root else ''
    scoped = bool(SCOPED_REPO.search(origin)) and not show_all
    sources = [(p, scoped) for p in sorted((Path(root) / 'docs' / 'plans').glob('*.md'))] if root else []
    if root:  # gitignored scratch plans live in the primary checkout, even from a worktree
        common = subprocess.run(['git', '-C', str(workspace), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                capture_output=True, text=True).stdout.strip()
        primary = Path(common).parent if common else Path(root)
        sources += [(p, False) for p in sorted((primary / '.in-progress' / 'plans').glob('*.md'))]
    cutoff = time.time() - days * 86400
    if harness_dir.is_dir():  # per-machine already: never filtered
        sources += [(p, False) for p in sorted(harness_dir.glob('*.md')) if p.stat().st_mtime >= cutoff]
    listed = []
    for path, filtered in sources:
        plan_scope, found = threads(path)
        for number, text, scope in found:
            if not filtered or visible(scope if scope is not None else plan_scope, kind, names):
                shown = os.path.relpath(path, root) if root and Path(root) in path.parents else str(path)
                listed.append({'plan': shown, 'line': number, 'text': text})
    return {'machine': {'kind': kind, 'names': sorted(names), 'reason': reason},
            'machine_scoped_repo': scoped, 'threads': listed}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--workspace', default='.')
    parser.add_argument('--harness-dir', default=str(Path.home() / '.claude' / 'plans'))
    parser.add_argument('--days', type=float, default=7)
    parser.add_argument('--all', action='store_true', help='ignore machine scope')
    args = parser.parse_args()
    print(json.dumps(collect(args.workspace, Path(args.harness_dir), args.days, args.all), indent=2))


if __name__ == '__main__':
    main()

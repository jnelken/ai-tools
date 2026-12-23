#!/usr/bin/env python3
"""Clone the personal roadmap repos this machine doesn't have yet, and set each one up (ADR 0012).

A second machine (OMEN's WSL) starts with only a few checkouts. Before each batch, with
ADVANCE_ROADMAP_REPO_SYNC=1, this lists jnelken's own GitHub repos and clones every one that is
a roadmap repo and missing from the personal code dir:

- a roadmap repo is not archived, not a fork, and has ROADMAP.md or docs/plans/ on its default
  branch, or is named in ADVANCE_ROADMAP_SYNC_REPOS (space separated);
- a repo already checked out is never touched, and neither is one with a .noroadmap file;
- after cloning, the repo is set up for development when it says how: its own `.roadmap/setup`
  script if present, else the one matching lockfile (npm, pnpm, yarn, bun, uv, pip, cargo, go).

Failures are recorded in ROOT/repo-sync.json and never stop the batch. `--dry-run` prints the plan.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

OWNER = 'jnelken'
ROOT = Path(os.environ.get('ADVANCE_ROADMAP_ROOT', Path.home() / '.claude/automations/advance-roadmap'))
CLONE_TIMEOUT_S = 600
SETUP_TIMEOUT_S = 1200
# Lockfile (or marker) → setup command, first match wins. Only tools on PATH run.
# A JavaScript lockfile counts only beside a package.json: a stray or empty lock (dotfiles had one)
# would otherwise fail every install.
SETUPS = (
    ('pnpm-lock.yaml', ['pnpm', 'install', '--frozen-lockfile']),
    ('yarn.lock', ['yarn', 'install', '--frozen-lockfile']),
    ('bun.lockb', ['bun', 'install', '--frozen-lockfile']),
    ('bun.lock', ['bun', 'install', '--frozen-lockfile']),
    ('package-lock.json', ['npm', 'ci']),
    ('uv.lock', ['uv', 'sync']),
    ('requirements.txt', None),  # a venv: see python_setup()
    ('Cargo.lock', ['cargo', 'fetch']),
    ('go.sum', ['go', 'mod', 'download']),
)


JS_LOCKFILES = {'pnpm-lock.yaml', 'yarn.lock', 'bun.lockb', 'bun.lock', 'package-lock.json'}


def enabled():
    return os.environ.get('ADVANCE_ROADMAP_REPO_SYNC', '0') == '1'


def gh_json(*args):
    proc = subprocess.run(['gh', 'api', *args], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[:300] or f'gh api {args[0]} failed')
    return json.loads(proc.stdout or 'null')


def has_path(name, path):
    proc = subprocess.run(['gh', 'api', f'repos/{OWNER}/{name}/contents/{path}', '--silent'],
                          capture_output=True, text=True, timeout=60)
    return proc.returncode == 0


def owned_repos():
    repos, page = [], 1
    while True:
        batch = gh_json(f'user/repos?affiliation=owner&per_page=100&page={page}')
        repos.extend(r for r in batch if (r.get('owner') or {}).get('login') == OWNER)
        if len(batch) < 100:
            return repos
        page += 1


def wanted(code, repos=None, extra=None, path_check=has_path):
    """Names of roadmap repos missing from `code`, with the reason each one qualifies."""
    extra = set((os.environ.get('ADVANCE_ROADMAP_SYNC_REPOS', '') if extra is None else extra).split())
    plan = []
    for repo in repos if repos is not None else owned_repos():
        name = repo['name']
        if repo.get('archived') or repo.get('fork') or (Path(code) / name).exists():
            continue
        if name in extra:
            plan.append((name, 'listed in ADVANCE_ROADMAP_SYNC_REPOS'))
        elif path_check(name, 'ROADMAP.md'):
            plan.append((name, 'has ROADMAP.md'))
        elif path_check(name, 'docs/plans'):
            plan.append((name, 'has docs/plans'))
    return plan


def python_setup(repo):
    venv = repo / '.venv'
    subprocess.run([sys.executable, '-m', 'venv', str(venv)], check=True, capture_output=True, timeout=300)
    return [str(venv / 'bin' / 'pip'), 'install', '-r', 'requirements.txt']


def setup_command(repo):
    """The development setup for `repo`, or None when it declares nothing this machine can run."""
    own = repo / '.roadmap' / 'setup'
    if own.is_file() and os.access(own, os.X_OK):
        return [str(own)], '.roadmap/setup'
    for marker, command in SETUPS:
        if not (repo / marker).exists() or (marker in JS_LOCKFILES and not (repo / 'package.json').exists()):
            continue
        if command is None:
            return 'python', marker
        if shutil.which(command[0]):
            return command, marker
        return None, f'{marker} needs {command[0]}, which is not installed'
    return None, 'no setup declared'


def setup(repo):
    command, why = setup_command(repo)
    if command is None:
        return {'setup': 'skipped', 'reason': why}
    try:
        if command == 'python':
            command = python_setup(repo)
        proc = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=SETUP_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as error:
        return {'setup': 'failed', 'reason': f'{why}: {error}'}
    if proc.returncode != 0:
        return {'setup': 'failed', 'reason': f'{why}: exit {proc.returncode}: {(proc.stderr or proc.stdout).strip()[-300:]}'}
    env_note = ' (.env.example present; fill in .env by hand)' if (repo / '.env.example').exists() \
        and not (repo / '.env').exists() else ''
    return {'setup': 'done', 'reason': why + env_note}


def clone(code, name):
    target = Path(code) / name
    proc = subprocess.run(['gh', 'repo', 'clone', f'{OWNER}/{name}', str(target)],
                          capture_output=True, text=True, timeout=CLONE_TIMEOUT_S)
    if proc.returncode != 0:
        shutil.rmtree(target, ignore_errors=True)
        raise RuntimeError((proc.stderr or proc.stdout).strip()[:300] or 'clone failed')
    return target


def sync(code, dry_run=False, repos=None, path_check=has_path, cloner=clone, log=print):
    """Clone and set up every missing roadmap repo. Returns the per-repo results."""
    started = time.time()
    try:
        plan = wanted(code, repos=repos, path_check=path_check)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        log(f'repo sync: could not list GitHub repos: {error}')
        return [{'repo': None, 'clone': 'failed', 'reason': str(error)}]
    results = []
    for name, why in plan:
        if dry_run:
            results.append({'repo': name, 'clone': 'would clone', 'reason': why})
            continue
        try:
            target = cloner(code, name)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            results.append({'repo': name, 'clone': 'failed', 'reason': str(error)})
            log(f'repo sync: could not clone {name}: {error}')
            continue
        result = {'repo': name, 'clone': 'done', 'reason': why, **setup(target)}
        results.append(result)
        log(f'repo sync: cloned {name} ({why}); setup {result["setup"]}: {result["reason"]}')
    if not dry_run:
        ROOT.mkdir(parents=True, exist_ok=True)
        (ROOT / 'repo-sync.json').write_text(json.dumps({
            'at': datetime.now().isoformat(timespec='seconds'), 'seconds': int(time.time() - started),
            'results': results}, indent=2) + '\n')
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--code-dir', default=os.environ.get('PERSONAL_CODE_DIR'))
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    if not args.code_dir:
        parser.error('no personal code dir (set PERSONAL_CODE_DIR or pass --code-dir)')
    results = sync(args.code_dir, dry_run=args.dry_run)
    print(json.dumps(results, indent=2))
    return 1 if any(r.get('clone') == 'failed' for r in results) else 0


if __name__ == '__main__':
    sys.exit(main())

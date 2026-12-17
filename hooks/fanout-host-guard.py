#!/usr/bin/env python3
"""Keep heavy Agent, Workflow and Codex spawn calls off jake1."""
import json
import os
from pathlib import Path
import re
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from host_mem import JAKE2_ID, local_hot, local_sample, work_laptop

HEAVY_ROLES = {'implementer', 'ui-hygiene', 'ux-reviewer'}
READ_ONLY_ROLES = {'explore', 'explorer', 'researcher', 'plan', 'reviewer', 'claude-reviewer',
                   'codex-reviewer', 'ops-investigator', 'prod-reader', 'web-fetch'}
HEAVY_BRIEF = re.compile(
    r'\b(?:[a-z0-9_-]*type-?check\b|tsc\b|vitest\b|jest\b|pytest\b|playwright\b|'
    r'cypress\b|(?:use|open|launch|drive)\s+(?:a\s+|the\s+)?browser\b|browser\b|'
    r'dev[ -]server\b|worktree\s+add\b|install\s+(?:the\s+)?(?:deps|dependencies|packages)\b|'
    r'(?:pnpm|npm|yarn|bun)\s+(?:i|install|ci|(?:(?:run|exec)\s+)?(?:test|dev|build)[\w:-]*)\b|'
    r'(?:run|execute)\s+(?:the\s+)?(?:(?:unit|integration|e2e|automated)\s+)?tests?\b)',
    re.I,
)
BYPASS = re.compile(r'^\s*fanout-local-ok:[ \t]*\S', re.M)
OPAQUE = re.compile(r'gAAAA[A-Za-z0-9_=-]{40,}\Z')


def denial(data):
    name = data.get('tool_name')
    if name not in ('Agent', 'Task', 'Workflow', 'spawn_agent', 'collaborationspawn_agent'):
        return None
    sample = local_sample()
    if local_hot(sample):
        used = sample['used_pct']
        usage = f'{used:g}% used' if used is not None else 'usage unavailable'
        return (f'Fan-out paused on jake1 ({usage}, pressure: {sample["pressure"]}). '
                'Check local headroom with host-mem check --host local, or place heavy work on jake2.')
    arguments = data.get('tool_input') or {}
    role = str(arguments.get('subagent_type') or arguments.get('agent_type') or '').lower()
    brief = '\n'.join(str(arguments.get(key) or '') for key in ('prompt', 'message', 'script', 'code', 'description'))
    opaque = any(OPAQUE.fullmatch(str(arguments.get(key, ''))) for key in ('message', 'prompt'))
    if BYPASS.search(brief) or role in READ_ONLY_ROLES:
        return None
    if role in HEAVY_ROLES or HEAVY_BRIEF.search(brief) or opaque:
        reason = ('An encrypted brief requires a read-only role for local placement.'
                  if opaque else 'Heavy agent work belongs on jake2.')
        return (f'{reason} Run host-mem check --host jake2, then, if there is headroom, '
                f'superset workspaces create --host {JAKE2_ID} --project <id> --branch <name> '
                '--agent <claude|codex> --prompt "<brief>". If jake2 is held, run host-mem wait --host jake2. '
                'For an approved local fallback with headroom, include fanout-local-ok: <reason> '
                'at the start of a readable brief, or launch a single local workspace.')
    return None


def main():
    def timeout(_signum, _frame):
        os.write(2, b'fanout-host-guard: deadline reached; allowing tool\n')
        os._exit(0)

    for sig in (signal.SIGALRM, signal.SIGTERM):
        signal.signal(sig, timeout)
    signal.setitimer(signal.ITIMER_REAL, 4.5)
    try:
        if work_laptop():
            reason = denial(json.load(sys.stdin))
            if reason:
                print(f'Blocked by fanout-host-guard: {reason}', file=sys.stderr)
                return 2
    except Exception as error:
        print(f'fanout-host-guard: check skipped ({type(error).__name__}); allowing tool', file=sys.stderr)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return 0


if __name__ == '__main__':
    sys.exit(main())

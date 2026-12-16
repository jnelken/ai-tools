#!/usr/bin/env python3
"""Reap completed local workspaces through one fail-closed eligibility gate.

reap.py [--dry-run] [--grace-min N]
reap.py --workspace ID [--expected-head FULL_SHA] [--expected-pr OWNER/REPO#N]
        [--caller-terminal EXACT_ID] [--check] [--automatic]
        [--watcher-terminal EXACT_ID --watcher-since EPOCH]

Sweep, board and legacy shell callers all reach remove_workspace. Checks never
remove anything. Automatic callers use grace and cannot exempt a terminal; a merge
watch may name the tab that registered it, which then needs no fresh sign-off if
nothing was typed into it after the watch was registered (terminal_policy.watch_released).
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from terminal_policy import bindings, classify, dormant_tabs, reconcile

HOME = os.path.expanduser('~')
STATE = os.path.join(HOME, '.claude', 'state')
PR_LEDGER = os.path.join(STATE, 'pr-review-posted.jsonl')
HANDOFF_SIGNOFF = "⛏️ Handoff complete — this tab is reapable"
ROOT_BRANCHES = {'main', 'master'}
SHA = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')


class Refusal(Exception):
    def __init__(self, reason, retryable=False, failed=False):
        super().__init__(reason)
        self.retryable, self.failed = retryable, failed


def log(message):
    print(f'{dt.datetime.now():%F %T} {message}', file=sys.stderr, flush=True)


def run(*cmd, check=True):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal(f'{cmd[0]} unavailable: {exc}', retryable=True) from exc
    if check and res.returncode:
        raise Refusal(f'{" ".join(cmd[:4])} failed: {(res.stderr or res.stdout).strip()[:300]}', retryable=True)
    return res


def sjson(*args):
    try:
        data = json.loads(run('superset', *args, '--json').stdout)
        return data['data'] if isinstance(data, dict) and 'data' in data else data
    except ValueError as exc:
        raise Refusal('host service returned invalid JSON; restore host service', True) from exc


def objects(value, label):
    if not isinstance(value, list) or any(not isinstance(v, dict) or not v.get('id') for v in value):
        raise Refusal(f'{label} returned incomplete data', True)
    if len({v['id'] for v in value}) != len(value):
        raise Refusal(f'{label} returned duplicate IDs', True)
    return value


def context(ws_id):
    snapshot = sjson('snapshot')
    workspaces = objects(sjson('workspaces', 'list', '--local'), 'workspaces list')
    projects = objects(sjson('projects', 'list', '--local'), 'projects list')
    if not isinstance(snapshot, dict):
        raise Refusal('workspace snapshot missing', True)
    snapshots = objects(snapshot.get('workspaces'), 'snapshot')
    w = next((w for w in workspaces if w['id'] == ws_id), None)
    if not w:
        raise Refusal('workspace not found on this Mac; verify target ID')
    snap = next((w for w in snapshots if w['id'] == ws_id), None)
    try:
        listed = sjson('terminals', 'list', '--workspace', ws_id, '--local')
        terms = reconcile(snap, listed, ws_id)
        bind = bindings(HOME)
        # Dormant tabs (no PTY since a GUI restart) are tabs, not an empty workspace.
        terms += dormant_tabs(HOME, ws_id, [t['terminalId'] for t in listed['sessions']], bind)
    except ValueError as exc:
        raise Refusal(str(exc), True) from exc
    root = next((p.get('path') for p in projects if p['id'] == w.get('projectId')), None)
    return dict(workspace=ws_id, root=root, wt=w.get('worktreePath'), branch=w.get('branch'),
                project=w.get('projectId'), type=w.get('type'), terms=terms, bindings=bind,
                last_activity=w.get('lastActivityAt'))


def identity(c):
    return tuple(c[k] for k in ('workspace', 'project', 'type', 'root', 'wt', 'branch'))


def is_root(c):
    return (c['type'] != 'worktree' or not c['wt'] or not c['root']
            or os.path.realpath(c['wt']) == os.path.realpath(c['root']) or c['branch'] in ROOT_BRANCHES)


def git(path, *args):
    return run('git', '-C', path, *args).stdout.strip()


def registrations(root):
    data = git(root, 'worktree', 'list', '--porcelain', '-z')
    return [dict(line.split(' ', 1) if ' ' in line else (line, '')
                 for line in block.split('\0') if line) for block in data.split('\0\0') if block]


def worktree_visits(wt):
    """Commits this worktree's HEAD has pointed at, with the reflog's first timestamp."""
    rows = git(wt, 'reflog', 'show', '--date=unix', '--format=%H %gd', 'HEAD').splitlines()
    visits = {}
    for row in rows:
        sha, _, ref = row.partition(' ')
        stamp = re.search(r'@\{(\d+)\}', ref)
        if stamp:
            visits[sha] = min(int(stamp[1]), visits.get(sha, int(stamp[1])))
    return visits


def stash_may_be_local(visits, base, when):
    """An unlabeled stash (lint-staged backups) records HEAD as its first parent.

    It can only come from this worktree when that base is a commit this worktree's HEAD
    visited and the stash is no older than the worktree. Stashes from other worktrees, or
    older than this one, are shared repo state and never block the reap. An empty reflog
    is unknown, so it blocks.
    """
    if not visits:
        return True
    return base in visits and when >= min(visits.values())


def local_proof(c, head):
    root, wt, branch = c['root'], c['wt'], c['branch']
    if is_root(c) or not branch:
        raise Refusal('root checkout or incomplete worktree identity; only tab closure is allowed')
    if any(os.path.islink(p) or os.path.realpath(p) != os.path.abspath(p) for p in (root, wt)):
        raise Refusal('root/worktree path is a symlink or alias; verify canonical identity')
    if not os.path.isdir(wt):
        raise Refusal('worktree folder missing; inspect recovery journal')
    if git(root, 'rev-parse', '--show-toplevel') != root or git(wt, 'rev-parse', '--show-toplevel') != wt:
        raise Refusal('root or worktree target identity changed')
    # git can return .git relative to -C; resolve it against that checkout.
    common = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if common != os.path.join(root, '.git') or git(wt, 'rev-parse', '--path-format=absolute', '--git-common-dir') != common:
        raise Refusal('root is not the primary checkout or worktree belongs to another repository')
    rows = [r for r in registrations(root) if r.get('worktree') == wt]
    if len(rows) != 1 or rows[0].get('branch') != f'refs/heads/{branch}' or rows[0].get('HEAD') != head:
        raise Refusal('worktree registration, branch or HEAD changed')
    if 'locked' in rows[0] or 'prunable' in rows[0]:
        raise Refusal('worktree is locked or prunable; inspect it manually')
    if git(wt, 'rev-parse', 'HEAD') != head or git(root, 'rev-parse', f'refs/heads/{branch}') != head:
        raise Refusal('expected HEAD changed; re-evaluate the new work')
    if git(wt, 'status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none'):
        raise Refusal('uncommitted changes; preserve or finish the work')
    for rel in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer'):
        path = git(wt, 'rev-parse', '--git-path', rel)
        if os.path.exists(path if os.path.isabs(path) else os.path.join(wt, path)):
            raise Refusal('git operation in progress; finish it first')
    visited = worktree_visits(wt)
    for entry in git(wt, 'stash', 'list', '--format=%gs%x00%P%x00%ct').splitlines():
        subject, parents, when = entry.split('\0')
        match = re.match(r'^(?:On|WIP on) ([^:]+):', subject)
        if match:
            if match[1] == branch:
                raise Refusal('branch has stashed changes; preserve or finish the work')
        elif stash_may_be_local(visited, parents.split()[0] if parents else '', int(when or 0)):
            raise Refusal('unclassified stash may belong to this worktree; preserve and classify it')
    for rel in ('.in-progress', '.claude/IN_PROGRESS.md', 'IN_PROGRESS.md'):
        p = Path(wt, rel)
        if p.exists() and run('git', '-C', wt, 'check-ignore', '-q', rel, check=False).returncode == 0:
            raise Refusal(f'gitignored {rel} would be lost; preserve the handoff')
    owners(c)


# Same grammar as LEASE in advance-roadmap/lib/inprogress.py (reap.py runs isolated, so it is copied).
# A line that mentions `- Lease:` but does not match is unparseable and counts as pending.
LEASE_LINE = re.compile(
    r'^[ \t]+- Lease: (?P<session>[A-Za-z0-9_.:-]{1,160}) \| (?P<provider>[^|\n]+) \| '
    r'(?P<host>[^|\n]+) \| expected (?P<expected>\d{4}-\d\d-\d\dT\d\d:\d\dZ)[ \t]*$'
)


def owner_needles(c):
    """What a pending item or lease must name to be this workspace's. Odd identity refuses."""
    needles = [c.get('workspace'), c.get('wt'), c.get('branch')]
    if any(not isinstance(n, str) or not n for n in needles):
        raise Refusal('workspace identity incomplete; cannot prove pending ownership unrelated')
    term_ids = {t['id'] for t in c['terms']}
    for tid, row in c['bindings'].items():
        if tid in term_ids and row.get('agent_session_id'):
            needles.append(str(row['agent_session_id']))
    # Short forms people write in a note: worktree folder, branch without its prefix, ~ path, short id.
    # Over-matching only blocks a reap, so the floors are low.
    wt, branch, ws = c['wt'].rstrip('/'), c['branch'], c['workspace']
    short = [os.path.basename(wt), branch.rsplit('/', 1)[-1], ws[:8]]
    if wt.startswith(HOME + '/'):
        short.append('~' + wt[len(HOME):])
    return list(dict.fromkeys(needles + [n for n in short if len(n) >= 6]))


def owners(c):
    """Only proven unrelated pending ownership can be ignored. Never edit owner state.

    A lease (or open item) blocks only when its block names this workspace id, worktree path,
    branch or a bound agent session id (the lease's own session field included). A lease naming
    none of them belongs to someone else. The lease's expected time is a hint, never an expiry,
    and a lease that cannot be parsed still blocks.
    """
    needles = owner_needles(c)
    for rel in ('.in-progress/claimed.md', '.in-progress/owners.md', '.in-progress/open.md',
                '.claude/IN_PROGRESS.md', 'IN_PROGRESS.md'):
        path = Path(c['root'], rel)
        if not path.exists():
            continue
        try:
            content = path.read_text()
        except (OSError, UnicodeDecodeError) as exc:
            raise Refusal(f'pending owner file {rel} unreadable ({exc}); settle ownership first') from exc
        for block in re.split(r'(?=^- \[|^<!-- agent-work:)', content, flags=re.M):
            low = block.lower()
            named = any(n.lower() in low for n in needles)
            item = next((ln.strip() for ln in block.splitlines() if ln.strip()), '')[:60]
            if '- Lease:' in block:
                rows = [ln for ln in block.splitlines() if '- Lease:' in ln]
                if any(not LEASE_LINE.match(ln) for ln in rows):
                    raise Refusal(f'unparseable lease in {rel} ({item}); settle ownership first')
                if named:
                    raise Refusal(f'pending owner/lease naming this workspace in {rel} ({item}); settle ownership first')
            elif named and re.search(r'^- \[ \]', block, re.M):
                raise Refusal(f'pending owner/lease naming this workspace in {rel} ({item}); settle ownership first')
    queue = Path(os.environ.get('ADVANCE_ROADMAP_ROOT', Path(HOME, '.claude/automations/advance-roadmap')))
    db = queue / 'workqueue.sqlite3'
    if db.exists():
        try:
            with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
                for (raw,) in conn.execute("select plan from work where state != 'done'"):
                    plan = json.loads(raw)
                    if not isinstance(plan, dict) or not plan.get('branch'):
                        raise Refusal('unclassified pending work owner; reconcile work queue')
                    if plan['branch'] == c['branch']:
                        raise Refusal('branch has a pending work owner; finish or release it')
        except (sqlite3.Error, ValueError) as exc:
            raise Refusal(f'pending owner lookup failed: {exc}', True) from exc
    for path in sorted(Path(c['root']).parent.glob('.advance-roadmap/pending-plan*.json')):
        saved = json.loads(path.read_text())
        plan = saved.get('orchestrator') or saved
        if not isinstance(plan, dict) or not plan.get('branch') or plan['branch'] == c['branch']:
            raise Refusal('pending assignment owns or may own this branch; reconcile it first')


def branch_prs(c, head, expected_pr):
    url = git(c['root'], 'config', '--get', 'remote.origin.url')
    match = re.search(r'github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$', url)
    if not match:
        raise Refusal('origin is not a GitHub repo')
    slug = match[1]
    if expected_pr and expected_pr.rsplit('#', 1)[0].lower() != slug.lower():
        raise Refusal('expected PR repository does not match workspace origin')
    def prs(*flags):
        try:
            data = json.loads(run('gh', 'pr', 'list', '--repo', slug, *flags, '--json',
                                  'number,state,headRefOid,headRefName', '--limit', '100').stdout)
        except ValueError as exc:
            raise Refusal('PR lookup returned invalid data', True) from exc
        if not isinstance(data, list) or any(not isinstance(p, dict) or not isinstance(p.get('number'), int)
                                             or p.get('state') not in ('OPEN', 'CLOSED', 'MERGED') for p in data):
            raise Refusal('PR lookup returned incomplete data', True)
        if len(data) == 100:
            raise Refusal('PR lookup truncated; inspect all branch PRs')
        return data
    history = prs('--head', c['branch'], '--state', 'all')
    if prs('--base', c['branch'], '--state', 'open'):
        raise Refusal('an OPEN PR uses this branch as base')
    if any(p['state'] == 'OPEN' for p in history):
        raise Refusal('branch has an OPEN PR')
    remote = git(c['root'], 'ls-remote', '--heads', 'origin', f'refs/heads/{c["branch"]}')
    if remote and remote.split()[0] != head:
        raise Refusal('branch has unpushed commits or remote HEAD changed; reconcile it first')
    return slug, history


def pr_evidence(c, head, expected_pr=None, manual_pr_state=None):
    slug, history = branch_prs(c, head, expected_pr)
    if manual_pr_state == 'empty':
        if history:
            raise Refusal('workspace has PR history and is not an empty branch')
        remote = git(c['root'], 'ls-remote', 'origin', 'HEAD').split()
        if len(remote) != 2 or remote[1] != 'HEAD' or not SHA.fullmatch(remote[0]):
            raise Refusal('cannot verify the remote default branch')
        if run('git', '-C', c['root'], 'merge-base', '--is-ancestor', head, remote[0], check=False).returncode:
            raise Refusal('branch has commits outside the remote default branch')
        return slug, None
    if manual_pr_state == 'closed':
        if (not history or any(p['state'] != 'CLOSED' for p in history)
                or not any(p.get('headRefName') == c['branch'] and p.get('headRefOid') == head for p in history)):
            raise Refusal('local HEAD is not the published tip of an abandoned PR')
        return slug, None
    merged = [p for p in history if p['state'] == 'MERGED'
              and p.get('headRefName') == c['branch']
              and (not expected_pr or p['number'] == int(expected_pr.rsplit('#', 1)[1]))]
    if not merged:
        raise Refusal('no MERGED PR for the branch matching expected PR' if expected_pr else 'no MERGED PR for the branch')
    for p in merged:
        if p.get('headRefOid') == head:
            return slug, p['number']
        carried = run('gh', 'api', f'repos/{slug}/pulls/{p["number"]}/commits', '--paginate', '--jq', '.[].sha').stdout.split()
        if head in carried:
            return slug, p['number']
    raise Refusal('HEAD has commits no merged PR carried; expected HEAD must be published and merged')


def terminal_proof(c, automatic, grace_min, caller=None, watcher=None):
    now = float(os.environ.get('REAP_SSWTS_NOW') or time.time())
    verdicts = {}
    if automatic and not c['terms']:
        activity = c.get('last_activity')
        if not isinstance(activity, (float, int)) or activity <= 0:
            raise Refusal('no terminal or workspace activity proof for automatic grace')
        if now - activity / 1000 < grace_min * 60:
            raise Refusal('workspace active within grace period', True)
    for term in c['terms']:
        row = c['bindings'].get(term['id'], {})
        if row.get('workspace_id', c['workspace']) != c['workspace']:
            raise Refusal('terminal binding workspace identity differs from target')
        try:
            verdicts[term['id']] = classify(term, c['bindings'], HOME, now,
                grace_min * 60 if automatic else 0,
                lambda tid: sjson('terminals', 'read', '--workspace', c['workspace'], '--terminal', tid,
                                  '--local', '--max-lines', '150'), caller=None if automatic else caller,
                watcher=watcher)
        except (ValueError, OSError) as exc:
            reason = str(exc)
            raise Refusal(reason, any(s in reason for s in ('within grace', ' working', ' starting'))) from exc
    return verdicts


def evaluate(ws_id, head=None, expected_pr=None, caller=None, automatic=False, grace_min=60, expected=None,
             manual_pr_state=None, watcher=None):
    c = context(ws_id)
    gates = [['worktree, not a root checkout', False, c['wt'] or '-'],
             ['no tab working, waiting or running a command', False, 'not checked'],
             ['clean tree, nothing to lose, PR merged, none open, HEAD carried', False, 'not checked']]
    try:
        if is_root(c):
            raise Refusal('root checkout; only tab closure is allowed')
        if expected and identity(c) != identity(expected):
            raise Refusal('workspace target identity changed; inspect the new target')
        gates[0][1] = True
        verdicts = terminal_proof(c, automatic, grace_min, caller, watcher)
        if any(v[1] == HANDOFF_SIGNOFF for v in verdicts.values()):
            raise Refusal('tab-only handoff marker; close that exact tab, preserve the workspace')
        gates[1][1:] = [True, f'{len(c["terms"])} terminal(s) verified']
        head = head or git(c['wt'], 'rev-parse', 'HEAD')
        if not SHA.fullmatch(head):
            raise Refusal('expected HEAD must be a full commit SHA')
        local_proof(c, head)
        pr = pr_evidence(c, head, expected_pr, manual_pr_state)
        # Network and transcript reads can take time. Local identity/state is checked last too.
        local_proof(c, head)
        evidence = f'confirmed {manual_pr_state} branch @ {head}' if manual_pr_state else f'{pr[0]}#{pr[1]} merged @ {head}'
        gates[2][1:] = [True, evidence]
        return c, head, pr, result(True, 'eligible', False, 'all safety gates passed', ws_id, gates, branch=c['branch'])
    except Refusal as exc:
        next(g for g in gates if not g[1])[2] = str(exc)
        return c, head, None, result(False, 'blocked', exc.retryable, str(exc), ws_id, gates)


def result(ok, status, retryable, reason, workspace=None, gates=None, **extra):
    return dict(ok=ok, status=status, retryable=retryable, reason=reason,
                workspace=workspace, gates=gates or [], **extra)


def journal(c, head, pr, stage, recovery):
    path = Path(STATE, 'reap-recovery.jsonl')
    with path.open('a') as stream:
        stream.write(json.dumps(dict(workspace=c['workspace'], root=c['root'], worktree=c['wt'],
                                    branch=c['branch'], head=head, pr=pr, stage=stage,
                                    recovery_ref=recovery, at=time.time())) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    return str(path)


def drop_ledger_entry(slug, number):
    path = Path(PR_LEDGER)
    if not path.exists():
        return
    # Serialize with the ledger writer's lock rather than rewriting other sessions' entries.
    with open(os.path.join(STATE, 'pr-review-queue.lock'), 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Refusal('PR ledger lock busy; workspace removed, reconcile the retained ledger entry',
                          failed=True) from exc
        keep = []
        for line in path.read_text().splitlines(keepends=True):
            try:
                entry = json.loads(line)
            except ValueError:
                keep.append(line)
                continue
            if not (entry.get('repo') == slug and entry.get('pr') == number):
                keep.append(line)
        temporary = path.with_name(path.name + '.reap-tmp')
        temporary.write_text(''.join(keep))
        os.replace(temporary, path)


def absent(c):
    return not os.path.lexists(c['wt']) and not any(r.get('worktree') == c['wt'] for r in registrations(c['root']))


def verify_archived_terminals(ws_id):
    proc = run('superset', 'terminals', 'list', '--workspace', ws_id, '--local', '--json', check=False)
    if proc.returncode:
        # The live CLI cannot enumerate terminals after the workspace is archived.
        # Accept only the exact missing-workspace response, after the active list
        # independently confirmed that the workspace is gone.
        absent_workspace = rf'^Error: Workspace not found on host [0-9a-f]+: {re.escape(ws_id)}$'
        if re.search(absent_workspace, proc.stderr, re.M):
            return
        raise Refusal('cannot verify terminal cleanup', failed=True)
    data = json.loads(proc.stdout)
    if isinstance(data, dict) and 'data' in data:
        data = data['data']
    if not isinstance(data, dict) or not isinstance(data.get('sessions'), list):
        raise Refusal('cannot verify terminal cleanup', failed=True)
    if any(not isinstance(t, dict) or t.get('exited') is not True for t in data['sessions']):
        raise Refusal('archive left live terminals. Inspect partial cleanup.', failed=True)


def remove_workspace(c, head, pr, args):
    """Single owner of workspace removal: sweep, --workspace, and the shell delegate here.

    Never force-remove a worktree. Keep a durable recovery ref before removing the
    directory; archive only after git confirms removal. Delete the branch by CAS.
    """
    if args.dry_run:
        return result(True, 'eligible', False, 'dry run; all safety gates passed', c['workspace'])
    # A direct queue command may itself run inside the target worktree.
    os.chdir('/')
    recovery = f'refs/reap-recovery/{hashlib.sha256(c["workspace"].encode()).hexdigest()[:16]}/{head}'
    started = False
    try:
        # Refresh everything, pinning the identity and HEAD chosen by the first check.
        fresh, _, _, checked = evaluate(c['workspace'], head, args.expected_pr, args.caller_terminal,
                                        args.automatic, args.grace_min, c, args.manual_pr_state, watcher_of(args))
        if not checked['ok']:
            return checked
        git(c['root'], 'update-ref', recovery, head)
        journal(c, head, pr, 'prepared', recovery)
        # Refresh terminal state after the network checks, then check git last.
        fresh = context(c['workspace'])
        if identity(fresh) != identity(c):
            raise Refusal('workspace identity changed before worktree removal')
        terminal_proof(fresh, args.automatic, args.grace_min, args.caller_terminal, watcher_of(args))
        local_proof(fresh, head)
        started = True
        removal = run('git', '-C', c['root'], 'worktree', 'remove', '--', c['wt'], check=False)
        if removal.returncode:
            # Dirty/HEAD races are permanent blockers, even though they appeared late.
            local_proof(fresh, head)
            raise Refusal(f'worktree removal failed: {(removal.stderr or removal.stdout).strip()[:300]}', failed=True)
        if not absent(c):
            raise Refusal('worktree removal postcondition failed', failed=True)
        journal(c, head, pr, 'worktree-removed', recovery)
        # A workspace may have been repointed or gained a live sibling in the meantime.
        fresh = context(c['workspace'])
        if identity(fresh) != identity(c):
            raise Refusal('workspace identity changed before archive', failed=True)
        terminal_proof(fresh, args.automatic, args.grace_min, args.caller_terminal, watcher_of(args))
        owners(fresh)
        if not absent(c) or git(c['root'], 'rev-parse', f'refs/heads/{c["branch"]}') != head:
            raise Refusal('worktree or HEAD changed before archive; left new work intact', failed=True)
        run('superset', 'workspaces', 'archive', c['workspace'], '--local')
        if not absent(c):
            raise Refusal('archive left or recreated a worktree; manual recovery required', failed=True)
        active = objects(sjson('workspaces', 'list', '--local'), 'workspaces list')
        if any(w['id'] == c['workspace'] for w in active):
            raise Refusal('archive did not remove the active workspace', failed=True)
        verify_archived_terminals(c['workspace'])
        owners(c)
        pr_evidence(c, head, args.expected_pr, args.manual_pr_state)
        if not absent(c) or any(r.get('branch') == f'refs/heads/{c["branch"]}' for r in registrations(c['root'])):
            raise Refusal('worktree or checked-out branch reappeared before branch deletion', failed=True)
        # compare-and-delete refuses a branch changed by another process.
        git(c['root'], 'update-ref', '-d', f'refs/heads/{c["branch"]}', head)
        if run('git', '-C', c['root'], 'show-ref', '--verify', '--quiet', f'refs/heads/{c["branch"]}', check=False).returncode != 1:
            raise Refusal('branch deletion postcondition failed', failed=True)
        recovery_log = journal(c, head, pr, 'complete', recovery)
        if pr[1] is not None:
            try:
                drop_ledger_entry(*pr)
            except (Refusal, OSError, ValueError, AttributeError) as exc:
                log(f'{c["branch"]}: reap complete. PR ledger update requires attention ({exc}).')
        return result(True, 'reaped', False, 'workspace, worktree, branch and terminals removed and verified',
                      c['workspace'], branch=c['branch'], recovery_ref=recovery, recovery_log=recovery_log)
    except Refusal as exc:
        if started:
            journal(c, head, pr, 'failed: ' + str(exc), recovery)
        return result(False, 'failed' if started or exc.failed else 'blocked', exc.retryable and not started,
                      f'{exc}; recovery: {recovery}' if started else str(exc), c['workspace'], recovery_ref=recovery)


def close_tab(ws_id, tid, dry, grace_min, line):
    # Re-read the exact binding, transcript, prompt and terminal ID before closing.
    c = context(ws_id)
    term = next((t for t in c['terms'] if t['id'] == tid), None)
    if not term:
        raise Refusal('tab changed before closure', True)
    scoped = dict(c, terms=[term])
    if terminal_proof(scoped, True, grace_min).get(tid) != ('reapable', line):
        raise Refusal('tab transcript changed before closure')
    if not dry:
        try:
            run('superset', 'terminals', 'close', '--workspace', ws_id, '--terminal', tid, '--local')
        except Refusal as exc:
            raise Refusal(str(exc), exc.retryable, failed=True) from exc
        listed = sjson('terminals', 'list', '--workspace', ws_id, '--local')
        if not isinstance(listed, dict) or not isinstance(listed.get('sessions'), list) or any(
                t.get('terminalId') == tid and t.get('exited') is not True for t in listed['sessions']):
            raise Refusal('terminal close postcondition failed', failed=True)


def sweep(args):
    outputs = []
    for w in objects(sjson('workspaces', 'list', '--local'), 'workspaces list'):
        try:
            c = context(w['id'])
            eligible = {}
            # Root and exact handoff closure are tab-only, independent of busy siblings.
            for t in c['terms']:
                # A dormant tab has no live terminal to close; it only gates the workspace.
                if t['id'] == os.environ.get('SUPERSET_TERMINAL_ID') or t.get('dormant'):
                    continue
                try:
                    scoped = dict(c, terms=[t])
                    eligible.update(terminal_proof(scoped, True, args.grace_min))
                except Refusal:
                    pass
            handoffs = [(tid, line) for tid, (kind, line) in eligible.items()
                        if kind == 'reapable' and line == HANDOFF_SIGNOFF]
            root_tabs = [(tid, line) for tid, (kind, line) in eligible.items()
                         if kind == 'reapable' and line and line.startswith('⛏')]
            if handoffs or is_root(c):
                for tid, line in handoffs or root_tabs:
                    close_tab(w['id'], tid, args.dry_run, args.grace_min, line)
                    log(f'{"DRY " if args.dry_run else ""}close {"handoff" if handoffs else "root"} tab: {tid}')
                continue
            checked_c, head, pr, checked = evaluate(w['id'], automatic=True, grace_min=args.grace_min)
            if checked['ok']:
                checked = remove_workspace(checked_c, head, pr, args)
            log(f'{w.get("name", w["id"])}: {checked["reason"]}')
            outputs.append(checked)
        except Refusal as exc:
            outputs.append(result(False, 'failed' if exc.failed else 'blocked', exc.retryable, str(exc), w['id']))
    blocked = [o for o in outputs if not o['ok']]
    failed = any(o['status'] == 'failed' for o in blocked)
    status = 'failed' if failed else 'blocked' if blocked else 'eligible' if args.dry_run else 'reaped'
    return result(not blocked, status, bool(blocked) and all(o['retryable'] for o in blocked),
                  'sweep completed' if not blocked else 'sweep has blockers or failed cleanup; inspect results', results=outputs)


def watcher_of(args):
    return (args.watcher_terminal, args.watcher_since) if args.watcher_terminal else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--workspace')
    ap.add_argument('--expected-head')
    ap.add_argument('--expected-pr')
    ap.add_argument('--caller-terminal')
    ap.add_argument('--watcher-terminal')
    ap.add_argument('--watcher-since', type=float)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--automatic', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--grace-min', type=int, default=int(os.environ.get('REAP_SSWTS_GRACE_MIN', '60')))
    # Legacy adapter supplies its recorded identity as additional assertions.
    ap.add_argument('--expected-root')
    ap.add_argument('--expected-worktree')
    ap.add_argument('--expected-branch')
    ap.add_argument('--manual-pr-state', choices=('empty', 'closed'))
    args = ap.parse_args()
    if args.check and not args.workspace:
        ap.error('--check needs --workspace')
    try:
        if not args.workspace and any((args.expected_head, args.expected_pr, args.caller_terminal,
                                        args.expected_root, args.expected_worktree, args.expected_branch)):
            raise Refusal('expected identity and caller terminal options require --workspace')
        if (args.watcher_terminal is None) != (args.watcher_since is None) or (
                args.watcher_terminal and not (args.workspace and args.expected_pr)):
            raise Refusal('a watcher terminal needs --watcher-since, --workspace and --expected-pr')
        if args.grace_min < 0:
            raise Refusal('grace must be nonnegative')
        if args.manual_pr_state and (not args.workspace or not args.expected_head or args.automatic
                                     or args.expected_pr or args.caller_terminal):
            raise Refusal('manual cleanup requires an exact workspace and HEAD, without a watcher or caller exemption')
        if args.expected_head and not SHA.fullmatch(args.expected_head):
            raise Refusal('expected HEAD must be a full commit SHA')
        if args.expected_pr and not re.fullmatch(r'[\w.-]+/[\w.-]+#[1-9][0-9]*', args.expected_pr):
            raise Refusal('expected PR must be OWNER/REPO#N')
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, 'reap-sswts.lock'), 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise Refusal('another reap holds the lock; retry later', True) from exc
            if args.workspace:
                c, head, pr, out = evaluate(args.workspace, args.expected_head, args.expected_pr,
                                            args.caller_terminal, args.automatic, args.grace_min,
                                            manual_pr_state=args.manual_pr_state, watcher=watcher_of(args))
                for key, value in (('root', args.expected_root), ('wt', args.expected_worktree), ('branch', args.expected_branch)):
                    if value is not None and c[key] != value:
                        raise Refusal(f'expected {key} does not match workspace target identity')
                if out['ok'] and not args.check:
                    out = remove_workspace(c, head, pr, args)
            else:
                args.automatic = True
                out = sweep(args)
    except Refusal as exc:
        out = result(False, 'failed' if exc.failed else 'blocked', exc.retryable, str(exc), args.workspace)
    except Exception as exc:
        # Malformed host/provider data must still honor the single-result CLI contract.
        out = result(False, 'failed', False, f'cannot verify safe cleanup: {type(exc).__name__}: {exc}', args.workspace)
    print(json.dumps(out), flush=True)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())

"""Fake host/GitHub CLIs, isolated HOME, and real disposable git worktrees only."""
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REAP = HERE.parent / 'reap.py'
SHELL = HERE.parents[2] / 'skills/self-destruct/scripts/reap-workspace.sh'
TEARDOWN = SHELL.with_name('teardown.sh')
NOW = 1_800_000_000
WS, TERM, ROOT_WS, ROOT_TERM = 'ws-1', 'term-1', 'ws-root', 'term-root'

FAKE_SUPERSET = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
d = Path(os.environ['FAKE_DIR'])
os.getcwd()  # Real host CLIs also need a valid working directory at startup.
a = [x for x in sys.argv[1:] if x != '--json']
def read(name): return json.loads((d / name).read_text())
def write(name, obj): (d / name).write_text(json.dumps(obj))
def flag(name): return a[a.index(name)+1]
with (d / 'calls').open('a') as out: out.write(json.dumps(a)+'\n')
if a[:1] == ['snapshot']:
    count = int((d/'snapcount').read_text())+1 if (d/'snapcount').exists() else 1
    (d/'snapcount').write_text(str(count))
    if count == 2 and (d/'mutate').exists():
        exec((d/'mutate').read_text())
    print((d/'snapshot.json').read_text())
elif a[:2] == ['workspaces','list']:
    print((d/'workspaces.json').read_text())
elif a[:2] == ['projects','list']:
    print((d/'projects.json').read_text())
elif a[:2] == ['terminals','list']:
    if (d/'hostfail').exists(): sys.exit('host unavailable')
    if (d/'postarchivecli').exists() and not any(w['id']==flag('--workspace') for w in read('workspaces.json')):
        sys.exit(f"Error: Workspace not found on host {'a'*32}: {flag('--workspace')}\n"
                 "Hint: Pass --host <id> if it lives on another machine")
    print(json.dumps(read('terminals.json').get(flag('--workspace'), {'sessions':[]})))
elif a[:2] == ['terminals','read']:
    print(json.dumps(read('screens.json').get(flag('--terminal'), {})))
elif a[:2] == ['terminals','close']:
    tid, ws = flag('--terminal'), flag('--workspace')
    if (d/'closefail').exists(): sys.exit('close failed')
    with (d/'closed').open('a') as out: out.write(tid+'\n')
    terms=read('terminals.json'); terms[ws]['sessions']=[t for t in terms[ws]['sessions'] if t['terminalId']!=tid]
    write('terminals.json',terms)
    snap=read('snapshot.json')
    for w in snap['workspaces']:
        if w['id']==ws: w['terminals']=[t for t in w['terminals'] if t['id']!=tid]
    write('snapshot.json',snap)
elif a[:2] == ['workspaces','archive']:
    with (d/'teardown').open('a') as out: out.write(a[2]+'\n')
    if (d/'archivefail').exists(): sys.exit('archive failed')
    if not (d/'archivepartial').exists():
        write('workspaces.json',[w for w in read('workspaces.json') if w['id']!=a[2]])
    if not (d/'terminalpartial').exists():
        terms=read('terminals.json'); terms[a[2]]={'sessions':[]}; write('terminals.json',terms)
else: sys.exit('unexpected fake superset call: '+str(a))
'''
FAKE_GH = r'''#!/usr/bin/env python3
import os, sys
from pathlib import Path
d=Path(os.environ['FAKE_DIR'])
if (d/'ghfail').exists(): sys.exit('GitHub unavailable')
if sys.argv[1:3]==['pr','list']:
    print((d/('dependents.json' if '--base' in sys.argv else 'prs.json')).read_text())
elif sys.argv[1]=='api': print((d/'commits.txt').read_text())
else: sys.exit('unexpected fake gh')
'''
# Intercept only races/failures; all other git behavior is real.
FAKE_GIT = r'''#!/usr/bin/env python3
import os, sys
from pathlib import Path
d=Path(os.environ['FAKE_DIR']); a=sys.argv[1:]
if 'remove' in a and 'worktree' in a:
    if (d/'removerace').exists():
        Path(a[-1], 'new-work.txt').write_text('do not lose')
    if (d/'removefail').exists(): sys.exit('remove refused')
if 'update-ref' in a and '-d' in a and (d/'branchrace').exists():
    import subprocess
    root=a[1]; ref=a[-2]
    new=subprocess.check_output(['/usr/bin/git','-C',root,'rev-parse','main'],text=True).strip()
    subprocess.check_call(['/usr/bin/git','-C',root,'update-ref',ref,new])
os.execv('/usr/bin/git',['git',*a])
'''


def sh(*cmd):
    return subprocess.run([str(x) for x in cmd], check=True, capture_output=True, text=True).stdout.strip()


class ReapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.home, self.fake, self.bin = [self.base / n for n in ('home', 'fake', 'bin')]
        for p in (self.home, self.fake, self.bin, self.home / '.claude/state'):
            p.mkdir(parents=True, exist_ok=True)
        for name, body in (('superset', FAKE_SUPERSET), ('gh', FAKE_GH), ('git', FAKE_GIT)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.root, self.wt, self.remote = [self.base / n for n in ('repo', 'wt', 'remote.git')]
        sh('git', 'init', '-q', '--bare', self.remote)
        sh('git', 'init', '-q', '-b', 'main', self.root)
        sh('git', '-C', self.root, 'remote', 'add', 'origin', 'git@github.com:acme/app.git')
        sh('git', '-C', self.root, 'config', f'url.{self.remote}.insteadOf', 'git@github.com:acme/app.git')
        self.commit(self.root, 'init')
        sh('git', '-C', self.root, 'worktree', 'add', '-q', '-b', 'feat', self.wt)
        self.commit(self.wt, 'work')
        self.head = sh('git', '-C', self.wt, 'rev-parse', 'HEAD')
        sh('git', '-C', self.wt, 'push', '-q', 'origin', 'feat')
        self.transcripts = {}
        self.terminals = [self.agent(TERM)]
        self.root_terminals = []
        self.list_overrides, self.screens = {}, {}
        self.prs = [dict(number=7, state='MERGED', headRefOid=self.head, headRefName='feat')]
        self.pr_commits, self.dependents = self.head, []
        self.omit_snapshot = False
        self.extra_env = {}
        # host.db terminal_sessions rows: (id, workspace, status, custom_title, dispose_requested_at)
        self.session_rows, self.no_sessions_table, self.last_activity = [], False, None
        self.resumed_into = {}
        self.signoff(TERM, '⛏️ Reapable', 120)

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, path, message):
        sh('git', '-C', path, '-c', 'user.name=t', '-c', 'user.email=t@t',
           'commit', '-q', '--allow-empty', '-m', message)

    def agent(self, tid, provider='claude', state='idle'):
        return dict(id=tid, title='agent', agent=dict(id=provider, state=state))

    def signoff(self, term, last_line='✅ Done', age_min=120, then_user=False, provider='claude', complete=True):
        timestamp = dt.datetime.fromtimestamp(NOW-age_min*60, dt.timezone.utc).isoformat()
        if provider == 'claude':
            entries = [dict(type='user', timestamp=timestamp, message=dict(content='do it')),
                       dict(type='assistant', timestamp=timestamp, message=dict(
                           stop_reason='end_turn' if complete else 'tool_use',
                           content=[dict(type='text', text='All done.\n\n'+last_line)]))]
            if then_user:
                entries.append(dict(type='user', timestamp=timestamp, message=dict(content='wait, more work')))
        else:
            entries = [dict(type='session_meta', payload=dict(id='session-'+term)),
                       dict(type='event_msg', timestamp=timestamp, payload=dict(type='task_started')),
                       dict(type='response_item', timestamp=timestamp, payload=dict(type='message', role='assistant',
                            phase='final_answer', content=[dict(type='output_text', text=last_line)]))]
            if complete:
                entries.append(dict(type='event_msg', timestamp=timestamp, payload=dict(type='task_complete')))
            if then_user:
                entries.append(dict(type='event_msg', timestamp=timestamp, payload=dict(type='user_message', message='more work')))
        path = self.base / f'{term}.jsonl'
        path.write_text(''.join(json.dumps(e)+'\n' for e in entries))
        os.utime(path, (NOW-age_min*60, NOW-age_min*60))
        self.transcripts[term] = (str(path), provider, 'session-'+term)
        self.screens[term] = dict(text=f'{last_line}\n\n'+('› ' if provider=='codex' else '❯ '))

    def write(self, name, obj):
        (self.fake / name).write_text(obj if isinstance(obj, str) else json.dumps(obj))

    def prepare(self):
        snap = [dict(id=WS, name='#7 feat', branch='feat', terminals=self.terminals),
                dict(id=ROOT_WS, name='local', branch='main', terminals=self.root_terminals)]
        if self.omit_snapshot:
            snap = [s for s in snap if s['id'] != WS]
        self.write('snapshot.json', dict(workspaces=snap))
        self.write('workspaces.json', [dict(id=WS, name='#7 feat', type='worktree', worktreePath=str(self.wt), branch='feat', projectId='p',
                                            **({'lastActivityAt': self.last_activity} if self.last_activity else {})),
                                       dict(id=ROOT_WS, name='local', type='local', worktreePath=str(self.root), branch='main', projectId='p')])
        self.write('projects.json', [dict(id='p', path=str(self.root))])
        listed = {}
        for ws, terms in ((WS,self.terminals),(ROOT_WS,self.root_terminals)):
            listed[ws] = dict(sessions=[dict(terminalId=t['id'], workspaceId=ws, exited=False, title=t.get('title')) for t in terms])
        listed.update(self.list_overrides)
        self.write('terminals.json', listed)
        self.write('screens.json', self.screens)
        for name, obj in (('prs.json',self.prs),('dependents.json',self.dependents),('commits.txt',self.pr_commits)):
            self.write(name,obj)
        dbdir=self.home / '.paradev/host/org'; dbdir.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(dbdir / 'host.db') as conn:
            conn.execute('create table if not exists terminal_agent_bindings (terminal_id text primary key, transcript_path text, agent_id text, agent_session_id text, resumed_into_terminal_id text)')
            conn.execute('delete from terminal_agent_bindings')
            conn.executemany('insert into terminal_agent_bindings values (?, ?, ?, ?, ?)',
                             [(t,*r,self.resumed_into.get(t)) for t,r in self.transcripts.items()])
            conn.execute('drop table if exists terminal_sessions')
            if not self.no_sessions_table:
                conn.execute('create table terminal_sessions (id text primary key, origin_workspace_id text, status text, custom_title text, dispose_requested_at integer)')
                conn.executemany('insert into terminal_sessions values (?, ?, ?, ?, ?)', self.session_rows)
        self.env = dict(HOME=str(self.home), FAKE_DIR=str(self.fake), PATH=f'{self.bin}:/usr/bin:/bin',
                        REAP_SSWTS_NOW=str(NOW), SELF_DESTRUCT_DELAY='0', **self.extra_env)

    def invoke(self, args, rc=0, command=None, cwd=None):
        res=subprocess.run(command or [sys.executable,'-I',str(REAP),*args],env=self.env,capture_output=True,text=True,cwd=cwd)
        out=json.loads(res.stdout)
        self.assertEqual(res.returncode,(0 if out['ok'] else 1) if rc is None else rc,res.stdout+res.stderr)
        self.assertEqual(len(res.stdout.splitlines()),1,'stdout must contain one JSON result')
        for field in ('ok','status','retryable','reason'):
            self.assertIn(field,out)
        return out

    def reap(self,*args,rc=None):
        self.prepare()
        return self.invoke(list(args),rc)

    def targeted(self,*args,rc=0):
        return self.reap('--workspace',WS,*args,rc=rc)

    def torn_down(self):
        return (self.fake/'teardown').exists()

    def closed(self):
        return (self.fake/'closed').read_text().splitlines() if (self.fake/'closed').exists() else []

    def sweep_reason(self,out):
        return ' '.join(r['reason'] for r in out['results'])

    def test_reaps_merged_clean_worktree_after_grace(self):
        out=self.reap()
        self.assertTrue(out['ok'])
        self.assertTrue(self.torn_down())
        self.assertFalse(self.wt.exists())
        recovery=json.loads((self.home/'.claude/state/reap-recovery.jsonl').read_text().splitlines()[-1])
        self.assertEqual(recovery['stage'],'complete')
        self.assertEqual(sh('git','-C',self.root,'rev-parse',recovery['recovery_ref']),self.head)

    def test_respects_grace(self):
        self.signoff(TERM,age_min=20)
        self.reap(); self.assertFalse(self.torn_down())

    def test_other_glyph_within_grace_is_left_alone(self):
        self.signoff(TERM,'✅ Done',20)
        self.reap(); self.assertFalse(self.torn_down())

    def test_merged_pr_reaps_without_the_glyph(self):
        self.signoff(TERM,'SUPERSET_WORKER_DONE',120)
        self.reap(); self.assertTrue(self.torn_down())

    def test_merge_driven_needs_a_merged_pr(self):
        self.prs[0]['state']='CLOSED'
        self.assertIn('no MERGED PR',self.sweep_reason(self.reap()))
        self.assertFalse(self.torn_down())

    def test_merge_driven_never_closes_root_tabs(self):
        self.terminals=[]; self.root_terminals=[self.agent(ROOT_TERM)]
        self.signoff(ROOT_TERM,'✅ Done',120)
        self.reap(); self.assertEqual(self.closed(),[])

    def test_user_reply_after_signoff_cancels(self):
        self.signoff(TERM,then_user=True)
        out=self.targeted('--check',rc=1)
        self.assertIn('pending input',out['reason']); self.assertFalse(out['retryable'])

    def test_working_session_is_left_alone(self):
        self.terminals[0]['agent']['state']='working'
        self.reap(); self.assertFalse(self.torn_down())
        self.assertTrue(self.targeted('--check',rc=1)['retryable'])

    def test_dirty_tree_blocks(self):
        (self.wt/'scratch').touch()
        out=self.targeted('--check',rc=1)
        self.assertIn('uncommitted changes',out['reason']); self.assertFalse(out['retryable'])

    def stash(self,branch=None,message=None):
        path=self.wt
        if branch:
            path=self.base/'other'; sh('git','-C',self.root,'worktree','add','-q','-b',branch,path)
        (path/'pending').write_text('keep me')
        args=['git','-C',path,'-c','user.name=t','-c','user.email=t@t','stash','push','--include-untracked']
        if message: args+=['-m',message]
        sh(*args)

    def test_stashed_changes_block(self):
        self.stash()
        self.assertIn('branch has stashed changes',self.targeted('--check',rc=1)['reason'])
        self.assertTrue(sh('git','-C',self.root,'stash','list'))

    def test_proven_other_branch_stash_is_preserved(self):
        self.stash('other')
        self.targeted()
        self.assertIn('other',sh('git','-C',self.root,'stash','list'))

    def test_unclassified_stash_blocks(self):
        self.stash()
        first=sh('git','-C',self.root,'rev-parse','refs/stash')
        self.stash(message='second stash')
        sh('git','-C',self.root,'stash','store','-m','unclassified',first)
        self.assertIn('unclassified stash',self.targeted('--check',rc=1)['reason'])

    def store_unlabeled(self, path, message='lint-staged automatic backup', date=None):
        (path/'pending').write_text('backup'); sh('git','-C',path,'add','pending')
        env = dict(os.environ, **({'GIT_COMMITTER_DATE': date} if date else {}))
        sha = subprocess.run(['git','-C',str(path),'-c','user.name=t','-c','user.email=t@t','stash','create'],
                             check=True, capture_output=True, text=True, env=env).stdout.strip()
        sh('git','-C',path,'stash','store','-m',message,sha)
        sh('git','-C',path,'rm','-q','--cached','pending'); (path/'pending').unlink()
        return sha

    def test_other_worktree_unlabeled_stash_does_not_block(self):
        other=self.base/'other'; sh('git','-C',self.root,'worktree','add','-q','-b','other',other)
        self.commit(other,'elsewhere')
        sha=self.store_unlabeled(other)
        self.targeted(); self.assertTrue(self.torn_down())
        self.assertIn(sha,sh('git','-C',self.root,'stash','list','--format=%H'))

    def test_unlabeled_stash_older_than_worktree_does_not_block(self):
        sha=self.store_unlabeled(self.root,date='2001-01-01T00:00:00Z')
        self.targeted(); self.assertTrue(self.torn_down())
        self.assertIn(sha,sh('git','-C',self.root,'stash','list','--format=%H'))

    def test_unlabeled_stash_from_this_worktree_blocks(self):
        self.store_unlabeled(self.wt)
        self.assertIn('unclassified stash',self.targeted('--check',rc=1)['reason'])

    def test_open_dependent_pr_blocks(self):
        self.dependents=[dict(number=8,state='OPEN')]
        self.assertIn('OPEN PR uses',self.targeted('--check',rc=1)['reason'])

    def test_open_pr_blocks(self):
        self.prs.append(dict(number=8,state='OPEN',headRefName='feat'))
        self.assertIn('OPEN PR',self.targeted('--check',rc=1)['reason'])

    def test_head_found_in_pr_commits(self):
        self.prs[0]['headRefOid']='0'*40
        self.targeted(); self.assertTrue(self.torn_down())

    def test_unmerged_head_blocks(self):
        self.prs[0]['headRefOid']='0'*40; self.pr_commits=''
        self.assertIn('HEAD has commits no merged PR carried',self.targeted('--check',rc=1)['reason'])

    def test_busy_sibling_tab_blocks(self):
        self.terminals.append(dict(id='t2',title='pnpm dev',agent=None))
        self.assertIn('other tab not reapable',self.targeted('--check',rc=1)['reason'])

    def test_handoff_only_closes_parent_with_working_successor(self):
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable',120)
        self.terminals.append(self.agent('t2',state='working'))
        self.reap(); self.assertEqual(self.closed(),[TERM]); self.assertFalse(self.torn_down())

    def test_handoff_does_not_reap_workspace_when_successor_is_idle(self):
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable',120)
        self.terminals.append(self.agent('t2')); self.signoff('t2')
        self.reap(); self.assertEqual(self.closed(),[TERM]); self.assertFalse(self.torn_down())

    def test_handoff_respects_grace_and_dry_run(self):
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable',20)
        self.reap(); self.assertEqual(self.closed(),[])
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable',120)
        self.reap('--dry-run'); self.assertEqual(self.closed(),[]); self.assertFalse(self.torn_down())

    def test_idle_shell_sibling_is_fine(self):
        self.terminals.append(dict(id='shell',title='jake@mac:~/wt',agent=None))
        self.screens['shell']=dict(text='jake@mac:~/wt % ')
        self.targeted(); self.assertTrue(self.torn_down())

    def renamed_shell(self, screen, title='🏁 Codex review rubric'):
        # An agent renamed the tab, then exited back to the shell; Paradev keeps the name.
        self.terminals.append(dict(id='shell',title=title,agent=None))
        self.list_overrides[WS]=dict(sessions=[dict(terminalId=TERM,workspaceId=WS,exited=False,title='agent'),
            dict(terminalId='shell',workspaceId=WS,exited=False,title=title,customTitle='🏁 Codex review rubric')])
        self.screens['shell']=dict(text=screen)

    def test_renamed_tab_at_an_idle_shell_prompt_is_fine(self):
        for right in ('12:21:59 PM', 'х 254 19s 03:11:31 PM'):
            with self.subTest(right=right):
                self.tearDown(); self.setUp(); self.renamed_shell(f'END\n~/w/feat feat *2 ❯                              {right}\n')
                self.targeted(); self.assertTrue(self.torn_down())

    def test_renamed_tab_needs_the_shells_own_idle_prompt(self):
        for screen in ('~/w/feat feat ❯ pnpm dev                          12:21:59 PM\n',  # typed or running
                       'Progress: resolved 1200, downloaded 1200, 100%\n',               # output, no prompt
                       'jake@mac:~/wt % ',                                               # no clock segment
                       'stash@{0}: lint-staged automatic backup\n(END)\n'):              # pager
            with self.subTest(screen=screen):
                self.tearDown(); self.setUp(); self.renamed_shell(screen)
                self.assertIn('not at an idle shell prompt',self.targeted('--check',rc=1)['reason'])

    def test_renamed_tab_running_a_command_keeps_the_title_gate(self):
        # The shell's own title (the running command) differs from the custom name.
        self.renamed_shell('~/w/feat feat ❯                              12:21:59 PM\n', title='pnpm dev')
        self.assertIn('non-agent tab',self.targeted('--check',rc=1)['reason'])

    def test_root_checkout_only_closes_the_tab(self):
        self.terminals=[]; self.root_terminals=[self.agent(ROOT_TERM)]
        self.signoff(ROOT_TERM,'⛏️ Reapable',120)
        self.reap(); self.assertEqual(self.closed(),[ROOT_TERM]); self.assertFalse(self.torn_down())

    def ledger(self):
        path=self.home/'.claude/state/pr-review-posted.jsonl'
        path.write_text(json.dumps(dict(repo='acme/app',pr=7))+'\n'+json.dumps(dict(repo='acme/app',pr=8))+'\n')
        return path

    def test_dry_run_changes_nothing(self):
        ledger=self.ledger()
        self.targeted('--dry-run')
        self.assertIn('"pr": 7',ledger.read_text()); self.assertFalse(self.torn_down()); self.assertTrue(self.wt.exists())

    def test_drops_pr_ledger_entry(self):
        ledger=self.ledger(); self.targeted()
        self.assertEqual([json.loads(l)['pr'] for l in ledger.read_text().splitlines()],[8])

    def test_dry_run_through_real_teardown(self):
        self.prepare()
        self.env['SELF_DESTRUCT_DRY_RUN']='1'
        out=self.invoke([],command=['sh',str(TEARDOWN),WS,TERM,str(self.root),str(self.wt),'feat',self.head])
        self.assertEqual(out['status'],'eligible'); self.assertTrue(self.wt.exists()); self.assertFalse(self.torn_down())

    def test_workspace_check_never_tears_down(self):
        out=self.targeted('--check')
        self.assertTrue(all(g[1] for g in out['gates'])); self.assertEqual(out['status'],'eligible'); self.assertFalse(self.torn_down())

    def test_workspace_reaps_without_a_signoff(self):
        self.signoff(TERM,age_min=1)
        self.assertEqual(self.targeted()['status'],'reaped')

    def test_workspace_open_pr_blocks(self):
        self.prs[0]['state']='OPEN'
        out=self.targeted(rc=1)
        self.assertFalse(out['gates'][2][1]); self.assertIn('OPEN PR',out['reason'])

    def test_workspace_busy_tab_blocks(self):
        self.terminals.append(self.agent('t2',state='working'))
        self.assertFalse(self.targeted(rc=1)['gates'][1][1])

    def test_workspace_refuses_root_checkout(self):
        self.assertFalse(self.reap('--workspace',ROOT_WS,rc=1)['gates'][0][1])

    def dormant(self, tid, last_line='🤷 Waiting on Jake', ws=WS, title='agent', age_min=120, status='active', disposed=None):
        """A tab Paradev left unattached after a GUI restart: in host.db, absent from the CLI lists."""
        if last_line is not None:
            self.signoff(tid, last_line, age_min)
        self.session_rows.append((tid, ws, status, title, disposed))

    def test_dormant_unsigned_tab_blocks_sweep_and_targeted_reap(self):
        self.dormant('t-dormant')
        self.assertIn('dormant claude tab t-dormant is resumable', self.sweep_reason(self.reap(rc=1)))
        self.assertFalse(self.torn_down())
        out=self.targeted(rc=1)
        self.assertFalse(out['gates'][1][1]); self.assertIn('dormant',out['reason']); self.assertFalse(self.torn_down())

    def test_dormant_only_workspace_is_not_an_empty_pane(self):
        # Before: no live tabs meant only workspace-activity grace stood between it and a reap.
        self.terminals, self.last_activity = [], (NOW-7200)*1000
        self.dormant('t-dormant', '🏁 Done; follow-ups remain')
        out=self.reap(rc=1)
        self.assertIn('t-dormant', self.sweep_reason(out)); self.assertFalse(self.torn_down())

    def test_dormant_reapable_signoff_counts_like_a_live_one(self):
        self.terminals, self.last_activity = [], (NOW-7200)*1000
        self.dormant('t-dormant', '⛏️ Reapable')
        self.assertEqual(self.reap()['status'],'reaped'); self.assertEqual(self.closed(), [])

    def test_dormant_tab_respects_grace(self):
        self.dormant('t-dormant', '⛏️ Reapable', age_min=5)
        self.assertIn('within grace', self.sweep_reason(self.reap(rc=1)))

    def test_dormant_mid_turn_tab_blocks(self):
        self.dormant('t-dormant', None)
        self.signoff('t-dormant', '⛏️ Reapable', complete=False)
        self.assertIn('resumable', self.sweep_reason(self.reap(rc=1)))

    def test_dormant_tab_without_transcript_blocks(self):
        self.dormant('t-dormant', None)
        self.transcripts['t-dormant'] = (str(self.base/'missing.jsonl'), 'claude', 'session-x')
        self.assertIn('resumable', self.sweep_reason(self.reap(rc=1)))

    def test_untitled_unbound_dormant_tab_has_nothing_to_resume(self):
        self.dormant('t-shell', None, title=None)
        self.assertEqual(self.reap()['status'],'reaped')

    def test_titled_unbound_dormant_tab_blocks(self):
        self.dormant('t-shell', None, title='run localhost')
        self.assertIn('no agent binding', self.sweep_reason(self.reap(rc=1)))

    def test_closed_tabs_and_other_workspaces_are_not_dormant(self):
        self.dormant('t-gone', status='disposed')
        self.dormant('t-closing', disposed=NOW)
        self.dormant('t-other', ws='ws-elsewhere')
        self.assertEqual(self.reap()['status'],'reaped')

    def test_resumed_tab_is_judged_by_its_live_successor(self):
        self.dormant('t-old')
        self.resumed_into['t-old'] = TERM
        self.assertEqual(self.reap()['status'],'reaped')

    def test_unreadable_terminal_sessions_blocks(self):
        self.no_sessions_table = True
        out=self.reap(rc=1)
        self.assertIn('terminal sessions unreadable', self.sweep_reason(out)); self.assertFalse(self.torn_down())

    def test_dormant_caller_needs_a_finished_turn(self):
        self.dormant('t-caller', None)
        self.signoff('t-caller', '🏁 Done', age_min=1)
        self.assertEqual(self.targeted('--caller-terminal','t-caller')['status'],'reaped')
        self.tearDown(); self.setUp(); self.dormant('t-caller', None)
        self.signoff('t-caller', '🏁 Done', age_min=1, complete=False)
        self.assertIn('resumable', self.targeted('--caller-terminal','t-caller',rc=1)['reason'])

    def watch(self, since_min, *extra, rc=None):
        return self.reap('--workspace', WS, '--automatic', '--expected-pr', 'acme/app#7',
                         '--watcher-terminal', TERM, '--watcher-since', str(NOW - since_min*60), *extra, rc=rc)

    def later_turn(self, term, age_min, last_line):
        path, _, _ = self.transcripts[term]
        stamp = dt.datetime.fromtimestamp(NOW-age_min*60, dt.timezone.utc).isoformat()
        with open(path, 'a') as out:
            for row in (dict(type='user', timestamp=stamp, message=dict(content='one more thing')),
                        dict(type='user', timestamp=stamp, message=dict(content=[dict(type='tool_result')])),
                        dict(type='assistant', timestamp=stamp, message=dict(
                            stop_reason='end_turn', content=[dict(type='text', text=last_line)]))):
                out.write(json.dumps(row)+'\n')
        os.utime(path, (NOW-age_min*60, NOW-age_min*60))

    def test_merge_watch_releases_the_tab_that_registered_it(self):
        self.signoff(TERM, '🟢 Queued for the 4 PM merge; reap watch registered', age_min=120)
        self.assertEqual(self.watch(119.5)['status'], 'reaped')

    def test_merge_watch_holds_a_tab_written_to_after_registration(self):
        self.signoff(TERM, '🟢 Queued; reap watch registered', age_min=180)
        self.later_turn(TERM, 120, '🟢 Fixed that too; still queued')
        out = self.watch(150, rc=1)
        self.assertIn('active follow-up', out['reason']); self.assertFalse(self.torn_down())

    def test_merge_watch_still_needs_a_finished_turn_grace_and_empty_prompt(self):
        self.signoff(TERM, '🟢 Queued', age_min=120, complete=False)
        self.assertIn('incomplete', self.watch(119.5, rc=1)['reason'])
        self.signoff(TERM, '🟢 Queued', age_min=10)
        self.assertIn('grace', self.watch(9.5, rc=1)['reason'])
        self.signoff(TERM, '🟢 Queued', age_min=120)
        self.screens[TERM] = dict(text='🟢 Queued\n\n❯ draft for later')
        self.assertIn('pending input', self.watch(119.5, rc=1)['reason'])

    def test_merge_watch_never_releases_a_tab_that_owes_jake_something(self):
        for line, decisions in (('🤷 Merged; screenshot awaits Jake', False), ('🙏 Jake relaunches the driver', False),
                                ('🟡 Queued; migration decision pending', False), ('⚠️ Merge unverified', False),
                                ('🟢 Queued; ticket question open', True)):
            with self.subTest(line=line):
                self.signoff(TERM, line, age_min=120)
                if decisions:
                    path = self.transcripts[TERM][0]
                    rows = [json.loads(r) for r in open(path)]
                    rows[-1]['message']['content'][0]['text'] = '❖ Decisions\n  A Yes\n  B Drop it\n\n' + line
                    with open(path, 'w') as out: out.write(''.join(json.dumps(r)+'\n' for r in rows))
                    os.utime(path, (NOW-120*60, NOW-120*60))
                self.assertIn('active follow-up', self.watch(119.5, rc=1)['reason'])
                self.assertFalse(self.torn_down())

    def test_merge_watch_does_not_release_sibling_tabs(self):
        self.signoff(TERM, '🟢 Queued', age_min=120)
        self.terminals.append(self.agent('t2')); self.signoff('t2', '🟢 Watching CI', age_min=120)
        self.assertIn('t2', self.watch(119.5, rc=1)['reason'])

    def test_merge_watch_releases_its_dormant_tab(self):
        self.terminals.clear(); self.dormant(TERM, '🟢 Queued', age_min=120)
        self.assertEqual(self.watch(119.5)['status'], 'reaped')

    def test_watcher_needs_since_workspace_and_pr(self):
        self.signoff(TERM, '🟢 Queued', age_min=120)
        self.assertIn('watcher', self.targeted('--watcher-terminal', TERM, rc=1)['reason'])
        self.assertIn('watcher', self.targeted('--watcher-terminal', TERM, '--watcher-since', '1', rc=1)['reason'])

    def test_check_needs_workspace(self):
        self.prepare()
        proc=subprocess.run([sys.executable,str(REAP),'--check'],env=self.env,capture_output=True)
        self.assertEqual(proc.returncode,2)

    def test_codex_settled_worker_passes(self):
        self.terminals=[self.agent(TERM,'codex')]; self.signoff(TERM,'SUPERSET_WORKER_DONE',provider='codex')
        self.assertEqual(self.targeted('--automatic')['status'],'reaped')

    def test_codex_recent_blocked_automatically(self):
        self.terminals=[self.agent(TERM,'codex')]; self.signoff(TERM,age_min=1,provider='codex')
        out=self.targeted('--automatic','--check',rc=1)
        self.assertTrue(out['retryable']); self.assertIn('grace',out['reason'])

    def test_codex_incomplete_blocked_even_without_grace(self):
        self.terminals=[self.agent(TERM,'codex')]; self.signoff(TERM,provider='codex',complete=False)
        self.assertIn('incomplete',self.targeted('--check',rc=1)['reason'])

    def test_codex_new_user_input_blocks(self):
        self.terminals=[self.agent(TERM,'codex')]; self.signoff(TERM,provider='codex',then_user=True)
        self.targeted('--check',rc=1); self.assertFalse(self.torn_down())

    def test_codex_exact_handoff_closes_only_tab(self):
        self.terminals=[self.agent(TERM,'codex'),self.agent('successor',state='working')]
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable',provider='codex')
        self.reap(); self.assertEqual(self.closed(),[TERM]); self.assertTrue(self.wt.exists())

    def test_claude_incomplete_blocks(self):
        self.signoff(TERM,complete=False)
        self.assertIn('incomplete',self.targeted('--check',rc=1)['reason'])

    def test_null_shell_title_uses_exact_list_id(self):
        self.terminals.append(dict(id='shell',title=None,agent=None))
        self.list_overrides[WS]=dict(sessions=[dict(terminalId=TERM,exited=False),dict(terminalId='shell',title='jake@mac:~/wt',exited=False)])
        self.screens['shell']=dict(text='jake@mac:~/wt % ')
        self.targeted('--check')

    def test_conflicting_shell_title_blocks(self):
        self.terminals.append(dict(id='shell',title='jake@mac:~/wt',agent=None))
        self.list_overrides[WS]=dict(sessions=[dict(terminalId=TERM),dict(terminalId='shell',title='npm dev')])
        self.screens['shell']=dict(text='jake@mac:~/wt % ')
        self.targeted('--check',rc=1)

    def test_missing_snapshot_never_implies_no_tabs(self):
        self.omit_snapshot=True
        self.assertIn('snapshot missing',self.targeted('--check',rc=1)['reason'])

    def test_unknown_live_terminal_blocks(self):
        self.list_overrides[WS]=dict(sessions=[dict(terminalId=TERM),dict(terminalId='unknown',exited=False)])
        self.targeted('--check',rc=1)

    def test_exited_auxiliary_terminal_does_not_block(self):
        self.list_overrides[WS]=dict(sessions=[dict(terminalId=TERM),dict(terminalId='transport',exited=True)])
        self.targeted('--check')

    def test_pending_typed_input_blocks_automatic(self):
        self.screens[TERM]['text']='All done\n❯ one more thing'
        self.assertIn('pending input',self.targeted('--automatic','--check',rc=1)['reason'])

    def test_own_busy_terminal_can_be_exempted_exactly(self):
        self.terminals[0]['agent']['state']='working'
        self.assertTrue(self.targeted('--caller-terminal',TERM,'--check')['ok'])
        self.targeted('--caller-terminal','different-id','--check',rc=1)

    def test_caller_exemption_does_not_exempt_sibling(self):
        self.terminals.append(self.agent('sibling',state='working'))
        self.targeted('--caller-terminal',TERM,'--check',rc=1)

    def test_automatic_ignores_caller_exemption(self):
        self.terminals[0]['agent']['state']='working'
        self.targeted('--caller-terminal',TERM,'--automatic','--check',rc=1)

    def test_wrong_head_is_permanent_blocker(self):
        out=self.targeted('--expected-head','0'*40,'--check',rc=1)
        self.assertFalse(out['retryable']); self.assertIn('HEAD changed',out['reason'])

    def test_expected_pr_matches_both_identity_and_head(self):
        self.targeted('--expected-pr','acme/app#7','--expected-head',self.head,'--check')
        self.targeted('--expected-pr','acme/app#8','--expected-head',self.head,'--check',rc=1)
        self.targeted('--expected-pr','other/app#7','--check',rc=1)

    def test_unpushed_head_blocks_even_with_stale_pr_evidence(self):
        self.commit(self.wt,'new work')
        self.head=sh('git','-C',self.wt,'rev-parse','HEAD'); self.prs[0]['headRefOid']=self.head
        self.assertIn('unpushed',self.targeted('--check',rc=1)['reason'])

    def test_deleted_remote_branch_can_use_merged_pr_proof(self):
        sh('git','-C',self.root,'push','-q','origin',':feat')
        self.targeted('--check')

    def test_local_ignored_handoff_blocks(self):
        (self.wt/'.gitignore').write_text('IN_PROGRESS.md\n')
        sh('git','-C',self.wt,'add','.gitignore'); self.commit(self.wt,'ignore')
        (self.wt/'IN_PROGRESS.md').write_text('preserve this')
        self.assertIn('would be lost',self.targeted('--check',rc=1)['reason'])

    def test_pending_primary_owner_blocks(self):
        (self.root/'IN_PROGRESS.md').write_text('- [ ] Follow-up on feat\n')
        self.assertIn('pending owner',self.targeted('--check',rc=1)['reason'])

    LEASE_TAIL = ' | codex | jake1 | expected 2026-12-08T01:26Z'

    def claimed(self, item, session='01a24195-0000-4000-8000-000000000000', rel='.in-progress/claimed.md'):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'# Claimed\n\n## Follow-ups\n\n- [ ] {item}\n  - Lease: {session}{self.LEASE_TAIL}\n')

    def test_unrelated_lease_in_claimed_does_not_block(self):
        self.claimed('Datadog naming follow-up for the billing service')
        self.assertTrue(self.targeted('--check')['ok'])

    def test_unrelated_legacy_lease_does_not_block(self):
        (self.root/'IN_PROGRESS.md').write_text('- [ ] Pending\n  - Lease: remote | codex | elsewhere | expected 2026-12-07T19:30Z\n')
        self.assertTrue(self.targeted('--check')['ok'])

    def test_expired_lease_naming_nothing_here_is_ignored_and_one_naming_us_still_blocks(self):
        self.claimed('Naming follow-up')  # expected time long past; the clock never releases or blocks
        self.assertTrue(self.targeted('--check')['ok'])
        self.claimed('Follow-up on feat')
        self.assertIn('lease', self.targeted('--check', rc=1)['reason'])

    def test_lease_naming_branch_blocks(self):
        self.claimed('Follow-up on feat')
        out = self.targeted('--check', rc=1)
        self.assertIn('lease', out['reason']); self.assertIn('claimed.md', out['reason'])

    def test_owner_needles_include_short_forms(self):
        # A note rarely spells the full path or branch: folder name, unprefixed branch, ~ path, short id.
        home = os.path.expanduser('~')
        c = dict(workspace='3f2c1a9e-aaaa-bbbb-cccc-111122223333', wt=f'{home}/.superset/worktrees/repo/demo-prep-header',
                 branch='jake/demo-prep-header', terms=[], bindings={})
        import importlib.util
        spec = importlib.util.spec_from_file_location('reap_mod', Path(__file__).resolve().parent.parent / 'reap.py')
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        got = mod.owner_needles(c)
        for want in ('demo-prep-header', '~/.superset/worktrees/repo/demo-prep-header', '3f2c1a9e', 'jake/demo-prep-header'):
            self.assertIn(want, got)

    def test_legacy_lease_naming_branch_blocks(self):
        (self.root/'IN_PROGRESS.md').write_text('- [ ] Follow-up on feat\n  - Lease: remote | codex | elsewhere | expected 2026-12-07T19:30Z\n')
        self.assertIn('lease', self.targeted('--check', rc=1)['reason'])

    def test_lease_held_by_bound_session_blocks(self):
        self.claimed('Datadog naming follow-up', session='session-' + TERM)
        self.assertIn('lease', self.targeted('--check', rc=1)['reason'])

    def test_lease_naming_workspace_path_blocks(self):
        self.claimed(f'Finish the work in {self.wt}')
        self.assertIn('lease', self.targeted('--check', rc=1)['reason'])

    def test_lease_naming_workspace_id_blocks(self):
        self.claimed(f'Superset workspace {WS} follow-up')
        self.assertIn('lease', self.targeted('--check', rc=1)['reason'])

    def test_unparseable_lease_naming_workspace_still_blocks(self):
        (self.root/'.in-progress').mkdir()
        (self.root/'.in-progress/claimed.md').write_text('- [ ] Follow-up on feat\n  - Lease: broken lease line\n')
        out = self.targeted('--check', rc=1)
        self.assertIn('lease', out['reason']); self.assertIn('unparseable', out['reason'])

    def test_unrelated_unparseable_lease_does_not_block(self):
        (self.root/'.in-progress').mkdir()
        (self.root/'.in-progress/claimed.md').write_text('- [ ] Datadog naming\n  - Lease: broken lease line\n')
        self.assertTrue(self.targeted('--check')['ok'])

    def test_unreadable_owner_file_blocks(self):
        (self.root/'.in-progress').mkdir()
        (self.root/'.in-progress/claimed.md').write_bytes(b'\xff\xfe- [ ] \x80')
        self.assertIn('pending owner', self.targeted('--check', rc=1)['reason'])

    def test_open_item_naming_branch_blocks_but_unrelated_open_item_does_not(self):
        (self.root/'.in-progress').mkdir()
        (self.root/'.in-progress/open.md').write_text('- [ ] Unrelated chore\n')
        self.assertTrue(self.targeted('--check')['ok'])
        (self.root/'.in-progress/open.md').write_text('- [ ] Unrelated chore\n- [ ] Follow-up on feat\n')
        self.assertIn('pending owner', self.targeted('--check', rc=1)['reason'])

    def test_pending_queue_owner_blocks(self):
        queue=self.home/'.claude/automations/advance-roadmap'; queue.mkdir(parents=True)
        with sqlite3.connect(queue/'workqueue.sqlite3') as db:
            db.execute('create table work (state text, plan text)')
            db.execute('insert into work values (?,?)',('eligible',json.dumps(dict(branch='feat'))))
        self.assertIn('pending work owner',self.targeted('--check',rc=1)['reason'])

    def test_recheck_blocks_dirty_change(self):
        self.write('mutate',f"Path({str(self.wt/'new-file')!r}).write_text('new work')")
        self.assertIn('uncommitted',self.targeted(rc=1)['reason']); self.assertTrue(self.wt.exists()); self.assertFalse(self.torn_down())

    def test_recheck_blocks_identity_change(self):
        self.write('mutate',"w=read('workspaces.json'); w[0]['branch']='different'; write('workspaces.json',w)")
        self.assertIn('identity changed',self.targeted(rc=1)['reason']); self.assertTrue(self.wt.exists())

    def test_nonforce_removal_protects_dirty_race(self):
        self.write('removerace','1')
        out=self.targeted(rc=1)
        self.assertEqual(out['status'],'failed'); self.assertTrue((self.wt/'new-work.txt').exists()); self.assertFalse(self.torn_down())

    def test_archive_failure_propagates_and_keeps_branch_and_ledger(self):
        ledger=self.ledger(); self.write('archivefail','1')
        out=self.targeted(rc=1)
        self.assertEqual(out['status'],'failed'); self.assertIn('archive failed',out['reason'])
        self.assertEqual(sh('git','-C',self.root,'rev-parse','feat'),self.head); self.assertIn('"pr": 7',ledger.read_text())
        self.assertEqual(sh('git','-C',self.root,'rev-parse',out['recovery_ref']),self.head)

    def test_partial_archive_fails_postcondition(self):
        self.write('archivepartial','1')
        self.assertIn('active workspace',self.targeted(rc=1)['reason'])

    def test_archived_workspace_terminal_lookup_returns_not_found(self):
        self.write('postarchivecli', '1')
        self.assertEqual(self.targeted()['status'], 'reaped')

    def test_live_terminal_after_archive_fails_postcondition(self):
        self.write('terminalpartial','1')
        self.assertIn('live terminals',self.targeted(rc=1)['reason'])

    def test_confirmed_closed_workspace_requires_exact_published_tip(self):
        self.prs[0]['state'] = 'CLOSED'
        self.targeted('--expected-head', self.head, '--check', rc=1)
        self.assertEqual(self.targeted('--expected-head', self.head, '--manual-pr-state', 'closed')['status'],
                         'reaped')

    def test_manual_empty_branch_requires_default_branch_ancestry(self):
        self.prs = []
        sh('git', '-C', self.root, 'push', '-q', 'origin', 'main')
        sh('git', '-C', self.remote, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        options = ('--expected-head', self.head, '--manual-pr-state', 'empty')
        self.assertIn('outside the remote default branch', self.targeted(*options, '--check', rc=1)['reason'])
        sh('git', '-C', self.root, 'push', '-q', 'origin', 'feat:main')
        self.assertEqual(self.targeted(*options)['status'], 'reaped')

    def test_branch_delete_compare_and_swap_protects_new_head(self):
        self.write('branchrace','1')
        self.assertEqual(self.targeted(rc=1)['status'],'failed')
        self.assertEqual(sh('git','-C',self.root,'rev-parse','feat'),sh('git','-C',self.root,'rev-parse','main'))

    def test_host_failure_retryable(self):
        self.write('hostfail','1')
        out=self.targeted('--check',rc=1)
        self.assertTrue(out['retryable']); self.assertEqual(out['status'],'blocked')

    def test_lock_contention_is_retryable_failure(self):
        self.prepare()
        with (self.home/'.claude/state/reap-sswts.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            out=self.invoke(['--workspace',WS,'--check'],rc=1)
        self.assertTrue(out['retryable']); self.assertIn('lock',out['reason'])

    def test_legacy_shell_cannot_bypass_dirty_gate(self):
        (self.wt/'scratch').touch(); self.prepare()
        out=self.invoke([],rc=1,command=['sh',str(SHELL),WS,str(self.root),str(self.wt),'feat',TERM,self.head])
        self.assertIn('uncommitted',out['reason']); self.assertTrue(self.wt.exists())

    def test_legacy_shell_rejects_wrong_root(self):
        self.prepare()
        out=self.invoke([],rc=1,command=['sh',str(SHELL),WS,str(self.wt),str(self.wt),'feat',TERM,self.head])
        self.assertIn('identity',out['reason']); self.assertTrue(self.wt.exists())

    def test_unknown_agent_binding_or_corrupt_transcript_blocks(self):
        for kind in ('unknown-provider', 'no-binding', 'corrupt'):
            with self.subTest(kind=kind):
                self.terminals=[self.agent(TERM)]
                self.signoff(TERM)
                if kind=='unknown-provider': self.terminals[0]['agent']['id']='other'
                if kind=='no-binding': self.transcripts.clear()
                if kind=='corrupt':
                    with open(self.transcripts[TERM][0],'a') as stream: stream.write('{partial')
                self.targeted('--check',rc=1)

    def test_pending_decisions_and_blocked_worker_are_permanent(self):
        for line in ('🛑 Needs input','⚠️ Pending verification','SUPERSET_WORKER_BLOCKED',
                     '🙏 Needs a login','🤷 Pick A or B','🟡 CI running, E pending','🟢 Watching CI',
                     '⬜ Phase 2 on go','🏁 Done, two follow-ups','⏳ Watching CI','💡 Follow-ups',
                     'Finished without a sign-off',
                     '❖ Decisions — choose an option'):
            with self.subTest(line=line):
                self.signoff(TERM,line)
                out=self.targeted('--automatic','--check',rc=1)
                self.assertFalse(out['retryable'])
                self.assertIn('follow-up',out['reason'])

    def test_decisions_block_does_not_block_a_pickaxe_signoff(self):
        # ⛏️ means nothing is left, so a Decisions block above it is optional and droppable.
        block='❖ Decisions ─────\nClose the tab?\n  **`P`** Yes\n  **`Q`** Drop it\n\n'
        self.signoff(TERM,block+'⛏️ Reapable; decision optional')
        self.assertTrue(self.targeted('--automatic','--check').get('ok'))
        # The same block under any other reapable-looking line still blocks.
        self.signoff(TERM,block+'✅ Done')
        self.assertIn('follow-up',self.targeted('--automatic','--check',rc=1)['reason'])
        # SUPERSET_WORKER_BLOCKED is never droppable, even above ⛏️.
        self.signoff(TERM,'SUPERSET_WORKER_BLOCKED\n⛏️ Reapable')
        self.assertIn('follow-up',self.targeted('--automatic','--check',rc=1)['reason'])

    def test_missing_or_unknown_shell_title_blocks(self):
        self.terminals.append(dict(id='shell',title=None,agent=None))
        self.targeted('--check',rc=1)

    def test_targeted_handoff_cannot_delete_workspace(self):
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable')
        self.assertIn('tab-only',self.targeted(rc=1)['reason'])
        self.assertTrue(self.wt.exists())

    def test_shell_adapter_resolves_installed_directory_symlink(self):
        link=self.base/'installed-skill'; link.symlink_to(SHELL.parent.parent,target_is_directory=True)
        self.prepare(); self.env['REAP_DRY_RUN']='1'
        out=self.invoke([],command=['sh',str(link/'scripts/reap-workspace.sh'),WS,str(self.root),str(self.wt),'feat',TERM,self.head])
        self.assertEqual(out['status'],'eligible')

    def test_nonforce_removal_failure_is_not_success(self):
        self.write('removefail','1')
        self.assertEqual(self.targeted(rc=1)['status'],'failed'); self.assertFalse(self.torn_down())

    def test_no_live_terminal_requires_grace_proof_for_automatic(self):
        self.terminals=[]
        self.targeted('--check')
        self.assertIn('activity proof',self.targeted('--check','--automatic',rc=1)['reason'])

    def test_tab_close_failure_propagates(self):
        self.signoff(TERM,'⛏️ Handoff complete — this tab is reapable')
        self.write('closefail','1')
        self.assertEqual(self.reap(rc=1)['status'],'failed')
        self.assertTrue(self.wt.exists())

    def test_ignored_local_environment_files_are_discarded(self):
        # Worktree env files are clones of the primary checkout's, so the reap never refuses over them.
        exclude=Path(sh('git','-C',self.root,'rev-parse','--git-path','info/exclude'))
        if not exclude.is_absolute(): exclude=self.root/exclude
        with exclude.open('a') as stream: stream.write('\n.env*\n*.env\n*.env.local\nenv.local\n')
        for name in ('.env','.env.local','.env.production','.envrc','secrets.env','development.env.local','env.local'):
            with self.subTest(name=name):
                path=self.wt/name; path.write_text('fixture only')
                out=self.targeted('--check')
                self.assertNotIn('local environment file',json.dumps(out)); self.assertTrue(out['ok'])
                path.unlink()

    def test_direct_cli_can_remove_its_current_working_directory(self):
        self.prepare()
        out=self.invoke(['--workspace',WS,'--expected-head',self.head],cwd=self.wt)
        self.assertEqual(out['status'],'reaped')
        self.assertFalse(self.wt.exists())

    def test_malformed_provider_data_still_returns_structured_failure(self):
        path=Path(self.transcripts[TERM][0])
        path.write_text(json.dumps(dict(type='assistant',message='invalid record'))+'\n')
        out=self.targeted('--check',rc=1)
        self.assertFalse(out['ok']); self.assertFalse(out['retryable'])
        self.assertTrue(self.wt.exists()); self.assertFalse(self.torn_down())

    def test_legacy_shell_success_is_verified(self):
        self.prepare()
        out=self.invoke([],command=['sh',str(SHELL),WS,str(self.root),str(self.wt),'feat',TERM,self.head])
        self.assertEqual(out['status'],'reaped'); self.assertFalse(self.wt.exists())


if __name__=='__main__': unittest.main()

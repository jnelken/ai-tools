"""Per-worktree Reap, per-session Focus and override identity regression tests."""
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / (name + '.py'))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
S = load('stages')
import actions
import board
import collect as C

WS = '00000000-0000-4000-8000-000000000011'
T1 = '00000000-0000-4000-8000-000000000021'
T2 = '00000000-0000-4000-8000-000000000022'

class Workitems(unittest.TestCase):
    def cards(self, sibling='idle'):
        terms = [{'id': T1, 'agent': 'claude', 'state': 'idle'}, {'id': T2, 'agent':'claude', 'state':sibling}]
        target = dict(id=WS,workspace_id=WS,kind='sswt',branch='feature',name='feature',project='app',
                      repo='acme/app',host='jake1',host_id='local',local=True,path='/worktrees/app',
                      pr={'number':1,'state':'MERGED','url':'https://github.com/acme/app/pull/1'},
                      git={'dirty':False},terminals=terms)
        return [dict(target,id=t['id'],session='session-'+t['id'],kind='session',role='worker',
                     worktree_id=WS,worktree_kind='sswt',terminals=[t],targets=[dict(target)],
                     link={'confidence':'certain'},workspace={'id':WS,'type':'worktree'}) for t in terms]

    def built(self, sibling='idle'):
        out,_=board.build(self.cards(sibling),{},1000)
        cs=[c for col in out['columns'] for c in col['cards']]
        return out,cs

    def test_busy_sibling_blocks_every_reap_and_idle_tree_has_one_representative(self):
        for state in ('working','starting','blocked'):
            b,cs=self.built(state)
            self.assertFalse(any('reap' in c['actions'] for c in cs))
            self.assertNotIn('reap', b['worktrees'][0]['actions'])
        b,cs=self.built()
        self.assertEqual(sum('reap' in c['actions'] for c in cs),1)
        self.assertEqual(sum(c['reap_rep'] for c in cs),1)
        self.assertIn('reap',b['worktrees'][0]['actions'])
        self.assertEqual(len(b['worktrees'][0]['ws_terminals']),2)

    def test_workspace_override_also_holds_the_group_stage(self):
        b,_=board.build(self.cards(), {WS:{"column":"planning","derived_at_set":"merged"}}, 1000)
        self.assertEqual(b['worktrees'][0]['column'], 'planning')
        self.assertNotIn('reap', b['worktrees'][0]['actions'])

    def test_plain_command_tab_also_blocks_reap(self):
        cs=self.cards()
        cs[0]['targets'][0]['terminals'].append({'id':'shell','agent':None,'title':'npm test'})
        b,_=board.build(cs,{},1000)
        self.assertNotIn('reap',b['worktrees'][0]['actions'])

    def test_orchestrator_actions_stay_session_only(self):
        cs=self.cards()
        cs[0].update(role='orchestrator',worktree_id=None)
        b,_=board.build(cs,{},1000)
        c=next(c for col in b['columns'] for c in col['cards'] if c['id']==T1)
        self.assertEqual(c['actions'],['focus'])

    def test_override_uses_session_then_terminal_then_worktree_then_branch(self):
        c=self.cards()[0]
        keys=list(dict.fromkeys([c['session'],c['id'],WS,'feature',c['name']]))
        data={k:{'column':'planning'} for k in keys}
        for key in keys:
            self.assertEqual(S.match_override(data,c)[0],key); data.pop(key,None)
        c['workspace']={'type':'local'}
        self.assertEqual(S.match_override({WS:{'column':'planning'}},c),(None,None))

    def test_reap_plan_targets_workspace_and_fresh_sibling_can_refuse(self):
        b,cs=self.built(); item=b['worktrees'][0]
        cmds,_=actions.plan(item,'reap',{})
        self.assertEqual(cmds[0][-2:],['--workspace',WS])
        rep=next(c for c in cs if 'reap' in c['actions'])
        with mock.patch.dict(board._state,{'board':b}), mock.patch.object(C,'cli_snapshot',return_value={
            'workspaces':[{'id':WS,'terminals':[{'id':T2,'agent':{'id':'claude','state':'working'}}]}]}), \
             mock.patch.object(C,'git_facts',return_value={'dirty':False}):
            with mock.patch.object(C,'run') as execute:
                for entry in (lambda: actions.run_action(rep['id'],'reap',{}), lambda: actions.preview(rep['id'],'reap')):
                    with self.assertRaisesRegex(actions.Refused,'gates changed'):
                        entry()
                execute.assert_not_called()

    def test_focus_opens_the_workspace_then_the_sessions_actual_pane(self):
        c=self.cards()[0]; c.update(actions=['focus'],branch='feature')
        snapshot={'workspaces':[{'id':WS,'layout':{'tabs':[{'panes':[{'id':'pane-actual','terminalId':T1}]}]}}]}
        deeplink=['open','superset://v2-workspace/'+WS]
        with mock.patch.object(C,'cli_snapshot',return_value=snapshot):
            cmds,_=actions.plan(c,'focus',{})
            self.assertEqual(cmds,[deeplink,[C.PARADEV,'panes','focus','--workspace',WS,'--pane','pane-actual']])
            with mock.patch.object(board,'find_card',return_value=c), mock.patch.object(C,'run',side_effect=[(0,'',''),(1,'','failed')]) as run, \
                 mock.patch.object(actions,'dry_run',return_value=False), mock.patch.object(actions,'log'), mock.patch.object(actions.time,'sleep'):
                self.assertTrue(actions.run_action(c['id'],'focus',{})['ok'])
                self.assertEqual([x.args[0] for x in run.call_args_list],cmds)

if __name__=='__main__': unittest.main()

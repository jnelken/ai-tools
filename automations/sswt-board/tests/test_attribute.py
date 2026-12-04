"""Attribution precedence and weighted transcript evidence, with synthetic acceptance fixtures."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent
sys.path.insert(0, str(SOURCE))
spec = importlib.util.spec_from_file_location('attribute_under_test', SOURCE / 'attribute.py')
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
NOW = 1796399000

def tool(command, age=0, name='Bash', **extra):
    return {'type': 'assistant', 'timestamp': NOW - age, 'message': {'content': [
        {'type': 'tool_use', 'name': name, 'input': {'command': command, **extra}}]}}

class Attribution(unittest.TestCase):
    def setUp(self):
        self.catalog = [dict(id='wt-'+repo, workspace_id='ws-'+repo, kind='sswt', repo='acme/'+repo,
                             branch='feature-'+repo, path='/worktrees/'+repo, pr={'number': n})
                        for repo, n in [('woodrow',2077),('api',1859),('folio-platform',95)]]
        self.session = {'workspace_id': 'root', 'cwd': '/code/woodrow', 'local': True}

    def resolve(self, **kw):
        return A.resolve(dict(self.session, **kw), self.catalog)

    def test_workspace_then_registry_cwd_have_precedence(self):
        ts, link = self.resolve(workspace_id='ws-api', cwd='/worktrees/woodrow/src')
        self.assertEqual((ts[0]['repo'],link['source'],link['confidence']), ('acme/api','workspace','certain'))
        ts, link = self.resolve(cwd='/worktrees/woodrow/src')
        self.assertEqual((ts[0]['repo'],link['source']), ('acme/woodrow','cwd'))
        self.assertEqual(self.resolve(cwd='/worktrees/woodrow-other')[0], [])
        self.assertEqual(self.resolve()[0], [])

    def test_root_supademo_multi_target_threshold(self):
        es = [tool('git -C /worktrees/woodrow status'),tool('gh pr view 1859 --repo acme/api'),
              tool('cd /worktrees/woodrow && git diff'), tool('gh pr view 95 --repo acme/folio-platform',age=22000)]
        ts, link = self.resolve(entries=es, now=NOW)
        self.assertEqual([t['repo'] for t in ts], ['acme/woodrow','acme/api'])
        self.assertEqual((link['source'],link['confidence']), ('transcript','high'))
        self.assertTrue(any('woodrow' in e for e in link['evidence']))

    def test_no_repo_pr95_transcript_only_uses_cd_context(self):
        es=[tool('cd /worktrees/folio-platform && gh pr view 95')]
        ts, link=self.resolve(workspace_id='issues',cwd='/sessions/issues',entries=es,now=NOW,
                              session_name='api#1859',name_source='hook')
        self.assertEqual((ts[0]['pr']['number'],link['source']), (95,'transcript'))

    def test_tool_paths_and_assistant_urls_have_different_weights(self):
        es=[tool('',name='Edit',file_path='/worktrees/api/src/a.py'),
            {'type':'assistant','timestamp':NOW,'message':{'content':[{'type':'text',
             'text':'https://github.com/acme/woodrow/pull/2077'}]}}]
        self.assertEqual([t['repo'] for t in self.resolve(entries=es,now=NOW)[0]],['acme/api'])
        es.append(tool('gh pr checks https://github.com/acme/woodrow/pull/2077'))
        self.assertEqual(len(self.resolve(entries=es,now=NOW)[0]),2)

    def test_title_hook_name_and_pr_link_fallbacks(self):
        for kw, source, confidence in [({'title':'◐ folio-platform#95 review'},'title','high'),
            ({'session_name':'folio-platform#95','name_source':'hook'},'hook_name','high'),
            ({'entries':[{'type':'pr-link','prRepository':'acme/folio-platform','prNumber':95}]},'pr_link','medium')]:
            ts, link = self.resolve(**kw)
            self.assertEqual((ts[0]['pr']['number'],link['source'],link['confidence']),(95,source,confidence))
        self.assertEqual(self.resolve(session_name='folio-platform#95',name_source='auto')[0],[])
        ts, link=self.resolve(title='api#1859',session_name='folio-platform#95',name_source='hook')
        self.assertEqual((ts[0]['repo'],link['source']),('acme/api','title'))

    def test_remote_uses_only_workspace_and_title(self):
        ts,link=self.resolve(local=False,cwd='/worktrees/api',entries=[tool('cd /worktrees/api')],title='folio-platform#95')
        self.assertEqual((ts[0]['repo'],link['source']),('acme/folio-platform','title'))
        self.assertEqual(self.resolve(local=False,cwd='/worktrees/api')[0],[])

    def test_user_text_sidechains_and_stale_evidence_do_not_link(self):
        es=[{'type':'user','timestamp':NOW,'message':{'content':'https://github.com/acme/api/pull/1859'}},
            dict(tool('cd /worktrees/api'),isSidechain=True), tool('cd /worktrees/woodrow',age=22000)]
        self.assertEqual(self.resolve(entries=es,now=NOW)[0],[])

    def test_ambiguous_short_repo_tag_does_not_guess(self):
        self.catalog.append(dict(self.catalog[0],id='fork',repo='fork/woodrow'))
        self.assertEqual(self.resolve(title='woodrow#2077')[0],[])

    def test_transcript_cache_reuses_tail_and_invalidates_on_size(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'session.jsonl'; path.write_text(json.dumps(tool('cd /worktrees/api'))+'\n')
            with mock.patch.object(A.C,'tail_entries',wraps=A.C.tail_entries) as read:
                A.scan(str(path)); A.scan(str(path)); self.assertEqual(read.call_count,1)
                with path.open('a') as f: f.write(json.dumps(tool('cd /worktrees/woodrow'))+'\n')
                A.scan(str(path)); self.assertEqual(read.call_count,2)

if __name__=='__main__': unittest.main()

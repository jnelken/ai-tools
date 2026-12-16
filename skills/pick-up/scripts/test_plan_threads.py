import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plan_threads as pt  # noqa: E402

PLAN = """# Roadmap thing

> **Suggested execution:** Sonnet with high reasoning.

> **Machines:** personal — advance-roadmap runs only there

## Status
> **Machines:** work

## Open threads
- [ ] Restart Slackagent
- [ ] [work] Check the #pr-review flusher
- [ ] [on jake2, personal-wsl] Agent-host only
- [x] Done already
### Sub
- [ ] Nested section thread

## Approach
- [ ] Not a thread
"""

UNSCOPED = """# Shared

## Open threads
- [ ] Everyone sees this
"""


def texts(result):
    return [t['text'] for t in result['threads']]


class ScratchPlans(unittest.TestCase):
    def test_in_progress_plans_are_listed_from_the_primary_checkout_even_in_a_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, 'repo')
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
            plans = repo / '.in-progress' / 'plans'
            plans.mkdir(parents=True)
            (plans / 's.md').write_text(UNSCOPED, encoding='utf8')
            worktree = Path(tmp, 'wt')
            subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-q', '-b', 'b', str(worktree)], check=True)
            for workspace in (repo, worktree):
                result = pt.collect(workspace, Path(tmp, 'none'), 7, ident=('work', {'x'}, ''))
                self.assertEqual(texts(result), ['Everyone sees this'])


class Scope(unittest.TestCase):
    def test_tokens_ignore_reason(self):
        self.assertEqual(pt.tokens('personal — runs on Dropbox'), {'personal'})
        self.assertEqual(pt.tokens('jake2, personal-wsl (agent hosts)'), {'jake2', 'personal-wsl'})

    def test_visible(self):
        self.assertTrue(pt.visible(None, 'work', {'jake1'}))
        self.assertTrue(pt.visible({'personal'}, None, {'mac'}))  # unknown machine sees everything
        self.assertFalse(pt.visible({'personal'}, 'work', {'jake1', 'work-mac'}))
        self.assertTrue(pt.visible({'work'}, 'work', {'jake1'}))
        self.assertTrue(pt.visible({'jake2'}, 'work', {'jake2', 'work-mac'}))
        self.assertFalse(pt.visible({'jake2'}, 'work', {'jake1', 'work-mac'}))

    def test_threads_parse_preamble_only_and_open_threads_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'p.md')
            path.write_text(PLAN)
            scope, found = pt.threads(path)
        self.assertEqual(scope, {'personal'})  # the Machines line inside ## Status is ignored
        self.assertEqual([t for _, t, _ in found], [
            'Restart Slackagent', '[work] Check the #pr-review flusher',
            '[on jake2, personal-wsl] Agent-host only', 'Nested section thread'])
        self.assertEqual([s for _, _, s in found], [None, {'work'}, {'jake2', 'personal-wsl'}, None])


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo, self.harness = root / 'repo', root / 'plans'
        (self.repo / 'docs' / 'plans' / 'archive').mkdir(parents=True)
        self.harness.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        self.set_origin('git@github.com:jnelken/ai-tools.git')
        (self.repo / 'docs/plans/roadmap.md').write_text(PLAN)
        (self.repo / 'docs/plans/shared.md').write_text(UNSCOPED)
        (self.repo / 'docs/plans/archive/old.md').write_text(UNSCOPED.replace('Everyone', 'Archived'))
        old = self.harness / 'stale.md'
        old.write_text(UNSCOPED.replace('Everyone', 'Stale harness'))
        os.utime(old, (0, 0))
        (self.harness / 'fresh.md').write_text(UNSCOPED.replace('Everyone', 'Fresh harness'))

    def tearDown(self):
        self.tmp.cleanup()

    def set_origin(self, url):
        subprocess.run(['git', '-C', str(self.repo), 'remote', 'remove', 'origin'], capture_output=True)
        if url:
            subprocess.run(['git', '-C', str(self.repo), 'remote', 'add', 'origin', url], check=True)

    def test_only_ai_tools_and_dotfiles_are_filtered(self):
        work = ['jake1', 'work-mac']
        self.set_origin('https://github.com/jnelken/dotfiles')
        self.assertNotIn('Restart Slackagent', texts(self.run_as('work', work)))
        for url in ('git@github.com:Concentro-Inc/api.git', 'git@github.com:jnelken/mailcrush.git', None):
            self.set_origin(url)
            result = self.run_as('work', work)
            self.assertFalse(result['machine_scoped_repo'])
            self.assertIn('Restart Slackagent', texts(result))

    def test_harness_plans_are_never_filtered(self):
        (self.harness / 'scoped.md').write_text(PLAN)
        self.assertIn('Restart Slackagent', [t['text'] for t in self.run_as('work', ['jake1'])['threads']
                                             if t['plan'].endswith('scoped.md')])

    def run_as(self, kind, names, show_all=False):
        return pt.collect(self.repo, self.harness, 7, show_all, ident=(kind, set(names), 'test'))

    def test_work_machine_hides_personal_plan_but_keeps_work_override(self):
        self.assertEqual(texts(self.run_as('work', ['jake1', 'work-mac'])), [
            '[work] Check the #pr-review flusher', 'Everyone sees this', 'Fresh harness sees this'])

    def test_agent_host_tag(self):
        self.assertIn('[on jake2, personal-wsl] Agent-host only', texts(self.run_as('work', ['jake2', 'work-mac'])))

    def test_personal_machine(self):
        self.assertEqual(texts(self.run_as('personal', ['mac', 'personal-mac'])), [
            'Restart Slackagent', 'Nested section thread', 'Everyone sees this', 'Fresh harness sees this'])

    def test_unknown_machine_and_all_show_everything(self):
        everything = ['Restart Slackagent', '[work] Check the #pr-review flusher',
                      '[on jake2, personal-wsl] Agent-host only', 'Nested section thread',
                      'Everyone sees this', 'Fresh harness sees this']
        self.assertEqual(texts(self.run_as(None, ['mac'])), everything)
        self.assertEqual(texts(self.run_as('work', ['jake1'], show_all=True)), everything)

    def test_repo_paths_are_relative(self):
        plans = {t['plan'] for t in self.run_as(None, [])['threads']}
        self.assertIn('docs/plans/roadmap.md', plans)
        self.assertIn(str(self.harness / 'fresh.md'), plans)

    def test_cli_reads_machine_from_isolated_config(self):
        config = Path(self.tmp.name, 'config.json')
        config.write_text(json.dumps({'machine': 'work-mac'}))
        env = dict(os.environ, AGENT_PROFILE_CONFIG=str(config), IS_PERSONAL_MACHINE_BIN='/nonexistent')
        env.pop('AGENT_MACHINE', None)
        out = subprocess.run([sys.executable, str(HERE / 'plan_threads.py'), '--workspace', str(self.repo),
                              '--harness-dir', str(self.harness)], env=env, capture_output=True, text=True, check=True)
        result = json.loads(out.stdout)
        self.assertEqual(result['machine']['kind'], 'work')
        self.assertNotIn('Restart Slackagent', texts(result))
        env['AGENT_MACHINE'] = 'personal-wsl'
        out = subprocess.run([sys.executable, str(HERE / 'plan_threads.py'), '--workspace', str(self.repo),
                              '--harness-dir', str(self.harness)], env=env, capture_output=True, text=True, check=True)
        self.assertIn('Restart Slackagent', texts(json.loads(out.stdout)))


if __name__ == '__main__':
    unittest.main()

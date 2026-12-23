import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

LIB = Path(__file__).parents[1] / 'lib'
spec = importlib.util.spec_from_file_location('repo_sync', LIB / 'repo_sync.py')
repo_sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo_sync)


def git(*args, cwd=None):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'})


class RepoSyncTests(unittest.TestCase):
    """GitHub is stood in for by a repo list, a path check and local bare origins."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.code = self.base / 'code'
        self.code.mkdir()
        self.origins = self.base / 'origins'
        self.root = self.base / 'root'
        patcher = patch.object(repo_sync, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.paths = {}

    def origin(self, name, files):
        """A bare origin for `name` whose main branch holds `files` ({path: text})."""
        work = self.base / 'work' / name
        work.mkdir(parents=True)
        git('init', '-q', '-b', 'main', str(work))
        for path, text in files.items():
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text(text)
            if path.endswith('setup'):
                (work / path).chmod(0o755)
        git('add', '-A', cwd=work)
        git('commit', '-q', '-m', 'init', cwd=work)
        bare = self.origins / f'{name}.git'
        bare.parent.mkdir(exist_ok=True)
        git('clone', '-q', '--bare', str(work), str(bare))
        self.paths[name] = set(files)
        return {'name': name, 'owner': {'login': 'jnelken'}}

    def path_check(self, name, path):
        return any(p == path or p.startswith(path.rstrip('/') + '/') for p in self.paths.get(name, ()))

    def cloner(self, code, name):
        target = Path(code) / name
        git('clone', '-q', str(self.origins / f'{name}.git'), str(target))
        return target

    def test_only_missing_roadmap_repos_are_cloned(self):
        repos = [self.origin('has-roadmap', {'ROADMAP.md': '# plan\n'}),
                 self.origin('has-plans', {'docs/plans/a.md': 'x'}),
                 self.origin('no-plan', {'README.md': 'x'}),
                 {**self.origin('archived', {'ROADMAP.md': 'x'}), 'archived': True},
                 {**self.origin('forked', {'ROADMAP.md': 'x'}), 'fork': True},
                 self.origin('already-here', {'ROADMAP.md': 'x'})]
        (self.code / 'already-here').mkdir()
        results = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                 log=lambda *_: None)
        self.assertEqual(sorted(r['repo'] for r in results), ['has-plans', 'has-roadmap'])
        self.assertTrue((self.code / 'has-roadmap' / 'ROADMAP.md').exists())
        self.assertFalse((self.code / 'no-plan').exists())
        self.assertEqual(list((self.code / 'already-here').iterdir()), [])
        self.assertTrue((self.root / 'repo-sync.json').exists())

    def test_listed_repo_is_cloned_without_a_roadmap(self):
        repos = [self.origin('tooling', {'README.md': 'x'})]
        with patch.dict(os.environ, {'ADVANCE_ROADMAP_SYNC_REPOS': 'tooling'}):
            results = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                     log=lambda *_: None)
        self.assertEqual(results[0]['clone'], 'done')

    def test_repo_setup_script_runs_after_clone(self):
        repos = [self.origin('app', {'ROADMAP.md': 'x', '.roadmap/setup': '#!/bin/sh\ntouch .set-up\n',
                                     '.env.example': 'KEY=\n'})]
        result = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                log=lambda *_: None)[0]
        self.assertEqual(result['setup'], 'done')
        self.assertIn('.env', result['reason'])
        self.assertTrue((self.code / 'app' / '.set-up').exists())

    def test_lockfile_setup_uses_the_matching_tool(self):
        bin_dir = self.base / 'bin'
        bin_dir.mkdir()
        npm = bin_dir / 'npm'
        npm.write_text('#!/bin/sh\necho "$@" > npm-args\n')
        npm.chmod(0o755)
        repos = [self.origin('web', {'ROADMAP.md': 'x', 'package.json': '{}', 'package-lock.json': '{}'})]
        with patch.dict(os.environ, {'PATH': f'{bin_dir}:{os.environ["PATH"]}'}):
            result = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                    log=lambda *_: None)[0]
        self.assertEqual(result['setup'], 'done')
        self.assertEqual((self.code / 'web' / 'npm-args').read_text().strip(), 'ci')

    def test_lockfile_without_package_json_is_not_installed(self):
        repos = [self.origin('dots', {'ROADMAP.md': 'x', 'package-lock.json': '{}'})]
        result = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                log=lambda *_: None)[0]
        self.assertEqual((result['clone'], result['setup']), ('done', 'skipped'))

    def test_missing_tool_skips_setup_but_keeps_the_clone(self):
        repos = [self.origin('rusty', {'ROADMAP.md': 'x', 'Cargo.lock': ''})]
        with patch.object(repo_sync.shutil, 'which', return_value=None):
            result = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                    log=lambda *_: None)[0]
        self.assertEqual((result['clone'], result['setup']), ('done', 'skipped'))
        self.assertIn('cargo', result['reason'])

    def test_failed_clone_is_recorded_and_others_continue(self):
        repos = [{'name': 'gone', 'owner': {'login': 'jnelken'}}, self.origin('ok', {'ROADMAP.md': 'x'})]
        self.paths['gone'] = {'ROADMAP.md'}
        results = repo_sync.sync(self.code, repos=repos, path_check=self.path_check, cloner=self.cloner,
                                 log=lambda *_: None)
        by = {r['repo']: r for r in results}
        self.assertEqual(by['gone']['clone'], 'failed')
        self.assertEqual(by['ok']['clone'], 'done')
        self.assertFalse((self.code / 'gone').exists())

    def test_dry_run_clones_nothing(self):
        repos = [self.origin('has-roadmap', {'ROADMAP.md': 'x'})]
        results = repo_sync.sync(self.code, dry_run=True, repos=repos, path_check=self.path_check,
                                 cloner=self.cloner, log=lambda *_: None)
        self.assertEqual(results[0]['clone'], 'would clone')
        self.assertFalse((self.code / 'has-roadmap').exists())

    def test_off_by_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ADVANCE_ROADMAP_REPO_SYNC', None)
            self.assertFalse(repo_sync.enabled())


if __name__ == '__main__':
    unittest.main()

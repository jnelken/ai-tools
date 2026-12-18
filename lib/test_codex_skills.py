"""Install real skill sources in temporary homes without executing skill workflows."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    'ux-review': 'skills/ux-review',
    'self-destruct': 'skills/self-destruct/codex',
    'ascii-replace': 'skills/ascii-replace',
    'ascii-fix': 'skills/ascii-fix',
    'handoff': 'skills/handoff',
    'close-out': 'skills/close-out/public',
    'pick-up': 'skills/pick-up/public',
    'peer-resume': 'skills/peer-resume',
    'session-audit': 'skills/session-audit',
    'instruction-profile-maintenance': 'skills/instruction-profile-maintenance',
    'post-pr': 'skills/post-pr',
    'resolve-conflict': 'skills/resolve-conflict/codex',
    'tighten': 'skills/tighten/codex',
    'validate': 'skills/validate/codex',
}


class CodexSkillTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve() / 'test home'
        self.home.mkdir()
        self.deploy = self.home / '.ai-tools'
        for name in TARGETS:
            shutil.copytree(ROOT / 'skills' / name, self.deploy / 'skills' / name)
        for directory in ('agents', 'commands', 'skills/find', 'skills/ui-hygiene', 'automations/reap-sswts'):
            shutil.copytree(ROOT / directory, self.deploy / directory)
        self.codex = self.home / '.codex'
        self.env = dict(os.environ, HOME=str(self.home))
        self.env.pop('AI_TOOLS_HOME', None)

    def install(self):
        return subprocess.run(['python3', str(ROOT / 'bin/install-codex-skills')],
                              cwd=ROOT, env=self.env, capture_output=True, text=True,
                              timeout=10)

    def assert_installed(self):
        for name, source in TARGETS.items():
            dest = self.codex / 'skills' / name
            self.assertTrue(dest.is_symlink(), dest)
            self.assertEqual(dest.resolve(), self.deploy / source)
            self.assertTrue((dest / 'SKILL.md').is_file())

    def test_clean_default_home_and_unique_discovery(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed()
        self.assertTrue((self.codex / 'skills/ux-review/references/saved-items.md').is_file())
        resume = (self.codex / 'skills/peer-resume').resolve()
        self.assertTrue((resume.parent / 'find/SKILL.md').is_file())
        roles = self.codex / 'agents'
        self.assertCountEqual((p.name for p in roles.iterdir()),
                              ['researcher.toml', 'ui-hygiene.toml', 'implementer.toml', 'ux-reviewer.toml'])
        for role in roles.iterdir():
            self.assertEqual(role.resolve(), self.deploy / 'agents/codex' / role.name)
        # Mirror recursive discovery, following skill links. Each name appears once.
        discovered = []
        for folder, _, files in os.walk(self.codex / 'skills', followlinks=True):
            if 'SKILL.md' in files:
                text = (Path(folder) / 'SKILL.md').read_text()
                discovered += [line.removeprefix('name: ').strip()
                               for line in text.splitlines() if line.startswith('name: ')]
        self.assertCountEqual(discovered, TARGETS)

    def test_rename_removes_only_the_retired_managed_link(self):
        old = self.codex / 'skills/resume-session'
        old.parent.mkdir(parents=True)
        old_source = self.deploy / 'skills/resume-session'
        old.symlink_to(old_source, target_is_directory=True)

        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.lexists(old))
        self.assert_installed()

        custom = self.home / 'custom resume skill'
        old.symlink_to(custom, target_is_directory=True)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(old.readlink(), custom)

    def test_custom_homes_and_idempotence(self):
        custom = self.home / 'deploy clone'
        self.deploy.rename(custom)
        self.deploy = custom
        self.env.update(AI_TOOLS_HOME=str(custom) + '/')
        self.assertEqual(self.install().returncode, 0)
        self.assert_installed()
        before = {p.name: p.lstat().st_ino for p in (self.codex / 'skills').iterdir()}
        again = self.install()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(again.stdout, '')
        self.assertEqual(before, {p.name: p.lstat().st_ino
                                  for p in (self.codex / 'skills').iterdir()})

    def test_canonical_instructions_scripts_and_policy_stay_live(self):
        self.assertEqual(self.install().returncode, 0)
        adapter = (self.codex / 'skills/self-destruct').resolve()
        self.assertEqual(adapter.parent, self.deploy / 'skills/self-destruct')
        canonical = adapter.parent / 'SKILL.md'
        script = adapter.parent / 'scripts/teardown.sh'
        canonical.write_text(canonical.read_text() + '\nLive source update\n')
        script.write_text(script.read_text() + '\n# Live script update\n')
        installed = self.codex / 'skills/self-destruct'
        self.assertIn('Live source update', (installed / '../SKILL.md').read_text())
        self.assertIn('Live script update', (installed / '../scripts/teardown.sh').read_text())
        self.assertEqual((installed / 'agents/openai.yaml').read_text(),
                         'policy:\n  allow_implicit_invocation: false\n')
        self.assertFalse((self.home / '.claude').exists())

    def test_conflicts_preserve_files_directories_and_unrelated_symlinks(self):
        for kind in ('file', 'directory', 'symlink', 'dangling symlink'):
            with self.subTest(kind=kind):
                shutil.rmtree(self.codex, ignore_errors=True)
                dest = self.codex / 'skills/self-destruct'
                dest.parent.mkdir(parents=True)
                other = self.home / (kind + ' target')
                if kind == 'file':
                    dest.write_text('keep this file')
                elif kind == 'directory':
                    dest.mkdir()
                    (dest / 'SKILL.md').write_text('keep local adapter')
                else:
                    if kind == 'symlink':
                        other.mkdir()
                        (other / 'SKILL.md').write_text('keep unrelated skill')
                    dest.symlink_to(other, target_is_directory=True)
                before = dest.lstat()
                result = self.install()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(dest), result.stderr)
                after = dest.lstat()
                # Reading an occupied file may update its access time.
                for attr in ('st_dev', 'st_ino', 'st_mode', 'st_size', 'st_mtime_ns', 'st_ctime_ns'):
                    self.assertEqual(getattr(after, attr), getattr(before, attr))
                self.assertEqual(list(dest.parent.iterdir()), [dest])
                if kind == 'file':
                    self.assertEqual(dest.read_text(), 'keep this file')
                elif kind == 'directory':
                    self.assertEqual((dest / 'SKILL.md').read_text(), 'keep local adapter')
                else:
                    self.assertEqual(dest.readlink(), other)
                    if other.exists():
                        self.assertEqual((other / 'SKILL.md').read_text(), 'keep unrelated skill')

    def test_relative_correct_symlink_is_accepted_without_replacement(self):
        dest = self.codex / 'skills/handoff'
        dest.parent.mkdir(parents=True)
        relative = os.path.relpath(self.deploy / 'skills/handoff', dest.parent)
        dest.symlink_to(relative)
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(str(dest.readlink()), relative)
        self.assert_installed()

    def test_occupied_agent_preserves_local_definition(self):
        existing = self.codex / 'agents/researcher.toml'
        existing.parent.mkdir(parents=True)
        existing.write_text('name = "local-researcher"')
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(existing), result.stderr)
        self.assertEqual(existing.read_text(), 'name = "local-researcher"')
        self.assertFalse((self.codex / 'skills').exists())

    def test_missing_source_fails_before_installing_anything(self):
        (self.deploy / 'skills/self-destruct/scripts/teardown.sh').unlink()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing maintained source', result.stderr)
        self.assertFalse(self.codex.exists())

    def test_missing_art_fails_before_installing_anything(self):
        for path in (self.deploy / 'skills/self-destruct/assets/art').glob('*.txt'):
            path.unlink()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing maintained source', result.stderr)
        self.assertFalse(self.codex.exists())

    def test_missing_ascii_renderer_fails_before_installing_anything(self):
        (self.deploy / 'skills/ascii-fix/scripts/render.py').unlink()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing maintained source', result.stderr)
        self.assertFalse(self.codex.exists())


if __name__ == '__main__':
    unittest.main()

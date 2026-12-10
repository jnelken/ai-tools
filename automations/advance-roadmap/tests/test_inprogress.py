"""The .in-progress folder files every item by state: open, scheduled, claimed, owners."""
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import inprogress

NOW = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
UNKNOWN = lambda *a: inprogress.UNKNOWN


def repo(temp, real=False):
    root = Path(temp)
    if real:
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), 'config', 'core.excludesFile', '/dev/null'], check=True)
    else:
        (root / '.git').mkdir()
    return root


def write(root, name, text):
    (root / '.in-progress').mkdir(exist_ok=True)
    (root / '.in-progress' / name).write_text(text)


def read(root, name):
    path = root / '.in-progress' / name
    return path.read_text() if path.exists() else None


class FilingTests(unittest.TestCase):
    def test_future_items_move_to_scheduled_with_their_heading_and_due_ones_stay(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', '# In Progress\n\nContext prose.\n\n## Blocked\n'
                  '- [ ] [not before 2026-12-11] tomorrow\n  - detail\n'
                  '- [ ] [not before 2026-12-10T16:00Z] in an hour\n'
                  '- [ ] [not before 2026-12-10T14:00Z] an hour ago\n'
                  '- [ ] [not before 2026-12-10] today\n'
                  '- [ ] [not before soon] malformed\n'
                  '- [ ] plain\n')
            report = inprogress.sync(root, now=NOW)
            self.assertEqual((report['open'], report['scheduled']), (4, 2))
            self.assertEqual(read(root, 'scheduled.md'), '# Scheduled\n\n## Blocked\n'
                             '- [ ] [not before 2026-12-11] tomorrow\n  - detail\n'
                             '- [ ] [not before 2026-12-10T16:00Z] in an hour\n')
            self.assertIn('Context prose.', read(root, 'open.md'))
            self.assertNotIn('tomorrow', read(root, 'open.md'))

    def test_scheduled_items_return_to_their_heading_when_due(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', '# In Progress\n\n## Blocked\n- [ ] other\n\n## Close-out sessions\n- 2026-12-01 — abc\n')
            write(root, 'scheduled.md', '# Scheduled\n\n## Blocked\n- [ ] [not before 2026-12-10T14:00Z] due\n'
                  '\n## Decisions needed\n- [ ] [not before 2026-12-09] also due\n')
            inprogress.sync(root, now=NOW)
            self.assertIsNone(read(root, 'scheduled.md'))
            self.assertEqual(read(root, 'open.md'), '# In Progress\n\n## Blocked\n- [ ] other\n'
                             '- [ ] [not before 2026-12-10T14:00Z] due\n\n## Decisions needed\n'
                             '- [ ] [not before 2026-12-09] also due\n\n## Close-out sessions\n- 2026-12-01 — abc\n')

    def test_leased_items_and_punch_ins_leave_open_md(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', '# In Progress\n\n- [ ] mine\n  - Lease: s1 | claude | h | expected 2026-12-10T19:00Z\n'
                  '- [ ] free\n\n<!-- agent-work:s2 -->\n- [ ] Ticket: none | Session: s2 | Provider: claude | Model: m\n'
                  '<!-- /agent-work:s2 -->\n')
            report = inprogress.sync(root, now=NOW)
            self.assertEqual((report['open'], report['claimed'], report['owners']), (1, 1, 1))
            self.assertEqual(read(root, 'open.md'), '# In Progress\n\n- [ ] free\n')
            self.assertIn('- [ ] mine\n  - Lease: s1', read(root, 'claimed.md'))
            self.assertIn('agent-work:s2', read(root, 'owners.md'))

    def test_nested_checkbox_belongs_to_its_parent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', '# In Progress\n\n- [ ] parent\n  - [ ] child\n- [ ] sibling\n')
            self.assertEqual(inprogress.sync(root, now=NOW)['open'], 2)

    def test_reaping_drops_dead_owners_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'claimed.md', '# Claimed\n\n- [ ] held\n  - Lease: dead | claude | h | expected 2026-12-10T19:00Z\n')
            write(root, 'owners.md', '# Owners\n\n<!-- agent-work:gone -->\n- [ ] Ticket: none | Session: gone | Provider: claude | Model: m\n'
                  '<!-- /agent-work:gone -->\n\n<!-- agent-work:codex1 -->\n- [ ] Ticket: none | Session: codex1 | Provider: codex | Model: m\n'
                  '<!-- /agent-work:codex1 -->\n')
            state = lambda session, host, provider: inprogress.DEAD if session in ('dead', 'gone') else inprogress.UNKNOWN
            report = inprogress.sync(root, now=NOW, reap=True, state=state)
            self.assertEqual(sorted(s for _, s in report['reaped']), ['dead', 'gone'])
            self.assertEqual(read(root, 'open.md'), '# In Progress\n\n- [ ] held\n')
            self.assertIsNone(read(root, 'claimed.md'))
            self.assertNotIn('gone', read(root, 'owners.md'))
            self.assertIn('codex1', read(root, 'owners.md'))


class PunchInHostTests(unittest.TestCase):
    def test_hostless_block_is_unknown_without_a_local_transcript(self):
        lines = ['<!-- agent-work:zz -->', '- [ ] Ticket: none | Session: zz | Provider: claude | Model: m', '<!-- /agent-work:zz -->']
        self.assertEqual(inprogress._block_host(lines, 'no-such-session-xyz', 'claude'), '?')
        lines.insert(2, '  - Host: elsewhere')
        self.assertEqual(inprogress._block_host(lines, 'zz', 'claude'), 'elsewhere')

    def test_other_hosts_punch_in_is_never_reaped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'owners.md', '# Owners\n\n<!-- agent-work:far -->\n- [ ] Ticket: none | Session: far | Provider: claude | Model: m\n'
                  '  - Host: elsewhere\n<!-- /agent-work:far -->\n')
            report = inprogress.sync(root, now=NOW, reap=True)
            self.assertEqual(report['reaped'], [])
            self.assertEqual(report['owners'], 1)


class ResetTests(unittest.TestCase):
    def test_nothing_anywhere_resets_open_md(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', '# In Progress\n\n_Last updated: 2026-12-01_\n\n## Close-out sessions\n- 2026-12-01 — abc\n')
            self.assertTrue(inprogress.sync(root, now=NOW)['reset'])
            self.assertEqual(read(root, 'open.md'), inprogress.TEMPLATE)

    def test_scheduled_claimed_or_urgent_items_block_the_reset(self):
        for name, text in (('scheduled.md', '# Scheduled\n\n- [ ] [not before 2027-01-01] later\n'),
                           ('claimed.md', '# Claimed\n\n- [ ] x\n  - Lease: s | claude | h | expected 2026-12-10T19:00Z\n'),
                           ('open.md', '# In Progress\n\n## Urgent, tracked elsewhere\n- CON-1 — why\n')):
            with tempfile.TemporaryDirectory() as temp:
                root = repo(temp)
                write(root, 'open.md', '# In Progress\n\nContext.\n')
                write(root, name, text)
                self.assertFalse(inprogress.sync(root, now=NOW)['reset'], name)


class MigrationTests(unittest.TestCase):
    def test_legacy_only_moves_and_is_split(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            (root / '.claude').mkdir()
            (root / '.claude' / 'IN_PROGRESS.md').write_text(
                '# In Progress\n\n_Last updated: 2026-12-01_\n\n- [ ] now\n- [ ] [not before 2027-01-01] later\n')
            report = inprogress.sync(root, now=NOW)
            self.assertEqual(report['migrated'], ['.claude/IN_PROGRESS.md'])
            self.assertFalse((root / '.claude' / 'IN_PROGRESS.md').exists())
            self.assertEqual(read(root, 'open.md'), '# In Progress\n\n_Last updated: 2026-12-01_\n\n- [ ] now\n')
            self.assertIn('later', read(root, 'scheduled.md'))
            self.assertEqual(len(list((root / '.git').glob('in-progress-legacy-*'))), 1)
            self.assertEqual(report['last_updated'], '2026-12-01')

    def test_both_legacy_files_merge_into_open_md(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            (root / '.claude').mkdir()
            (root / '.claude' / 'IN_PROGRESS.md').write_text('# In Progress\n\n- [ ] from claude\n')
            (root / 'IN_PROGRESS.md').write_text('# In progress\n\n- [ ] from root\n')
            report = inprogress.sync(root, now=NOW)
            self.assertEqual(report['open'], 2)
            text = read(root, 'open.md')
            self.assertIn('- [ ] from claude', text)
            self.assertIn('## Migrated from IN_PROGRESS.md (2026-12-10)\n\n- [ ] from root', text)
            self.assertFalse((root / 'IN_PROGRESS.md').exists())

    def test_empty_legacy_template_is_just_removed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            (root / 'IN_PROGRESS.md').write_text(inprogress.TEMPLATE)
            inprogress.sync(root, now=NOW)
            self.assertFalse((root / 'IN_PROGRESS.md').exists())
            self.assertFalse((root / '.in-progress').exists())

    def test_tracked_root_file_is_project_documentation_and_stays(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp, real=True)
            (root / 'IN_PROGRESS.md').write_text('# Roadmap\n- [ ] public\n')
            subprocess.run(['git', '-C', str(root), 'add', 'IN_PROGRESS.md'], check=True)
            inprogress.sync(root, now=NOW)
            self.assertTrue((root / 'IN_PROGRESS.md').exists())
            self.assertFalse((root / '.in-progress').exists())

    def test_symlinked_legacy_or_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            (root / 'elsewhere').write_text('- [ ] x\n')
            (root / 'IN_PROGRESS.md').symlink_to(root / 'elsewhere')
            with self.assertRaises(ValueError):
                inprogress.sync(root, now=NOW)
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            (root / 'elsewhere').mkdir()
            (root / '.in-progress').symlink_to(root / 'elsewhere')
            with self.assertRaises(ValueError):
                inprogress.sync(root, now=NOW)


class IgnoreTests(unittest.TestCase):
    def test_unignored_folder_is_added_to_info_exclude_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp, real=True)
            self.assertTrue(inprogress.ensure_ignored(root))
            self.assertTrue(inprogress.ensure_ignored(root))
            self.assertEqual((root / '.git' / 'info' / 'exclude').read_text().count('/.in-progress/'), 1)

    def test_worktree_resolves_to_primary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(Path(temp) / 'primary', real=True) if (Path(temp) / 'primary').mkdir() is None else None
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@t',
                            'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
            wt = Path(temp) / 'wt'
            subprocess.run(['git', '-C', str(root), 'worktree', 'add', '-q', str(wt), '-b', 'b'], check=True)
            (wt / 'sub').mkdir()
            self.assertEqual(inprogress.find_root(wt / 'sub'), root.resolve())


if __name__ == '__main__':
    unittest.main()

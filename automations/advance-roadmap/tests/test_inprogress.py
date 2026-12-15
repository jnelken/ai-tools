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


A = '73e1e05a-48bf-4dbe-98ae-514254208c40'
B = '9608f52b-d949-4eca-ac1d-04a511ade74b'
LIVE_SESSIONS = [{'sessionId': A, 'name': 'thinkpad-layout-plan'}, {'sessionId': B, 'name': 'review-focus-ring-pr'}]


class AdoptionTests(unittest.TestCase):
    """`sync --reap` leases an item to the one live session its `Owner` anchor names."""

    def sync(self, root, text, reap=True, sessions=LIVE_SESSIONS, name='open.md'):
        write(root, name, text)
        return inprogress.sync(root, now=NOW, reap=reap, state=UNKNOWN, sessions=sessions)

    def test_owner_id_in_section_prose_leases_every_item_in_that_section(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            report = self.sync(root, f'# In Progress\n\n## Layout\nOwner session {A}. Plan in CON-1.\n- [ ] S2 sidebar\n\n'
                                     '## Other\n- [ ] unrelated\n')
            claimed = read(root, 'claimed.md')
            self.assertIn(f'- [ ] S2 sidebar\n  - Lease: {A} | claude | {inprogress.local_host()} | expected 2026-12-10T19:00Z', claimed)
            self.assertIn('## Layout', claimed)
            self.assertIn('unrelated', read(root, 'open.md'))
            self.assertEqual(report['adopted'], [f'{A}: - [ ] S2 sidebar'])
            self.assertEqual(report['open'], 1)

    def test_backticked_current_name_after_owner_leases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            self.sync(root, '# In Progress\n\n## Pins\n- [ ] Owner since 2026-12-14: session `review-focus-ring-pr`. Review the PR\n')
            self.assertIn(f'Lease: {B}', read(root, 'claimed.md'))

    def test_names_and_ids_without_an_owner_anchor_do_not_lease(self):
        texts = ['- [ ] fix the thinkpad-layout-plan doc\n',
                 '- [ ] see `thinkpad-layout-plan` for context\n',
                 f'- [ ] Coordinating session {A} sent the handoff\n',
                 '- [ ] Owner: thinkpad-layout-plan (not backticked)\n',
                 '- [ ] Owner: `some-session-that-is-not-running`\n',
                 f'- [ ] Former owner: {A}\n']
        for text in texts:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as temp:
                root = repo(temp)
                report = self.sync(root, '# In Progress\n\n' + text)
                self.assertEqual(report['adopted'], [])
                self.assertIsNone(read(root, 'claimed.md'))

    def test_only_the_first_token_after_owner_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            self.sync(root, f'# In Progress\n\n## V\n**Owner: session `thinkpad-layout-plan`** (handoff from `review-focus-ring-pr`). '
                            f'Coordinating session {B}.\n- [ ] Jake reviews the design\n')
            self.assertIn(f'Lease: {A}', read(root, 'claimed.md'))

    def test_two_live_owners_in_scope_leave_the_item_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            report = self.sync(root, f'# In Progress\n\n## V\nOwner: {A}\n- [ ] item, Owner: `review-focus-ring-pr`\n')
            self.assertEqual(report['adopted'], [])

    def test_dead_or_foreign_owner_and_plain_sync_do_not_lease(self):
        text = f'# In Progress\n\n- [ ] Owner: {A} item\n'
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            self.assertEqual(self.sync(root, text, sessions=[])['adopted'], [])  # A is not running here
            self.assertEqual(self.sync(root, text, reap=False)['adopted'], [])
            self.assertIsNone(read(root, 'claimed.md'))

    def test_already_leased_item_keeps_its_lease(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            self.sync(root, f'# Claimed\n\n- [ ] Owner: {A} item\n  - Lease: {B} | claude | h | expected 2026-12-10T19:00Z\n',
                      name='claimed.md')
            claimed = read(root, 'claimed.md')
            self.assertIn(f'Lease: {B}', claimed)
            self.assertNotIn(f'Lease: {A}', claimed)

    def test_scheduled_item_with_a_live_owner_is_leased_keeping_its_tag(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', f'# In Progress\n\n## Layout\nOwner session {A}.\n')
            self.sync(root, '# Scheduled\n\n## Layout\n- [ ] [not before 2026-12-20] S4 floating layer\n', name='scheduled.md')
            self.assertIn(f'- [ ] [not before 2026-12-20] S4 floating layer\n  - Lease: {A}', read(root, 'claimed.md'))
            self.assertIsNone(read(root, 'scheduled.md'))

    def test_release_retires_the_owner_anchor_so_reap_does_not_lease_it_back(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            self.sync(root, f'# In Progress\n\n## Layout\nOwner session {A}.\n- [ ] S2\n\n## Pins\n**Owner: `thinkpad-layout-plan`**\n- [ ] P\n')
            self.assertEqual(inprogress.release(root, A, now=NOW, sessions=LIVE_SESSIONS), 2)
            text = read(root, 'open.md')
            self.assertIn(f'Former owner session {A}.', text)
            self.assertIn('**Former owner: `thinkpad-layout-plan`**', text)
            report = inprogress.sync(root, now=NOW, reap=True, state=UNKNOWN, sessions=LIVE_SESSIONS)
            self.assertEqual((report['adopted'], report['open']), ([], 2))

    def test_claim_does_not_adopt_other_items(self):
        with tempfile.TemporaryDirectory() as temp:
            root = repo(temp)
            write(root, 'open.md', f'# In Progress\n\n- [ ] Owner: {A} first\n- [ ] second\n')
            inprogress.claim(root, B, 'claude', 'second', '2026-12-10T19:00Z', now=NOW, state=UNKNOWN)
            self.assertNotIn(f'Lease: {A}', read(root, 'claimed.md'))
            self.assertIn('first', read(root, 'open.md'))

    def test_live_sessions_reads_running_records_only(self):
        import json, os
        with tempfile.TemporaryDirectory() as temp:
            Path(temp, '1.json').write_text(json.dumps({'sessionId': A, 'pid': os.getpid(), 'name': 'here'}))
            Path(temp, '2.json').write_text(json.dumps({'sessionId': B, 'pid': 2 ** 22 + 12345, 'name': 'gone'}))
            Path(temp, '3.json').write_text('not json')
            self.assertEqual(inprogress.live_sessions(temp), [{'sessionId': A, 'name': 'here'}])


if __name__ == '__main__':
    unittest.main()

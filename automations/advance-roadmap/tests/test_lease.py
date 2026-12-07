"""Leases mark which IN_PROGRESS.md items a live session holds; the expected time never expires one."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import lease
import punchin

HOST = lease.local_host()
FILE = """# In Progress

## In flight
- [ ] CON-1 first item
  - detail line
- [ ] CON-2 second item
- [ ] CON-3 third item mentioning CON-1 first item
<!-- agent-work:s9 -->
- [ ] Ticket: CON-2 | Session: s9 | Provider: codex | Model: x
<!-- /agent-work:s9 -->
"""


def fixture(temp, text=FILE):
    root = Path(temp)
    (root / '.git').mkdir()
    (root / '.claude').mkdir()
    path = root / '.claude' / 'IN_PROGRESS.md'
    path.write_text(text)
    return root, path


def state_of(**by_session):
    return lambda session, host, provider: by_session.get(session, lease.UNKNOWN)


class LeaseTests(unittest.TestCase):
    def test_claim_adds_sub_bullet_under_its_item_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
            lease.claim(root, 's1', 'claude', 'CON-2 second', hours=3, now=now)
            lines = path.read_text().split('\n')
            at = lines.index('- [ ] CON-2 second item')
            self.assertEqual(lines[at + 1], f'  - Lease: s1 | claude | {HOST} | expected 2026-12-07T15:00Z')
            self.assertEqual(lines[at + 2], '- [ ] CON-3 third item mentioning CON-1 first item')
            self.assertEqual(path.read_text().count('Lease:'), 1)

    def test_claim_lands_after_existing_sub_bullets(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-1 first item\n  - detail')
            lines = path.read_text().split('\n')
            at = lines.index('  - detail line')
            self.assertTrue(lines[at + 1].startswith('  - Lease: s1'))

    def test_ambiguous_or_missing_match_is_an_error_and_agent_work_blocks_are_not_items(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            before = path.read_text()
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'CON-1 first item')  # item 1 and item 3
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'Session: s9')  # registration block, not an item
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'no such text')
            self.assertEqual(path.read_text(), before)

    def test_live_or_unverifiable_owner_blocks_a_second_claim(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            for owner_state in (lease.LIVE, lease.UNKNOWN):
                with self.assertRaises(PermissionError):
                    lease.claim(root, 's2', 'codex', 'CON-2 second', state=state_of(s1=owner_state))
            self.assertEqual(path.read_text().count('Lease: s1'), 1)

    def test_dead_owner_is_replaced_and_own_lease_is_refreshed_not_duplicated(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'codex', 'CON-2 second', state=state_of(s1=lease.DEAD))
            text = path.read_text()
            self.assertNotIn('Lease: s1', text)
            self.assertEqual(text.count('Lease: s2'), 1)
            lease.claim(root, 's2', 'codex', 'CON-2 second', hours=8)
            self.assertEqual(path.read_text().count('Lease: s2'), 1)

    def test_a_past_expected_time_does_not_release_a_live_lease(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second', now=datetime(2020, 1, 1, tzinfo=timezone.utc))
            self.assertEqual(lease.reap(root, state=state_of(s1=lease.LIVE)), [])
            self.assertEqual(lease.reap(root, state=state_of(s1=lease.UNKNOWN)), [])
            self.assertIn('Lease: s1', path.read_text())

    def test_reap_removes_only_dead_owners(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'claude', 'CON-3 third')
            gone = lease.reap(root, state=state_of(s1=lease.DEAD, s2=lease.LIVE))
            self.assertEqual([session for _, session in gone], ['s1'])
            text = path.read_text()
            self.assertNotIn('Lease: s1', text)
            self.assertIn('Lease: s2', text)
            self.assertIn('- [ ] CON-2 second item', text)

    def test_release_drops_one_sessions_leases_and_keeps_everything_else(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'claude', 'CON-3 third')
            self.assertEqual(lease.release(root, 's1'), 1)
            self.assertEqual(lease.release(root, 's1'), 0)
            text = path.read_text()
            self.assertNotIn('Lease: s1', text)
            self.assertIn('Lease: s2', text)
            self.assertIn('<!-- agent-work:s9 -->', text)

    def test_release_and_reap_without_a_handoff_file_do_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '.git').mkdir()
            self.assertEqual(lease.release(root, 's1'), 0)
            self.assertEqual(lease.reap(root), [])

    def test_leases_do_not_count_as_extra_open_items_for_punch_in(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            punchin.punch_in(root, 'CON-2', 's1', 'sonnet', 'claude')
            self.assertEqual(path.read_text().count('Lease: s1'), 1)

    def test_symlinked_handoff_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            elsewhere = root / 'elsewhere.md'
            elsewhere.write_text(FILE)
            path.unlink()
            path.symlink_to(elsewhere)
            with self.assertRaises(ValueError):
                lease.claim(root, 's1', 'claude', 'CON-2 second')


class SessionStateTests(unittest.TestCase):
    def record(self, directory, session, pid):
        Path(directory, f'{pid}.json').write_text(json.dumps({'sessionId': session, 'pid': pid}))

    def test_claude_session_with_a_live_pid_is_live_and_without_a_record_is_dead(self):
        with tempfile.TemporaryDirectory() as temp:
            self.record(temp, 'alive', os.getpid())
            self.assertEqual(lease.session_state('alive', HOST, 'claude', temp, ps_output=''), lease.LIVE)
            self.assertEqual(lease.session_state('gone', HOST, 'claude', temp, ps_output=''), lease.DEAD)

    def test_stale_record_with_a_dead_pid_is_dead(self):
        with tempfile.TemporaryDirectory() as temp:
            self.record(temp, 'stale', 2 ** 22 + 12345)  # above any real pid
            self.assertEqual(lease.session_state('stale', HOST, 'claude', temp, ps_output=''), lease.DEAD)

    def test_other_hosts_and_other_providers_are_unknown_unless_ps_shows_the_id(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(lease.session_state('s', 'elsewhere', 'claude', temp, ps_output=''), lease.UNKNOWN)
            self.assertEqual(lease.session_state('s', HOST, 'codex', temp, ps_output=''), lease.UNKNOWN)
            self.assertEqual(lease.session_state('s', HOST, 'codex', temp, ps_output='codex resume s'), lease.LIVE)


if __name__ == '__main__':
    unittest.main()

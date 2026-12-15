"""Leases move .in-progress items between open.md and claimed.md; the expected time never expires one."""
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
"""
OWNERS = """# Owners

<!-- agent-work:s9 -->
- [ ] Ticket: CON-2 | Session: s9 | Provider: codex | Model: x
<!-- /agent-work:s9 -->
"""


def fixture(temp, text=FILE):
    root = Path(temp)
    (root / '.git').mkdir()
    (root / '.in-progress').mkdir()
    path = root / '.in-progress' / 'open.md'
    path.write_text(text)
    (root / '.in-progress' / 'owners.md').write_text(OWNERS)
    return root, path


def claimed(root):
    path = root / '.in-progress' / 'claimed.md'
    return path.read_text() if path.exists() else ''


def everything(root):
    return '\n'.join(p.read_text() for p in sorted((root / '.in-progress').glob('*.md')))


def state_of(**by_session):
    return lambda session, host, provider: by_session.get(session, lease.UNKNOWN)


class LeaseTests(unittest.TestCase):
    def test_claim_adds_sub_bullet_under_its_item_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
            lease.claim(root, 's1', 'claude', 'CON-2 second', hours=3, now=now)
            self.assertNotIn('CON-2 second', path.read_text())
            self.assertEqual(claimed(root), '# Claimed\n\n## In flight\n- [ ] CON-2 second item\n'
                             f'  - Lease: s1 | claude | {HOST} | expected 2026-12-07T15:00Z\n')

    def test_claim_lands_after_existing_sub_bullets(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-1 first item\n  - detail')
            lines = claimed(root).split('\n')
            at = lines.index('  - detail line')
            self.assertTrue(lines[at + 1].startswith('  - Lease: s1'))

    def test_ambiguous_or_missing_match_is_an_error_and_agent_work_blocks_are_not_items(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            before = everything(root)
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'CON-1 first item')  # item 1 and item 3
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'Session: s9')  # registration block, not an item
            with self.assertRaises(LookupError):
                lease.claim(root, 's1', 'claude', 'no such text')
            self.assertEqual(everything(root), before)

    def test_live_or_unverifiable_owner_blocks_a_second_claim(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            for owner_state in (lease.LIVE, lease.UNKNOWN):
                with self.assertRaises(PermissionError):
                    lease.claim(root, 's2', 'codex', 'CON-2 second', state=state_of(s1=owner_state))
            self.assertEqual(claimed(root).count('Lease: s1'), 1)

    def test_dead_owner_is_replaced_and_own_lease_is_refreshed_not_duplicated(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'codex', 'CON-2 second', state=state_of(s1=lease.DEAD))
            text = claimed(root)
            self.assertNotIn('Lease: s1', text)
            self.assertEqual(text.count('Lease: s2'), 1)
            lease.claim(root, 's2', 'codex', 'CON-2 second', hours=8)
            self.assertEqual(claimed(root).count('Lease: s2'), 1)

    def test_a_past_expected_time_does_not_release_a_live_lease(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second', now=datetime(2020, 1, 1, tzinfo=timezone.utc))
            self.assertEqual(lease.reap(root, state=state_of(s1=lease.LIVE)), [])
            self.assertEqual(lease.reap(root, state=state_of(s1=lease.UNKNOWN)), [])
            self.assertIn('Lease: s1', claimed(root))

    def test_reap_removes_only_dead_owners(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'claude', 'CON-3 third')
            gone = lease.reap(root, state=state_of(s1=lease.DEAD, s2=lease.LIVE))
            self.assertEqual([session for _, session in gone], ['s1'])
            self.assertNotIn('Lease: s1', everything(root))
            self.assertIn('Lease: s2', claimed(root))
            self.assertIn('## In flight\n- [ ] CON-1 first item\n  - detail line\n- [ ] CON-2 second item',
                          path.read_text())  # back under its heading in open.md
            self.assertIn('agent-work:s9', everything(root))  # unknown owner keeps its punch-in

    def test_reap_drops_dead_punch_ins(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            gone = lease.reap(root, state=state_of(s9=lease.DEAD))
            self.assertEqual(gone, [('punch-in s9', 's9')])
            self.assertFalse((root / '.in-progress' / 'owners.md').exists())

    def test_release_drops_one_sessions_leases_and_keeps_everything_else(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's2', 'claude', 'CON-3 third')
            self.assertEqual(lease.release(root, 's1'), 1)
            self.assertEqual(lease.release(root, 's1'), 0)
            self.assertNotIn('Lease: s1', everything(root))
            self.assertIn('- [ ] CON-2 second item', path.read_text())
            self.assertIn('Lease: s2', claimed(root))
            self.assertIn('<!-- agent-work:s9 -->', everything(root))

    def test_finish_deletes_own_claimed_item_and_release_returns_the_rest(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            lease.claim(root, 's1', 'claude', 'CON-2 second')
            lease.claim(root, 's1', 'claude', 'CON-3 third')
            with self.assertRaises(PermissionError):
                lease.finish(root, 's2', 'CON-2 second')
            with self.assertRaises(LookupError):
                lease.finish(root, 's1', 'detail line')  # CON-1 is open, not claimed
            self.assertEqual(lease.finish(root, 's1', 'CON-2 second'), '- [ ] CON-2 second item')
            self.assertEqual(lease.release(root, 's1'), 1)
            self.assertNotIn('CON-2 second', everything(root))
            self.assertIn('- [ ] CON-3 third', path.read_text())
            self.assertFalse((root / '.in-progress' / 'claimed.md').exists())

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
            self.assertEqual(everything(root).count('Lease: s1'), 1)

    def test_symlinked_handoff_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root, path = fixture(temp)
            elsewhere = root / 'elsewhere.md'
            elsewhere.write_text(FILE)
            path.unlink()
            path.symlink_to(elsewhere)
            with self.assertRaises(ValueError):
                lease.claim(root, 's1', 'claude', 'CON-2 second')


class TakeoverTests(unittest.TestCase):
    def test_from_moves_a_live_lease_to_the_successor_and_without_it_the_claim_is_held(self):
        with tempfile.TemporaryDirectory() as temp:
            root, _ = fixture(temp)
            lease.claim(root, 'pred', 'claude', 'CON-2 second')
            live = state_of(pred=lease.LIVE)
            with self.assertRaises(PermissionError):
                lease.claim(root, 'succ', 'claude', 'CON-2 second', state=live)
            with self.assertRaises(PermissionError):
                lease.claim(root, 'succ', 'claude', 'CON-2 second', state=live, takeover_from='someone-else')
            lease.claim(root, 'succ', 'claude', 'CON-2 second', state=live, takeover_from='pred')
            self.assertIn('Lease: succ |', claimed(root))
            self.assertNotIn('Lease: pred |', claimed(root))

    def test_session_names_resolve_to_one_live_id(self):
        sessions = [{'sessionId': 'id-1', 'name': 'layout'}, {'sessionId': 'id-2', 'name': 'twin'},
                    {'sessionId': 'id-3', 'name': 'twin'}]
        self.assertEqual(lease.inprogress.resolve_session('layout', sessions), 'id-1')
        self.assertEqual(lease.inprogress.resolve_session('id-2', sessions), 'id-2')
        self.assertEqual(lease.inprogress.resolve_session('not-running', sessions), 'not-running')
        with self.assertRaises(LookupError):
            lease.inprogress.resolve_session('twin', sessions)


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

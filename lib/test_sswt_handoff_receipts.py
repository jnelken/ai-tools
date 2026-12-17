import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sswt_handoff_receipts as H


WS = 'workspace'
TERM = 'terminal'
HOST = 'host'
KEY = (WS, TERM)
ROW = dict(status='verified', sourceClaudeSessionId='source',
           codexSessionId='01a284d1-2dcb-7fa0-9d1d-10a4571a3155',
           workspace=WS, terminal=TERM, hostId=HOST, paneId=None, brief='/private/brief.md')
SNAPSHOT = dict(snapshot=dict(workspaces=[dict(id=WS, terminals=[dict(id=TERM, agent=dict(id='codex'))])]))


class ReceiptsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.receipt_dir = self.home / '.claude' / 'handoffs' / 'codex'
        self.receipt_dir.mkdir(parents=True)
        self.receipt = self.receipt_dir / 'source.launch.json'
        self.receipt.write_text(json.dumps(ROW))
        state = patch.object(H, '_remote_cache', {})
        state.start()
        self.addCleanup(state.stop)
        env = patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.home / '.claude')})
        env.start()
        self.addCleanup(env.stop)

    def test_only_verified_live_exact_identity_is_read(self):
        self.assertEqual(H.local_records(self.home, {KEY}, HOST), {KEY: H.safe_receipt(ROW)})
        self.assertNotIn('brief', H.local_records(self.home, {KEY})[KEY])
        self.assertEqual(H.local_records(self.home, {('wrong-workspace', TERM)}, HOST), {})
        self.assertEqual(H.local_records(self.home, {KEY}, 'wrong-host'), {})
        for patch_row in (dict(status='unverified'), dict(codexSessionId=None), dict(paneId='../wrong')):
            self.receipt.write_text(json.dumps(dict(ROW, **patch_row)))
            self.assertEqual(H.local_records(self.home, {KEY}, HOST), {})

    def test_conflicting_receipts_are_not_used(self):
        (self.receipt_dir / 'other-source.launch.json').write_text(
            json.dumps(dict(ROW, sourceClaudeSessionId='other-source')))
        self.assertEqual(H.local_records(self.home, {KEY}, HOST), {})

    def test_remote_reads_only_sanitized_receipt_and_always_closes_reader(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            H.export('nonce', [f'{WS}:{TERM}'])
        frame = output.getvalue().strip()
        screen = "\n".join(frame[i:i + 80] for i in range(0, len(frame), 80))
        calls = []

        def pjson(*args, **_options):
            calls.append(args[:2])
            if args[1] == 'create':
                self.assertIn('--command', args)
                self.assertNotIn(ROW['brief'], args[-1])
                return dict(terminalId='helper')
            if args[1] == 'read':
                return dict(text=screen)
            return {}

        host = SimpleNamespace(id=HOST)
        with patch.object(H.secrets, 'token_hex', return_value='nonce'), patch.object(H.time, 'sleep'):
            self.assertEqual(H.fetch_peer(host, pjson, {KEY}), {KEY: H.safe_receipt(ROW)})
            screen = screen.replace(':END', 'S:END')
            with self.assertRaises(ValueError):
                H.fetch_peer(host, pjson, {KEY})
        self.assertEqual(calls, [('terminals', action) for action in
                                 ('create', 'read', 'close', 'create', 'read', 'close')])

    def test_missing_receipt_is_retried_then_positive_result_is_cached(self):
        host = SimpleNamespace(id=HOST, local=False, name='jake2', online=True)
        with patch.object(H.time, 'monotonic', return_value=1000) as time, patch.object(
                H, 'fetch_peer', side_effect=[{}, {KEY: H.safe_receipt(ROW)}]) as fetch:
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            time.return_value += H.RETRY_SECONDS - 1
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            self.assertEqual(fetch.call_count, 1)
            time.return_value += 1
            self.assertIn(KEY, H.collect(host, SNAPSHOT, None, self.home))
            time.return_value += H.RETRY_SECONDS
            self.assertIn(KEY, H.collect(host, SNAPSHOT, None, self.home))
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(H.collect(host, {}, None, self.home), {})

    def test_remote_failures_are_quiet_and_delay_retry(self):
        host = SimpleNamespace(id=HOST, local=False, name='jake2', online=True)
        with patch.object(H.time, 'monotonic', return_value=1000) as time, patch.object(
                H, 'fetch_peer', side_effect=RuntimeError('host error')) as fetch:
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            self.assertEqual(fetch.call_count, 1)
            time.return_value += H.RETRY_SECONDS
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            time.return_value += H.RETRY_SECONDS
            self.assertEqual(H.collect(host, SNAPSHOT, None, self.home), {})
            self.assertEqual(fetch.call_count, 2)


if __name__ == '__main__':
    unittest.main()

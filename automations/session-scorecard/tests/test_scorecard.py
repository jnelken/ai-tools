import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scorecard as sc
import delivery


class ScorecardTest(unittest.TestCase):
    def test_clip_union(self):
        _, start, end = sc.collect.bounds('2026-03-09')
        self.assertEqual((end.timestamp() - start.timestamp()) / 3600, 167)
        def event(offset, duration, status='not-afk'):
            return dict(timestamp=(start + sc.collect.timedelta(seconds=offset)).isoformat(),
                        duration=duration, data=dict(status=status))
        events = [event(0, 60), event(-20, 50), event(60, 120, 'afk'), event(604770, 300)]
        self.assertEqual(delivery.active_minutes(events, start, end), 1.5)

    def test_outcomes(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'audit.json'
            self.assertEqual(sc.outcomes(path)[0], '—')
            ledger = {'a': dict(verified=True, minutes=2, corrected=False),
                      'b': dict(verified=False, corrected=True)}
            path.write_text(json.dumps(ledger))
            self.assertEqual(sc.outcomes(path)[0], '1/2 (50%)')
            self.assertIn('—', sc.outcomes(path)[-1])
            ledger['b']['minutes'] = 3
            path.write_text(json.dumps(ledger))
            self.assertIn('0.200', sc.outcomes(path)[-1])
            ledger['b']['unassisted'] = True
            path.write_text(json.dumps(ledger))
            with self.assertRaises(ValueError):
                sc.outcomes(path)

    def test_redaction_and_delay(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'private.jsonl'
            records = [dict(type='assistant', timestamp='2026-12-10T02:00:00Z',
                            message=dict(content='❖ Decisions private')),
                       dict(type='user', turnOrigin='human', timestamp='2026-12-10T02:02:00Z',
                            message=dict(content='done?'))]
            path.write_text(''.join(json.dumps(row)+'\n' for row in records))
            with patch.object(sc.collect, 'transcript_paths', return_value=[('claude', path)]):
                data = sc.scan('2026-12-14')
            self.assertEqual(data[3], [1, 1, 1, 2, 1, 0])
            result = sc.render(data, None, Path(root), [[None]*4]*2)
            self.assertNotIn('private', result)
            self.assertIn('partial', result)

    @patch('scorecard.time.sleep')
    @patch('scorecard.subprocess.check_output')
    def test_peer(self, run, sleep):
        data = ['2026-12-14', 0] + [[0]*6]*4
        for end in ('2026-12-14', '2026-12-07'):
            run.side_effect = ['{"terminalId":"temporary"}',
                               json.dumps(dict(text='SCORE1=\n'+json.dumps(data)+'=END')), '']
            if end == data[0]:
                self.assertEqual(sc.remote('host', 'workspace', end), data)
            else:
                with self.assertRaises(ValueError):
                    sc.remote('host', 'workspace', end)
            self.assertIn('close', run.call_args.args[0])

    def test_matching_dates(self):
        _, start, end = sc.collect.bounds('2026-12-14')
        with patch.object(delivery, 'activity', return_value=(start + sc.collect.timedelta(days=3), 120)), \
                patch.object(delivery, 'merges', side_effect=[50, 12]):
            values = delivery.delivery(start, end)
        self.assertEqual(values, [50, '2026-12-10', 120, 12])
        self.assertIn('6.00', '\n'.join(delivery.table([values]*2)))

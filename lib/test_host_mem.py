import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import host_mem as mem


class HostMemoryTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, {'HOME': home.name}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def test_mac_sample_and_pressure(self):
        reading = mem.parse_sample(
            'System-wide memory free percentage: 32%\nhw.memsize: 19327352832\n'
            'kern.memorystatus_vm_pressure_level: 2\nvm.swapusage: total = 10.00M  used = 9.25M\n')
        self.assertEqual(reading['used_pct'], 68)
        self.assertAlmostEqual(reading['free_gb'], 5.76)
        self.assertEqual(reading['swap_used'], '9.25M')
        self.assertTrue(mem.local_hot(reading))
        self.assertTrue(mem.local_hot(mem.parse_sample('kern.memorystatus_vm_pressure_level: 4')))
        self.assertFalse(mem.local_hot(mem.parse_sample('')))

    def test_hysteresis_and_slots_persist_across_probes(self):
        for used, verdict, slots in ((40, 'ok', 2), (90, 'hot', 0), (80, 'hot', 0),
                                     (79, 'ok', 0), (40, 'ok', 2)):
            with patch.dict(os.environ, {'HOST_MEM_FAKE_USED': str(used)}):
                result = mem.check('jake2')
            self.assertEqual((result['verdict'], result['slots']), (verdict, slots))
            self.assertEqual(json.loads(mem.state_path('jake2').read_text()), result)

    def test_unknown_does_not_clear_previous_hold(self):
        with patch.dict(os.environ, {'HOST_MEM_FAKE_USED': '93'}):
            mem.check('jake2')
        with patch.object(mem, 'remote_sample', side_effect=OSError('offline')):
            unknown = mem.check('jake2')
        self.assertEqual(unknown['verdict'], 'unknown')
        self.assertTrue(unknown['held'])
        with patch.dict(os.environ, {'HOST_MEM_FAKE_USED': '89'}):
            self.assertTrue(mem.check('jake2')['held'])

    def test_wait_uses_new_reading(self):
        fake = Path.home() / 'fake'
        fake.write_text('93')
        with patch.dict(os.environ, {'HOST_MEM_FAKE_USED': f'@{fake}'}):
            with patch.object(mem, 'print_sample'), patch.object(mem.time, 'sleep', side_effect=lambda _: fake.write_text('79')):
                self.assertEqual(mem.wait('jake2', 80, 1, 5), 0)
        self.assertEqual(mem.read_state('jake2')['used_pct'], 79)

    def test_wait_times_out_on_unknown(self):
        with (patch.object(mem, 'check', return_value={'verdict': 'unknown'}),
              patch.object(mem, 'print_sample'),
              patch.object(mem.time, 'monotonic', side_effect=[0, 0, 1, 2]),
              patch.object(mem.time, 'sleep')):
            self.assertEqual(mem.wait('jake2', 80, 2, 2), 3)

    def test_attached_probe_closes_the_pane(self):
        screen = {'text': f'{mem.START}\nSystem-wide memory free percentage: 50%\n'
                          f'hw.memsize: {18 * mem.GIB}\n{mem.END}'}
        with patch.object(mem, 'cli', side_effect=[
                [{'id': 'workspace'}], {'paneId': 'pane', 'terminalId': 'terminal'}, screen, {}]) as cli:
            self.assertEqual(mem.remote_sample()['free_gb'], 9)
        self.assertEqual(cli.call_args.args[:2], ('panes', 'close'))
        self.assertEqual(cli.call_args.args[-2:], ('--pane', 'pane'))

    def test_headless_probe_disposes_terminal_even_if_read_fails(self):
        with patch.object(mem, 'cli', side_effect=[
                [{'id': 'workspace'}], OSError('no pane layout'), {'terminalId': 'terminal'},
                OSError('read failed'), {}]) as cli:
            with self.assertRaisesRegex(OSError, 'read failed'):
                mem.remote_sample()
        self.assertEqual(cli.call_args.args[:2], ('terminals', 'close'))
        self.assertEqual(cli.call_args.args[-2:], ('--terminal', 'terminal'))

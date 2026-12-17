import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('weekly_guard_hook', ROOT / 'hooks/claude-weekly-guard.py')
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class GuardTests(unittest.TestCase):
    def setUp(self):
        config = tempfile.TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.config = Path(config.name)
        self.env = {'CLAUDE_CONFIG_DIR': config.name}
        self.check = Mock(return_value={
            'state': 'over', 'used_percentage': 89, 'reset_epoch': 1800000000, 'identity': 'account-one',
        })

    def event(self, event, **kwargs):
        payload = {'hook_event_name': event, 'session_id': 'source-session', **kwargs}
        return guard.handle(payload, self.env, quota_check=self.check, is_interactive=lambda _: True)

    def test_startup_advises_but_never_escalates(self):
        self.assertIn('89%', self.event('SessionStart')['systemMessage'])
        self.assertIsNone(self.event('SessionStart', source='compact'))
        self.check.assert_called_once_with(refresh=True, env=self.env)

    def test_tool_can_notice_new_cached_usage_and_dedupes(self):
        self.check.return_value['state'] = 'ok'
        self.assertIsNone(self.event('UserPromptSubmit', prompt='Implement the parser.'))
        self.check.assert_called_once_with(refresh=True, env=self.env)
        self.check.return_value['state'] = 'over'
        result = self.event('PostToolUse')
        self.assertIn('--codex', result['hookSpecificOutput']['additionalContext'])
        self.assertIsNone(self.event('PostToolUse'))
        self.check.assert_called_with(refresh=True, env=self.env)

    def test_prompt_injects_context_once_per_turn_and_window(self):
        first = self.event('UserPromptSubmit', prompt='Implement the parser.')
        self.assertEqual(first['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        self.assertIsNone(self.event('PostToolUse'))
        self.assertIsNone(self.event('UserPromptSubmit', prompt='Implement the parser.'))
        self.assertIsNotNone(self.event('UserPromptSubmit', prompt='Add validation.'))

    def test_one_stop_continuation_per_session_account_and_reset(self):
        self.event('UserPromptSubmit', prompt='Implement the parser.')
        stop = {'last_assistant_message': 'I still need to run the regression tests.'}
        self.assertEqual(self.event('Stop', **stop)['decision'], 'block')
        self.check.assert_called_with(refresh=True, env=self.env)
        self.assertIsNone(self.event('Stop', **stop))
        self.check.reset_mock()
        self.assertIsNone(self.event('Stop', stop_hook_active=True, **stop))
        self.check.assert_not_called()
        self.check.return_value['reset_epoch'] += 1000
        self.assertIsNotNone(self.event('Stop', **stop))
        self.check.return_value['identity'] = 'account-two'
        self.assertIsNotNone(self.event('Stop', **stop))
        self.check.return_value['identity'] = 'account-one'
        self.assertIsNone(self.event('Stop', **stop))
        self.assertIsNone(self.event('Stop', session_id='another-session', **stop))

    def test_completed_empty_opt_out_and_approval_only_are_quiet(self):
        for prompt in ('', 'done?', '/handoff --cloud', 'Do not spawn any agents.', 'Keep working in Claude',
                       'Do not commit, push, deploy, or spawn agents.'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(self.event('UserPromptSubmit', prompt=prompt))
                self.assertIsNone(self.event('PostToolUse'))
                self.assertIsNone(self.event('Stop', last_assistant_message='I still need to finish.'))
        self.event('UserPromptSubmit', prompt='Implement the parser.')
        for message in ('All work is complete.', 'I still need to run tests.\n🏁 Complete',
                        'I still need to run tests. Waiting for Jake.',
                        'I still need to run tests.\n🙏 Approval required', ''):
            self.assertIsNone(self.event('Stop', last_assistant_message=message))
        self.assertIsNone(self.event('Stop', last_assistant_message='I still need to run tests.',
                                     background_tasks=[{'status': 'running'}]))

    def test_state_ineligible_unknown_plan_and_missing_identity(self):
        for state in ('ineligible', 'unknown'):
            self.check.return_value['state'] = state
            self.assertIsNone(self.event('SessionStart'))
            self.assertIsNone(self.event('UserPromptSubmit', prompt='Implement the parser.'))
            state_exists = (self.config / 'state/weekly-guard/source-session.json').exists()
            self.assertEqual(state_exists, state == 'unknown')
        self.check.return_value['state'] = 'over'
        self.assertIsNone(self.event('UserPromptSubmit', prompt='Plan the fix.', permission_mode='plan'))
        self.check.return_value['identity'] = None
        self.assertIsNone(self.event('PostToolUse'))

    def test_possible_launch_prevents_quota_hook_retries(self):
        receipt = self.config / 'handoffs/codex/source-session.launch.json'
        receipt.parent.mkdir(parents=True)
        receipt.write_text('{"status":"unverified"}')
        self.assertIsNone(self.event('UserPromptSubmit', prompt='Continue fixing the parser.'))
        self.check.assert_not_called()

    def test_runtime_api_key_cloud_no_tty_and_print_are_excluded(self):
        for env in ({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'},
                    {'CLAUDE_CODE_ENTRYPOINT': 'cli', 'ANTHROPIC_API_KEY': 'test'},
                    {'CLAUDE_CODE_ENTRYPOINT': 'cli', 'AGENT_PROFILE': 'runtime/text'},
                    {'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_CODE_REMOTE': 'true'}):
            with patch.object(guard.subprocess, 'run') as run:
                self.assertFalse(guard.interactive(env))
                run.assert_not_called()
        for process, expected in (('42 ttys01 claude', True), ('42 ?? claude', False),
                                  ('42 ttys01 claude -p', False), ('42 pts/0 claude --print', False),
                                  ('42 pts/0 claude --input-format=stream-json', False)):
            with patch.object(guard.subprocess, 'run', return_value=Mock(stdout=process)):
                self.assertEqual(expected, guard.interactive({'CLAUDE_CODE_ENTRYPOINT': 'cli'}))


@unittest.skipUnless(shutil.which('jq'), 'installer wiring uses jq')
class InstallerWiringTests(unittest.TestCase):
    def test_only_work_hosts_register_each_hook_and_preserve_settings(self):
        installer = (ROOT / 'install.sh').read_text()
        wiring = installer[installer.index('wire_claude_weekly_guard_hooks() {'):
                           installer.index('# Shared admission gate')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'lib').mkdir()
            (root / 'hooks').mkdir()
            (root / 'hooks/claude-weekly-guard.py').touch()
            (root / 'lib/claude_quota.py').write_text(
                'import os\ndef work_machine():\n    return os.environ["TEST_WORK_MACHINE"] == "yes"\n'
            )
            settings = root / 'settings.json'
            other = {'hooks': [{'type': 'command', 'command': 'existing'}]}
            initial = {'hooks': {'PostToolUse': [other]}, 'permissions': {'allow': ['Read']}}
            settings.write_text(json.dumps(initial))
            script = (
                'settings_target() { printf "%s\\n" "$SETTINGS"; }\n'
                'backup_settings_once() { :; }\n' + wiring + '\nwire_claude_weekly_guard_hooks'
            )
            for host in ('no', 'yes', 'yes'):
                env = dict(os.environ, SRC_ROOT=temp, CLAUDE_DIR=temp, SETTINGS=str(settings), TEST_WORK_MACHINE=host)
                subprocess.run(['bash', '-c', script], env=env, check=True, capture_output=True, text=True)
                parsed = json.loads(settings.read_text())
                if host == 'no':
                    self.assertEqual(parsed, initial)
                    continue
                for event in guard.EVENTS:
                    registrations = [hook for entry in parsed['hooks'][event] for hook in entry['hooks']
                                     if 'claude-weekly-guard.py' in hook['command']]
                    self.assertEqual(len(registrations), 1, event)
                self.assertEqual(parsed['hooks']['PostToolUse'][0], other)
                self.assertEqual(parsed['permissions'], initial['permissions'])


if __name__ == '__main__':
    unittest.main()

import argparse
import importlib.util
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'launch-codex.py'
SPEC = importlib.util.spec_from_file_location('launch_codex', SCRIPT)
launch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launch)

SAFE_PRESET = {'id': 'safe-preset-id', 'presetId': 'codex', 'command': 'codex', 'env': {},
               'promptTransport': 'argv', 'promptArgs': ['--'],
               'args': ['--sandbox', 'workspace-write', '--ask-for-approval', 'on-request']}
BYPASS = {**SAFE_PRESET, 'id': 'unsafe-preset-id', 'args': ['--dangerously-bypass-approvals-and-sandbox']}


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.brief = self.base / 'brief.txt'
        self.brief.write_text('Preserve the branch and the pending release approval.\n\n'
                              '## First useful actions\n- Continue implementing the parser.\n')
        self.options = argparse.Namespace(brief=self.brief, session='source', brief_only=False,
                                          planned_model='', current_model='', router_tier='worker')
        self.workspace = {'id': 'workspace', 'worktreePath': str(self.base), 'name': 'next task',
                          'branch': 'work-branch', 'url': 'superset://v2-workspace/workspace',
                          'webUrl': 'https://app.paradev.com/workspaces/workspace'}
        self.parent = {'workspaceId': 'workspace', 'terminalId': 'parent', 'exited': False}

    def test_model_priority_and_default_screener_effort(self):
        resolver = Mock(side_effect=lambda args, **_: 'gpt-6-' + args[1].rsplit('-', 1)[1] + '\n')
        with patch.object(launch, 'command', resolver):
            for planned, current, router, expected in (
                ('opus', 'sonnet', 'screener', ('gpt-6-sol', ['--effort', 'high'])),
                ('', 'claude-sonnet-5', 'director', ('gpt-6-terra', ['--effort', 'high'])),
                ('', 'claude-haiku-4-5', 'worker', ('gpt-6-luna', [])),
                ('', 'claude-fable-5', 'director', ('gpt-6-sol', ['--effort', 'high'])),
                ('', 'Fable', 'screener', ('gpt-6-luna', [])),
            ):
                with self.subTest(planned=planned, current=current, router=router):
                    self.options.planned_model = planned
                    self.options.current_model = current
                    self.options.router_tier = router
                    self.assertEqual(launch.resolve_model(self.options), expected)
        with patch.object(launch, 'command', return_value='gpt-latest-luna'):
            with self.assertRaises(launch.HandoffError):
                launch.resolve_model(self.options)

    def test_workspace_and_source_terminal_match_exactly(self):
        env = {'SUPERSET_WORKSPACE_ID': 'workspace', 'PARADEV_WORKSPACE_ID': 'workspace',
               'SUPERSET_TERMINAL_ID': 'parent', 'SUPERSET_WORKSPACE_PATH': str(self.base)}
        with (patch.dict(os.environ, env, clear=True),
              patch.object(Path, 'cwd', return_value=self.base),
              patch.object(launch, 'command', side_effect=lambda args: str(self.base) if
                           args[1] == 'rev-parse' else 'work-branch'),
              patch.object(launch, 'local_cli', return_value=self.workspace),
              patch.object(launch, 'live_terminal', return_value=self.parent)):
            self.assertEqual(launch.verified_workspace('superset'), (self.workspace, 'parent'))
            for field, mismatch in (('worktreePath', str(self.base.parent)), ('id', 'other'), ('branch', 'other')):
                with patch.dict(self.workspace, {field: mismatch}), self.assertRaises(launch.HandoffError):
                    launch.verified_workspace('superset')
            with patch.dict(os.environ, {'PARADEV_WORKSPACE_ID': 'other'}), self.assertRaises(launch.HandoffError):
                launch.verified_workspace('superset')
            with patch.object(launch, 'live_terminal', return_value=None), self.assertRaises(launch.HandoffError):
                launch.verified_workspace('superset')

    def test_preset_uses_exact_safe_instance(self):
        with patch.object(launch, 'local_cli', return_value=[SAFE_PRESET, BYPASS]):
            self.assertEqual(launch.select_preset('superset'), SAFE_PRESET['id'])
        for presets in ([BYPASS], [SAFE_PRESET, SAFE_PRESET],
                        [{**SAFE_PRESET, 'env': {'OVERRIDE': 'yes'}}],
                        [{**SAFE_PRESET, 'args': ['--sandbox', 'danger-full-access',
                                                  '--ask-for-approval', 'never']}]):
            with patch.object(launch, 'local_cli', return_value=presets), self.assertRaises(launch.HandoffError):
                launch.select_preset('superset')

    def test_durable_brief_without_workspace_or_eligible_preset(self):
        with patch.object(launch.shutil, 'which', return_value=None):
            saved = launch.handoff(self.options, self.base)
        self.assertEqual(saved['status'], 'brief_saved')
        path = Path(saved['brief'])
        self.assertEqual(path.read_text(), self.brief.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertFalse((path.parent / 'source.launch.json').exists())
        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(self.workspace, 'parent')),
              patch.object(launch, 'local_cli', return_value=[BYPASS]) as cli):
            saved = launch.handoff(self.options, self.base)
        self.assertEqual(saved['status'], 'brief_saved')
        cli.assert_called_once_with('superset', 'agents', 'list')
        self.options.brief_only = True
        with patch.object(launch.shutil, 'which') as which:
            self.assertEqual(launch.handoff(self.options, self.base)['status'], 'brief_saved')
            which.assert_not_called()

    def test_empty_or_inactive_brief_cannot_launch(self):
        for text in ('', 'All work is finished.', '## First useful actions\n'):
            self.brief.write_text(text)
            with patch.object(launch.shutil, 'which') as which, self.assertRaises(launch.HandoffError):
                launch.handoff(self.options, self.base)
            which.assert_not_called()

    def test_verified_launch_requires_safe_instance_explicit_model_and_acceptance(self):
        child = {'terminalId': 'child', 'title': 'Codex'}
        command = Mock(return_value={'kind': 'terminal', 'sessionId': 'child'})
        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(self.workspace, 'parent')),
              patch.object(launch, 'select_preset', return_value='safe-preset-id'),
              patch.object(launch, 'resolve_model', return_value=('gpt-6.2-terra', ['--effort', 'high'])),
              patch.object(launch, 'local_cli', command),
              patch.object(launch, 'verify', return_value=child) as verify):
            result = launch.handoff(self.options, self.base)
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['terminal'], 'child')
        args = command.call_args.args
        self.assertEqual(args[:11], ('superset', 'agents', 'create', '--workspace', 'workspace',
                                     '--agent', 'safe-preset-id', '--model', 'gpt-6.2-terra', '--effort', 'high'))
        self.assertIn(self.brief.read_text(), args[-1])
        nonce = verify.call_args.args[-1]
        self.assertNotIn(nonce, args[-1])
        self.assertEqual(json.loads(Path(result['receipt']).read_text())['status'], 'verified')

    def test_timeout_or_bad_create_response_never_launches_twice(self):
        cli = Mock(side_effect=launch.HandoffError('create timed out'))
        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(self.workspace, 'parent')),
              patch.object(launch, 'select_preset', return_value='safe-preset-id'),
              patch.object(launch, 'resolve_model', return_value=('gpt-6-terra', [])),
              patch.object(launch, 'local_cli', cli),
              patch.object(launch, 'verify') as verify):
            first = launch.handoff(self.options, self.base)
            second = launch.handoff(self.options, self.base)
        self.assertEqual(first['status'], 'unverified')
        self.assertEqual(second['status'], 'unverified')
        self.assertTrue(Path(first['brief']).exists())
        self.assertTrue(Path(first['receipt']).exists())
        verify.assert_not_called()
        cli.assert_called_once()

    def test_verification_requires_live_codex_transcript_ack_and_model_status_line(self):
        terminal = {'terminalId': 'child', 'exited': False}
        for live, harness, speaker, footer, expected in (
            (terminal, 'codex', 'Assistant', ' GPT-6.2-Terra high · branch', terminal),
            (None, 'codex', 'Assistant', ' GPT-6.2-Terra high · branch', None),
            (terminal, 'claude', 'Assistant', ' GPT-6.2-Terra high · branch', None),
            (terminal, 'codex', 'User', ' GPT-6.2-Terra high · branch', None),
            (terminal, 'codex', 'Assistant', ' GPT-6.2-Sol high · branch', None),
            (terminal, 'codex', 'Assistant', ' GPT-6.2-Terra medium · branch', None),
            (terminal, 'codex', 'Assistant', 'launching GPT-6.2-Terra high · branch', None),
        ):
            screen = {'terminalId': 'child', 'text': footer}
            transcript = {'harness': harness, 'text': f'{speaker}: Handoff accepted nonce\n'}
            with (patch.object(launch, 'live_terminal', return_value=live),
                  patch.object(launch, 'local_cli', side_effect=[screen, transcript]),
                  patch.object(launch.time, 'monotonic', side_effect=[0, 1, launch.VERIFY_SECONDS]),
                  patch.object(launch.time, 'sleep')):
                result = launch.verify('superset', 'workspace', 'child', 'gpt-6.2-terra',
                                       ['--effort', 'high'], 'nonce')
            self.assertEqual(result, expected)


if __name__ == '__main__':
    unittest.main()

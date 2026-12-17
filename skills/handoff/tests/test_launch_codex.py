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
CODEX_ID = '01a28491-8519-7202-af51-5a71b6767923'
OTHER_CODEX_ID = '01a28491-8519-7202-af51-5a71b6767924'
HINTS = '  ← for agents · ? for shortcuts                   ⚠ 3 warnings · f2 to view'
FOOTER = f'  GPT-6.2-Terra high · work-branch · {CODEX_ID} · Context 8% used · 48.1K used'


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
                          'webUrl': 'https://app.paradev.com/workspaces/workspace', 'hostId': 'host'}
        self.parent = {'workspaceId': 'workspace', 'terminalId': 'parent', 'exited': False}
        self.receipt_path = self.base / 'handoffs' / 'codex' / 'source.launch.json'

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

    def test_uses_the_configured_codex_preset(self):
        with patch.object(launch, 'local_cli', return_value=[BYPASS, {'presetId': 'claude', 'id': 'claude'}]):
            self.assertEqual(launch.select_preset('superset'), BYPASS['id'])
        for presets in ([], [SAFE_PRESET, BYPASS]):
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
              patch.object(launch, 'local_cli', return_value=[]) as cli):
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

    def test_verified_receipt_keeps_paradev_and_provider_ids(self):
        child = {'terminalId': 'child', 'title': 'Codex'}
        command = Mock(return_value={'kind': 'terminal', 'sessionId': 'child'})

        def verify_launch(*args):
            partial = json.loads(self.receipt_path.read_text())
            self.assertEqual(partial['status'], 'unverified')
            self.assertEqual(partial['terminal'], 'child')
            self.assertEqual(partial['sourceClaudeSessionId'], 'source')
            self.assertIsNone(partial['codexSessionId'])
            self.assertIsNone(partial['paneId'])
            return child, CODEX_ID

        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(self.workspace, 'parent')),
              patch.object(launch, 'select_preset', return_value='safe-preset-id'),
              patch.object(launch, 'resolve_model', return_value=('gpt-6.2-terra', ['--effort', 'high'])),
              patch.object(launch, 'local_cli', command),
              patch.object(launch, 'verify', side_effect=verify_launch) as verify,
              patch.object(launch, 'attached_pane_id', return_value='pane-child') as pane):
            result = launch.handoff(self.options, self.base)
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['workspace'], 'workspace')
        self.assertEqual(result['terminal'], 'child')
        self.assertEqual(result['hostId'], 'host')
        self.assertEqual(result['sourceClaudeSessionId'], 'source')
        self.assertEqual(result['codexSessionId'], CODEX_ID)
        self.assertEqual(result['paneId'], 'pane-child')
        pane.assert_called_once_with('superset', 'workspace', 'child')
        args = command.call_args.args
        self.assertEqual(args[:11], ('superset', 'agents', 'create', '--workspace', 'workspace',
                                     '--agent', 'safe-preset-id', '--model', 'gpt-6.2-terra', '--effort', 'high'))
        self.assertIn(self.brief.read_text(), args[-1])
        nonce = verify.call_args.args[-1]
        self.assertNotIn(nonce, args[-1])
        receipt = Path(result['receipt'])
        self.assertEqual(receipt, self.receipt_path)
        self.assertEqual(stat.S_IMODE(receipt.stat().st_mode), 0o600)
        self.assertEqual(json.loads(receipt.read_text()), {k: v for k, v in result.items() if k != 'receipt'})
        self.brief.unlink()
        before = receipt.stat()
        with patch.object(launch.shutil, 'which') as which:
            replay = launch.handoff(self.options, self.base)
            which.assert_not_called()
        self.assertEqual(replay, {**result, 'replayed': True})
        self.assertEqual(receipt.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(receipt.stat().st_ino, before.st_ino)

    def test_verified_handoff_on_host_without_layout(self):
        workspace = {key: value for key, value in self.workspace.items() if key != 'hostId'}
        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(workspace, 'parent')),
              patch.object(launch, 'select_preset', return_value='safe-preset-id'),
              patch.object(launch, 'resolve_model', return_value=('gpt-6-terra', [])),
              patch.object(launch, 'local_cli', return_value={'kind': 'terminal', 'sessionId': 'child'}),
              patch.object(launch, 'verify', return_value=({'title': 'Codex'}, CODEX_ID)),
              patch.object(launch, 'command', side_effect=launch.HandoffError('No desktop layout')) as cmd):
            result = launch.handoff(self.options, self.base)
        self.assertEqual(result['status'], 'verified')
        self.assertIsNone(result['paneId'])
        self.assertNotIn('hostId', result)
        cmd.assert_called_once_with(['superset', 'panes', 'list', '--workspace', 'workspace', '--json'],
                                    timeout=2)

    def test_existing_legacy_partial_or_unreadable_receipts_still_prevent_launch(self):
        self.receipt_path.parent.mkdir(parents=True)
        legacy = {'status': 'verified', 'workspace': 'workspace', 'terminal': 'child'}
        current = {**legacy, 'sourceClaudeSessionId': 'source', 'codexSessionId': CODEX_ID}
        for receipt, brief_only in (
            ('{', False),
            (json.dumps(legacy), False),
            (json.dumps({**current, 'status': 'unverified'}), False),
            (json.dumps({**current, 'sourceClaudeSessionId': 'other-source'}), False),
            (json.dumps({**current, 'codexSessionId': 'not-a-uuid'}), False),
            (json.dumps(current), True),
        ):
            with self.subTest(receipt=receipt, brief_only=brief_only):
                self.options.brief_only = brief_only
                self.receipt_path.write_text(receipt)
                with patch.object(launch.shutil, 'which') as which:
                    result = launch.handoff(self.options, self.base)
                    which.assert_not_called()
                self.assertEqual(result['status'], 'unverified')
                self.assertEqual(result['receipt'], str(self.receipt_path))
                self.assertEqual(self.receipt_path.read_text(), receipt)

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
        receipt = json.loads(Path(first['receipt']).read_text())
        self.assertEqual(receipt['sourceClaudeSessionId'], 'source')
        self.assertNotIn('terminal', receipt)
        self.assertIsNone(receipt['codexSessionId'])
        self.assertIsNone(receipt['paneId'])
        verify.assert_not_called()
        cli.assert_called_once()

    def test_unverified_successor_keeps_partial_terminal_receipt(self):
        with (patch.object(launch.shutil, 'which', return_value='superset'),
              patch.object(launch, 'verified_workspace', return_value=(self.workspace, 'parent')),
              patch.object(launch, 'select_preset', return_value='safe-preset-id'),
              patch.object(launch, 'resolve_model', return_value=('gpt-6-terra', [])),
              patch.object(launch, 'local_cli', return_value={'kind': 'terminal', 'sessionId': 'child'}),
              patch.object(launch, 'verify', return_value=None),
              patch.object(launch, 'attached_pane_id') as pane):
            result = launch.handoff(self.options, self.base)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['terminal'], 'child')
        self.assertIsNone(result['codexSessionId'])
        self.assertIsNone(result['paneId'])
        self.assertEqual(json.loads(self.receipt_path.read_text())['terminal'], 'child')
        pane.assert_not_called()

    def test_footer_requires_exact_model_branch_and_complete_uuid_on_status_row(self):
        for footer, effort, expected in (
            (FOOTER, ['--effort', 'high'], CODEX_ID),
            (f'  GPT-6.2-Terra · work-branch · {CODEX_ID}', [], CODEX_ID),
            (f'  GPT-6.2-Terra low · work-branch · {CODEX_ID} · Cont', [], CODEX_ID),
            (f'  GPT-6.2-Terra high · work-branch · {CODEX_ID} ·', [], CODEX_ID),
            (FOOTER.replace(CODEX_ID, CODEX_ID[:-1]), [], None),
            (FOOTER.replace(CODEX_ID, f'{CODEX_ID}0'), [], None),
            (FOOTER.replace(CODEX_ID, f'{CODEX_ID} extra'), [], None),
            (FOOTER.replace('work-branch', 'work-branch-2'), [], None),
            (FOOTER.replace('work-branch', CODEX_ID), [], None),
            (FOOTER.replace(f'work-branch · {CODEX_ID}', CODEX_ID), [], None),
            (FOOTER.replace(CODEX_ID, 'Context 8% used') + f' · {OTHER_CODEX_ID}', [], None),
            (FOOTER.replace('Terra', 'Sol'), [], None),
            (FOOTER.replace('high', 'medium'), ['--effort', 'high'], None),
            (f'  › {FOOTER.lstrip()}', [], None),
            (f'    {FOOTER}\n  unrelated bottom row', [], None),
        ):
            with self.subTest(footer=footer, effort=effort):
                self.assertEqual(launch.footer_session_id(f'{footer}\n{HINTS}', 'work-branch',
                                                          'gpt-6.2-terra', effort), expected)
        self.assertIsNone(launch.footer_session_id(f'{FOOTER}\nshell output', 'work-branch',
                                                  'gpt-6.2-terra', []))

    def test_verification_requires_exact_live_terminal_and_codex_transcript_ack(self):
        terminal = {'terminalId': 'child', 'exited': False}
        screen = {'terminalId': 'child', 'text': f'{FOOTER}\n{HINTS}'}
        transcript = {'harness': 'codex', 'text': 'Assistant: Handoff accepted nonce\n'}
        for live, snapshot, history, expected in (
            (terminal, screen, transcript, (terminal, CODEX_ID)),
            (None, screen, transcript, None),
            (terminal, {**screen, 'terminalId': 'another-terminal'}, transcript, None),
            (terminal, {**screen, 'text': f'{FOOTER}\n  shell output'}, transcript, None),
            (terminal, {**screen, 'text': f'  GPT-6.2-Terra high · work-branch\n{HINTS}'}, transcript, None),
            (terminal, screen, {**transcript, 'harness': 'claude'}, None),
            (terminal, screen, {**transcript, 'terminalId': 'another-terminal'}, None),
            (terminal, screen, {**transcript, 'text': 'User: Handoff accepted nonce\n'}, None),
            (terminal, screen, {**transcript, 'text': 'Assistant: Handoff accepted somebody-else\n'}, None),
        ):
            with (self.subTest(live=live, snapshot=snapshot, history=history),
                  patch.object(launch, 'live_terminal', return_value=live) as listing,
                  patch.object(launch, 'local_cli', side_effect=[snapshot, history]) as cli,
                  patch.object(launch.time, 'monotonic', side_effect=[0, 1, launch.VERIFY_SECONDS]),
                  patch.object(launch.time, 'sleep')):
                result = launch.verify('superset', 'workspace', 'child', 'work-branch', 'gpt-6.2-terra',
                                       ['--effort', 'high'], 'nonce')
                self.assertEqual(result, expected)
                listing.assert_called_once_with('superset', 'workspace', 'child', timeout=2)
                if expected:
                    self.assertEqual(cli.call_args_list[0].args, (
                        'superset', 'terminals', 'read', '--workspace', 'workspace', '--terminal', 'child',
                        '--max-lines', '2',
                    ))
                    self.assertEqual(cli.call_args_list[1].args, (
                        'superset', 'agents', 'read', '--workspace', 'workspace', '--terminal', 'child',
                    ))

    def test_pane_lookup_matches_only_the_successor_terminal_in_either_area(self):
        child = {'id': 'pane-child', 'terminalId': 'child'}
        other = {'id': 'pane-other', 'terminalId': 'child-other'}
        for main_panes, sidebar_panes, workspace_id, expected in (
            ([child], [other], 'workspace', 'pane-child'),
            ([other], [child], 'workspace', 'pane-child'),
            ([other], [], 'workspace', None),
            ([child], [], 'other-workspace', None),
            ([child], [{'id': 'pane-child-2', 'terminalId': 'child'}], 'workspace', None),
        ):
            layout = {'workspaceId': workspace_id, 'tabs': [{'panes': main_panes}],
                      'sidebar': {'tabs': [{'panes': sidebar_panes}]}}
            with self.subTest(layout=layout), patch.object(launch, 'command', return_value=json.dumps(layout)):
                self.assertEqual(launch.attached_pane_id('superset', 'workspace', 'child'), expected)


if __name__ == '__main__':
    unittest.main()

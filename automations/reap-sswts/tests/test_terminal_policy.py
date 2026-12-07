"""Provider transcript and rendered-input proof independent of git fixtures."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location('terminal_policy', Path(__file__).parents[1] / 'terminal_policy.py')
P = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(P)


class TerminalPolicyTest(unittest.TestCase):
    def codex(self):
        return [dict(type='session_meta', payload=dict(id='session')),
                dict(type='response_item', timestamp='2026-12-01T10:00:00Z', payload=dict(
                    type='message', role='assistant', phase='final_answer', content=[dict(type='output_text', text='Done')])),
                dict(type='event_msg', timestamp='2026-12-01T10:00:01Z', payload=dict(type='task_complete'))]

    def read(self, rows, provider='codex'):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory,'transcript.jsonl')
            path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
            os.utime(path,(1,1))
            return P.transcript(path,provider,'session')

    def test_codex_completion_and_later_bookkeeping(self):
        rows=self.codex()+[dict(type='event_msg',payload=dict(type='token_count'))]
        self.assertEqual(self.read(rows)[0],'Done')

    def test_codex_later_activity_always_cancels_completion(self):
        for row in [dict(type='event_msg',payload=dict(type=kind)) for kind in
                    ('task_started','user_message','turn_aborted','task_failed','agent_reasoning')]+[
                    dict(type='response_item',payload=dict(type='function_call')),
                    dict(type='response_item',payload=dict(type='reasoning'))]:
            with self.subTest(row=row),self.assertRaises(ValueError):
                self.read(self.codex()+[row])

    def test_codex_commentary_cannot_complete(self):
        rows=self.codex(); rows[1]['payload']['phase']='commentary'
        with self.assertRaises(ValueError): self.read(rows)

    def test_codex_binding_session_must_match(self):
        rows=self.codex(); rows[0]['payload']['id']='other'
        with self.assertRaises(ValueError): self.read(rows)

    def test_claude_needs_text_end_turn_and_matching_binding(self):
        row=dict(type='assistant',sessionId='session',timestamp='2026-12-01T10:00:00Z',
                 message=dict(stop_reason='end_turn',content=[dict(type='text',text='Done')]))
        self.assertEqual(self.read([row],'claude')[0],'Done')
        row['sessionId']='other'
        with self.assertRaises(ValueError): self.read([row],'claude')
        row['sessionId']='session'; row['message']['content'].append(dict(type='tool_use'))
        with self.assertRaises(ValueError): self.read([row],'claude')

    def test_empty_prompt_blocks_multiline_drafts_and_unknown_footers(self):
        for text in ('❯ one more thing','›\n  continue this task','❯\nwaiting for approval','no prompt'):
            with self.subTest(text=text): self.assertFalse(P.empty_prompt(dict(text=text),'codex'))
        self.assertTrue(P.empty_prompt(dict(text='Done\n›\n? for shortcuts\n100% context left'),'codex'))

    def test_structured_pending_input_blocks_empty_prompt(self):
        self.assertFalse(P.empty_prompt(dict(text='›',pendingInput='draft'),'codex'))

    def test_current_codex_placeholder_and_status_bar(self):
        text = (
            '› Ask Codex to do anything\n'
            '  GPT-6.1-Sol high · ~/.paradev/worktrees/app/feature · Final review\n'
            '  ← for agents · ? for shortcuts                                      ⚠ 2 warnings\n'
        )
        self.assertTrue(P.empty_prompt(dict(text=text), 'codex'))
        self.assertFalse(P.empty_prompt(dict(text=text.replace('Ask Codex to do anything',
                                                               'continue from earlier')), 'codex'))

    def test_shell_prompt_with_right_aligned_clock(self):
        text = '~/.para/w/app/feat feat ❯                                      17s 09:33:47 AM\n'
        self.assertTrue(P.empty_prompt(dict(text=text)))
        self.assertFalse(P.empty_prompt(dict(text=text.replace('❯ ', '❯ pnpm test'))))


if __name__=='__main__': unittest.main()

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

    def test_claude_compact_summary_after_final_reply_is_not_pending_input(self):
        done=dict(type='assistant',sessionId='session',timestamp='2026-12-01T10:00:00Z',
                  message=dict(stop_reason='end_turn',content=[dict(type='text',text='Done')]))
        summary=dict(type='user',sessionId='session',timestamp='2026-12-01T11:00:00Z',isCompactSummary=True,
                     isVisibleInTranscriptOnly=True,message=dict(content='This session is being continued'))
        self.assertEqual(self.read([done,summary],'claude')[0],'Done')
        mid=dict(type='assistant',sessionId='session',timestamp='2026-12-01T10:00:00Z',
                 message=dict(stop_reason='tool_use',content=[dict(type='tool_use')]))
        with self.assertRaises(ValueError): self.read([mid,summary],'claude')
        typed=dict(type='user',sessionId='session',timestamp='2026-12-01T12:00:00Z',message=dict(content='next'))
        with self.assertRaises(ValueError): self.read([done,summary,typed],'claude')

    def test_empty_prompt_blocks_multiline_drafts_and_unknown_footers(self):
        for text in ('❯ one more thing','›\n  continue this task','❯\nwaiting for approval','no prompt'):
            with self.subTest(text=text): self.assertFalse(P.empty_prompt(dict(text=text),'codex'))
        self.assertTrue(P.empty_prompt(dict(text='Done\n›\n? for shortcuts\n100% context left'),'codex'))

    def test_claude_statusline_with_update_footer_and_pr_suffix(self):
        screen = '─\n❯\xa0\n────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────\n  🤖  Sonnet 5.6 ⚡medium 💡   🪪  37efc78c-2951-49e5-969b-9c603a44b274 │ ✅  clean │ ⬢ v24.15.0 │ 📌  1 in progress\n  ⽊U/Users/jake2/.paradev/worktrees/internal-tools/jake/claudio-lift-merge-hold 🌿(jake/claudio-lift-merge-hold) │ …\n  🧠 Context  ████░░░░░░░░░░░░░░░░░313% used (132k/1000k)\n  🚀 Usage 5H █░░░░░░░░░░░░░░░░░░░░30% (loading..)\n  ⭐ Usage 7D █░░░░░░░░░░░░░░░░░░░░10% (loading..)\n  ⏵⏵ bypass permissions on (shift+tab to cycle)'
        for text in (screen, screen + ' · PR #246'):
            with self.subTest(text=text[-40:]):
                self.assertTrue(P.empty_prompt(dict(text=text), 'claude'))
                for draft in ('❯ pnpm test', '❯\n  and also delete the branch'):
                    typed = text.replace(text[text.index('❯'):].split('\n')[0], draft, 1)
                    self.assertNotEqual(typed, text)
                    self.assertFalse(P.empty_prompt(dict(text=typed), 'claude'))
        typed = '❯\n⽊U/Users/jake/project\n' + screen[screen.index('─', screen.index('❯')):]
        self.assertFalse(P.empty_prompt(dict(text=typed), 'claude'))
        for tail in (' · esc to interrupt', ' · PR #246 · esc to interrupt', ' · rm -rf'):
            self.assertFalse(P.empty_prompt(dict(text=screen + tail), 'claude'))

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


    def test_shell_prompt_with_exit_status_and_long_duration(self):
        for right in ('х 254 19s 03:11:31 PM', 'х TERM 10d 1h 19m 21s 01:46:44 PM', '✘ 1 09:00:00'):
            text = f'~/.pa/w/woodrow/feat feat *2 ❯                                          {right}\n'
            with self.subTest(right=right):
                self.assertTrue(P.empty_prompt(dict(text=text)))
                self.assertFalse(P.empty_prompt(dict(text=text.replace('❯ ', '❯ pnpm test'))))

    def test_agent_that_exited_to_a_shell_is_judged_on_its_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 's.jsonl')
            path.write_text(json.dumps(dict(type='assistant', sessionId='s', timestamp='2026-12-01T10:00:00Z',
                            message=dict(stop_reason='end_turn', content=[dict(type='text', text='⛏️ Done')]))) + '\n')
            os.utime(path, (1, 1))
            term = dict(id='t', agent=dict(id='claude', state='idle'))
            bind = {'t': dict(agent_id='claude', agent_session_id='s', transcript_path=str(path))}
            exited = '✅  Queued\n› Terminated: 15o anything\n%\n~/w/feat feat ❯                         х TERM 10d 1h 2s 01:46:44 PM\n'
            self.assertEqual(P.classify(term, bind, directory, 10**10, 0, lambda _: dict(text=exited))[0], 'reapable')
            typed = exited.replace('feat ❯ ', 'feat ❯ rm -rf x')
            with self.assertRaises(ValueError):
                P.classify(term, bind, directory, 10**10, 0, lambda _: dict(text=typed))

if __name__=='__main__': unittest.main()

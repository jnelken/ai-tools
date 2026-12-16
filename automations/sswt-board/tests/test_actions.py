"""Focus opens the workspace first, then focuses the pane; the pane step cannot undo the open."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import actions  # noqa: E402

CARD = {"id": "T1", "kind": "session", "workspace_id": "W1", "local": True, "host_id": "local",
        "host": "jake1", "project": "api", "branch": "b"}
SNAP = {"workspaces": [{"id": "W1", "layout": {"tabs": [{"panes": [{"id": "P1", "terminalId": "T1"}]}]}}]}
DEEPLINK = ["open", "superset://v2-workspace/W1"]


class Focus(unittest.TestCase):
    def test_session_opens_the_workspace_then_focuses_its_pane(self):
        with mock.patch.object(actions.C, "cli_snapshot", return_value=SNAP):
            cmds = actions.focus_commands(CARD)
        self.assertEqual(cmds[0], DEEPLINK)
        self.assertEqual(cmds[1][1:], ["panes", "focus", "--workspace", "W1", "--pane", "P1"])

    def test_no_pane_found_still_opens_the_workspace(self):
        with mock.patch.object(actions.C, "cli_snapshot", return_value={"workspaces": []}):
            self.assertEqual(actions.focus_commands(CARD), [DEEPLINK])
        with mock.patch.object(actions.C, "cli_snapshot", side_effect=RuntimeError("down")):
            self.assertEqual(actions.focus_commands(CARD), [DEEPLINK])

    def run_focus(self, results):
        calls = []

        def fake_run(argv, timeout=20, cwd=None):
            calls.append(argv)
            return results[len(calls) - 1]
        with mock.patch.object(actions, "check", return_value=CARD), \
                mock.patch.object(actions, "plan", return_value=([DEEPLINK, ["paradev", "panes", "focus"]], "focus")), \
                mock.patch.object(actions.C, "run", side_effect=fake_run), \
                mock.patch.object(actions.board, "refresh_soon"), mock.patch.object(actions, "log"), \
                mock.patch.object(actions.time, "sleep") as sleep, mock.patch.dict(actions.os.environ, {"SSWT_BOARD_DRY_RUN": "0"}):
            return actions.run_action("W1", "focus", {}), calls, sleep

    def test_runs_in_order_and_waits_between(self):
        res, calls, sleep = self.run_focus([(0, "", ""), (0, "", "")])
        self.assertTrue(res["ok"])
        self.assertEqual(calls[0], DEEPLINK)
        sleep.assert_called_once_with(actions.FOCUS_SETTLE_S)

    def test_a_failed_pane_step_keeps_the_open(self):
        res, calls, _ = self.run_focus([(0, "", ""), (1, "", "pane gone")])
        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 2)

    def test_a_failed_open_is_an_error(self):
        res, calls, _ = self.run_focus([(1, "", "no app")])
        self.assertFalse(res["ok"])
        self.assertEqual(len(calls), 1)


class Reply(unittest.TestCase):
    CARD = dict(CARD, agent_terminal="T1", terminals=[{"id": "T1", "agent": "claude", "state": "idle"}], actions=["focus", "reply"])

    def plan(self, text, state="idle"):
        term = {"id": "T1", "title": "t", "agent": "claude", "state": state, "ws": "W1"}
        with mock.patch.object(actions, "fresh_terminal", return_value=term):
            return actions.plan(self.CARD, "reply", {"text": text})

    def test_types_the_text_then_presses_enter_in_the_cards_own_tab(self):
        cmds, note = self.plan("  ship it, then close the PR  ")
        self.assertEqual(note, "ship it, then close the PR")
        self.assertEqual((cmds[0][-3:], cmds[1][-2:]), (["--text", note, "--no-submit"], ["--keys", "enter"]))
        self.assertIn("T1", cmds[0])

    def test_refuses_unsafe_or_empty_text(self):
        for bad in (None, 5, "", "   ", "a\rb", "a\x00b", "x\x1b[31m", "-v", "x" * 2001):
            with self.assertRaises(actions.Refused, msg=repr(bad)):
                self.plan(bad)

    def test_line_breaks_are_typed_as_newlines_in_one_text_argument(self):
        cmds, note = self.plan("first line\r\nsecond line\n\nthird")
        self.assertEqual(note, "first line\nsecond line\n\nthird")
        self.assertEqual(cmds[0][-3:], ["--text", note, "--no-submit"])

    def test_a_working_tab_takes_a_reply_as_a_queued_follow_up(self):
        cmds, note = self.plan("also check the tests", "working")
        self.assertEqual(note, "also check the tests")
        self.assertEqual(cmds[1][-2:], ["--keys", "enter"])

    def test_blocked_and_missing_states_refuse_a_reply(self):
        for state in ("blocked", "starting", None):
            with self.assertRaises(actions.Refused):
                self.plan("hi", state)

    def test_a_blocked_tab_takes_a_reply_only_for_a_question_dialog(self):
        with mock.patch.object(actions, "question_open", return_value=True):
            cmds, note = self.plan("try again", "blocked")
            self.assertEqual(note, "try again")
            for state in ("starting", None):  # a working tab is covered by its own test
                with self.assertRaises(actions.Refused):
                    self.plan("hi", state)
        with mock.patch.object(actions, "question_open", return_value=False), self.assertRaises(actions.Refused):
            self.plan("try again", "blocked")  # a permission prompt stays refused

    def test_question_open_reads_the_tabs_own_transcript(self):
        term = {"id": "T1", "agent": "claude"}
        card = dict(self.CARD)
        for facts, want in (({"ask_user": "How?"}, True), ({"ask_user": None}, False), (None, False)):
            with mock.patch.object(actions.C, "bindings", return_value={"T1": {"path": "/x"}}), \
                    mock.patch.object(actions.C, "transcript_facts", return_value=facts):
                self.assertEqual(actions.question_open(card, term), want)
        self.assertFalse(actions.question_open(card, {"id": "T1", "agent": "codex"}))
        self.assertFalse(actions.question_open(dict(card, local=False), term))

    def test_go_never_opens_a_blocked_tab(self):
        card = dict(self.CARD, tail={"kind": "next", "terminal": "T1", "hash": "h"})
        term = {"id": "T1", "title": "t", "agent": "claude", "state": "blocked", "ws": "W1"}
        with mock.patch.object(actions, "fresh_terminal", return_value=term), \
                mock.patch.object(actions, "question_open", return_value=True), \
                mock.patch.object(actions, "fresh_tail", return_value={"hash": "h"}), self.assertRaises(actions.Refused):
            actions.plan(card, "reply", {"text": "go", "tail": "h"})

    def test_reply_must_be_on_the_cards_action_list(self):
        card = dict(self.CARD, actions=["focus"])
        with mock.patch.object(actions.board, "find_card", return_value=card), \
                self.assertRaises(actions.Refused):
            actions.check("00000000-0000-4000-8000-000000000001", "reply")

    def test_dry_run_returns_the_commands_without_running_them(self):
        term = {"id": "T1", "title": "t", "agent": "claude", "state": "idle", "ws": "W1"}
        with mock.patch.object(actions.board, "find_card", return_value=self.CARD), \
                mock.patch.object(actions, "fresh_terminal", return_value=term), \
                mock.patch.object(actions.C, "run") as run, mock.patch.object(actions, "log"), \
                mock.patch.dict(actions.os.environ, {"SSWT_BOARD_DRY_RUN": "1"}):
            res = actions.run_action("00000000-0000-4000-8000-000000000001", "reply", {"text": "hello"})
        self.assertTrue(res["ok"] and res["dryRun"])
        run.assert_not_called()


class OfflineHost(unittest.TestCase):
    """Nothing can be sent to a host the last collection found offline; an unknown status is not offline."""
    CARD = dict(CARD, actions=["focus", "reply", "send", "clear_hold"], host="JMIV", host_id="h2", local=False)
    ID = "00000000-0000-4000-8000-000000000001"

    def board_with(self, online):
        return {"hosts": [{"name": "jake1", "online": True}, {"name": "JMIV", "online": online}]}

    def test_every_host_action_is_refused_with_the_reason(self):
        with mock.patch.object(actions.board, "find_card", return_value=self.CARD), \
                mock.patch.dict(actions.board._state, {"board": self.board_with(False)}):
            for act in ("reply", "send", "focus"):
                with self.assertRaisesRegex(actions.Refused, "JMIV is offline"):
                    actions.check(self.ID, act)
            self.assertEqual(actions.check(self.ID, "clear_hold")["host"], "JMIV")  # board-local state: still allowed

    def test_online_and_unknown_hosts_are_not_refused(self):
        for online in (True, None):
            with mock.patch.object(actions.board, "find_card", return_value=self.CARD), \
                    mock.patch.dict(actions.board._state, {"board": self.board_with(online)}):
                self.assertEqual(actions.check(self.ID, "reply")["host"], "JMIV")


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

"""Snooze (snooze.py), the starred-card notification (notify.py) and the display prefs (state.py)."""
import json
import sys
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import board  # noqa: E402
import notify as N  # noqa: E402
import serve  # noqa: E402
import snooze as Z  # noqa: E402
import state  # noqa: E402
import test_marks as TM  # noqa: E402
from test_marks import board_of, session, worktree  # noqa: E402


class Snooze(TM.TempState):
    def test_a_timed_snooze_hides_until_its_time(self):
        card = session("t1")
        Z.set_snooze("t1", True, 1000, card, now=10)
        b = board_of(card)
        Z.sync(b, 500, ["jake1"])
        self.assertEqual((card["snoozed"], b["counts"]["snoozed"]), ({"until": 1000, "column": "implementing"}, 1))
        card["column"] = "pr_open"  # a timed snooze ignores a stage change
        Z.sync(b, 999, ["jake1"])
        self.assertTrue(card["snoozed"])
        Z.sync(b, 1000, ["jake1"])
        self.assertEqual((card["snoozed"], state.load(Z.NAME)), (None, {}))

    def test_a_stage_snooze_wakes_when_the_stage_changes(self):
        card = worktree()
        Z.set_snooze(card["id"], True, None, card, now=10)
        b = board_of(card)
        Z.sync(b, 10 ** 9, ["jake1"])
        self.assertTrue(card["snoozed"])
        card["column"] = "merged"
        Z.sync(b, 10 ** 9, ["jake1"])
        self.assertEqual((card["snoozed"], state.load(Z.NAME)), (None, {}))

    def test_needing_jake_wakes_it_unless_it_already_did(self):
        quiet, asking = session("t1"), session("t2", needs_jake=["asked"])
        for c in (quiet, asking):
            Z.set_snooze(c["id"], True, None, c, now=10)
        quiet["needs_jake"] = ["asked"]
        Z.sync(board_of(quiet, asking), 20, ["jake1"])
        self.assertEqual((quiet["snoozed"], bool(asking["snoozed"])), (None, True))
        self.assertEqual(sorted(state.load(Z.NAME)), ["t2"])

    def test_a_card_snoozed_while_asking_wakes_on_its_next_question(self):
        card = session("t1", needs_jake=["asked"])
        Z.set_snooze("t1", True, None, card, now=10)
        b = board_of(card)
        Z.sync(b, 20, ["jake1"])
        self.assertTrue(card["snoozed"])  # the question it was snoozed with doesn't wake it
        card["needs_jake"] = []
        Z.sync(b, 30, ["jake1"])
        self.assertEqual((bool(card["snoozed"]), state.load(Z.NAME)["t1"]["needs"]), (True, False))
        card["needs_jake"] = ["asked again"]
        Z.sync(b, 40, ["jake1"])
        self.assertEqual((card["snoozed"], state.load(Z.NAME)), (None, {}))

    def test_a_gone_card_drops_only_once_its_host_is_fresh(self):
        Z.set_snooze("t1", True, None, session("t1"), now=10)
        Z.sync(board_of(), 20, [])  # jake1 down or cached: keep it
        self.assertIn("t1", state.load(Z.NAME))
        Z.sync(board_of(), 20, ["jake1"])
        self.assertEqual(state.load(Z.NAME), {})

    def test_a_snooze_set_during_the_poll_is_kept(self):
        card = session("t1")
        Z.set_snooze("t1", True, 100, card, now=10)
        polled = state.load(Z.NAME)  # what the poll read; then Jake re-snoozes before it writes
        Z.set_snooze("t1", True, 900, card, now=50)
        latest = state.load(Z.NAME)
        with mock.patch.object(state, "load", side_effect=[polled, latest]):
            Z.sync(board_of(card), 200, ["jake1"])
        self.assertEqual(state.load(Z.NAME)["t1"]["until"], 900)

    def test_refuses_bad_input(self):
        card = session("t1")
        for args in (("has space", True, None, card), ("t1", True, None, None), ("t1", True, 5, card),
                     ("t1", True, 10 + 31 * 86400, card), ("t1", True, True, card), ("t1", True, "soon", card)):
            with self.assertRaises(ValueError, msg=args):
                Z.set_snooze(*args, now=10)


class Notify(TM.TempState):
    def run_check(self, *cards):
        sent = []
        out = N.check(board_of(*cards), send=lambda t, b: sent.append((t, b)))
        return out, sent

    def test_alerts_once_when_a_starred_card_starts_needing_jake(self):
        star = session("t1", name="feature", starred=["session:t1"])
        plain = session("t2", name="other")
        self.assertEqual(self.run_check(star, plain), ([], []))  # first poll only records
        star["needs_jake"], star["ask_user"] = ["asked"], 'Merge it? "now"'
        plain["needs_jake"] = ["asked"]
        out, sent = self.run_check(star, plain)
        self.assertEqual((out, sent), (["t1"], [("★ feature needs you", 'Merge it? "now"')]))
        self.assertEqual(self.run_check(star, plain), ([], []))  # still needing: no repeat

    def test_starring_a_card_that_already_needs_jake_is_silent(self):
        card = session("t1", needs_jake=["asked"])
        self.run_check(card)
        card["starred"] = ["session:t1"]
        self.assertEqual(self.run_check(card), ([], []))

    def test_post_passes_text_as_argv_and_logs_under_dry_run(self):
        with mock.patch.object(N.subprocess, "run") as run:
            N.post('a" & do shell script "x', "b")
        argv = run.call_args[0][0]
        self.assertEqual(argv[-3:], ["--", 'a" & do shell script "x', "b"])
        self.assertNotIn("shell", " ".join(argv[:-3]))
        with mock.patch.dict("os.environ", {"SSWT_BOARD_DRY_RUN": "1"}), \
                mock.patch.object(N.subprocess, "run") as run, mock.patch.object(N.actions, "log") as log:
            N.post("t", "b")
        self.assertFalse(run.called)
        self.assertTrue(log.called)


class Display(TM.TempState):
    def test_display_keys_merge_and_are_checked(self):
        state.set_pref("display", {"theme": "dark", "layout_wide": "columns"})
        state.set_pref("display", {"layout_narrow": "rows", "agentwt": True})
        self.assertEqual(state.load("prefs")["display"],
                         {"theme": "dark", "layout_wide": "columns", "layout_narrow": "rows", "agentwt": True})
        for value in ({"theme": "blue"}, {"layout": "rows"}, {"agentwt": 1}, {"vacant": "true"}, {"sort": None}, {"sort": "newest"}):
            with self.assertRaises(ValueError, msg=value):
                state.clean_pref("display", value)
        for sort in ("stage", "priority", "recent", "oldest"):
            self.assertEqual(state.clean_pref("display", {"sort": sort}), {"sort": sort})


class SnoozeEndpoint(TM.Served):
    def test_snooze_checks_token_and_card_then_marks_the_cached_board(self):
        card = session("t1")
        with mock.patch.dict(board._state, {"board": board_of(card)}):
            self.assertEqual(self.code("/api/snooze", {"token": "wrong", "id": "t1", "on": True}), 403)
            self.assertEqual(self.code("/api/snooze", {"token": serve.TOKEN, "id": "t1", "on": True}, host="m.tail1.ts.net"), 403)
            self.assertEqual(self.code("/api/snooze", {"token": serve.TOKEN, "id": "gone", "on": True}), 400)
            self.assertEqual(self.code("/api/snooze", {"token": serve.TOKEN, "id": "t1", "on": True}), 200)
            self.assertEqual(card["snoozed"], {"until": None, "column": "implementing"})
            self.assertEqual(self.code("/api/snooze", {"token": serve.TOKEN, "id": "t1", "on": False}), 200)
            self.assertEqual((card["snoozed"], state.load(Z.NAME)), (None, {}))

    def test_display_prefs_are_inlined(self):
        body = {"token": serve.TOKEN, "name": "display", "value": {"theme": "light"}}
        self.assertEqual(self.code("/api/prefs", body), 200)
        with urllib.request.urlopen(self.base + "/", timeout=2) as r:
            page = r.read().decode()
        inline = page.split('<script id="prefs" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(inline)["display"], {"theme": "light"})


if __name__ == "__main__":
    unittest.main()

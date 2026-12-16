"""Priority marks (marks.py), the page prefs store (state.py) and their endpoints in serve.py."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import board  # noqa: E402
import marks as M  # noqa: E402
import serve  # noqa: E402
import state  # noqa: E402


def worktree(branch="jake/con-42-thing", pr=None, column="pr_open", host="jake1", **kw):
    return dict(id="ws-" + branch, kind="worktree", branch=branch, repo="jnelken/x", pr=pr, column=column, host=host, **kw)


def session(tid, branch="jake/con-42-thing", role="worker", host="jake1", **kw):
    return dict(id=tid, kind="session", branch=branch, repo="jnelken/x", role=role, column="implementing", host=host, **kw)


def board_of(*cards):
    return {"columns": [{"id": "x", "label": "X", "cards": list(cards)}], "worktrees": []}


class TempState(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        env = mock.patch.dict(os.environ, {"SSWT_BOARD_STATE_DIR": d, "SSWT_BOARD_DRY_RUN": "0"})
        env.start()
        self.addCleanup(env.stop)


class Keys(unittest.TestCase):
    def test_keys_of_each_kind(self):
        self.assertEqual([k for k, _ in M.keys_of(session("t1", pr={"number": 7}))],
                         ["session:t1", "branch:jake/con-42-thing", "pr:jnelken/x#7", "ticket:CON-42"])
        self.assertEqual([k for k, _ in M.keys_of(worktree("feature"))], ["branch:feature"])
        self.assertEqual([k for k, _ in M.keys_of(session("t2", branch="", role="unlinked"))], ["session:t2"])
        self.assertEqual([k for k, _ in M.keys_of(session("t3", role="orchestrator"))], ["session:t3", "ticket:CON-42"])
        self.assertEqual(M.keys_of(worktree("main")), [])

    def test_parse(self):
        self.assertEqual(M.parse("con-123"), "ticket:CON-123")
        self.assertEqual(M.parse("jnelken/ai-tools#12"), "pr:jnelken/ai-tools#12")
        self.assertEqual(M.parse("session:abc"), "session:abc")
        self.assertEqual(M.parse("jake/feature"), "branch:jake/feature")
        with self.assertRaises(ValueError):
            M.parse("has space")


class Apply(unittest.TestCase):
    def test_a_ticket_star_covers_worktree_session_and_pr_card(self):
        wt, s, other = worktree(pr={"number": 9}), session("t1"), worktree("unrelated")
        b = board_of(wt, s, other)
        hits = M.apply(b, {"ticket:CON-42": M.new_mark(now=0)})
        self.assertEqual(len(hits["ticket:CON-42"]), 2)
        self.assertEqual((wt["starred"], s["starred"], other["starred"]), (["ticket:CON-42"], ["ticket:CON-42"], []))
        self.assertEqual(b["counts"]["starred"], 2)
        self.assertIn({"key": "pr:jnelken/x#9", "label": "PR #9"}, wt["mark_keys"])


class Lifecycle(TempState):
    def run_poll(self, cards, now, fresh=("jake1",), github_ok=True):
        M.sync(board_of(*cards), now, list(fresh), github_ok)
        return state.load(M.NAME)

    def test_never_seen_waits_then_seen_then_gone_drops_after_grace(self):
        M.set_mark("ticket:CON-42", True, now=0)
        self.assertFalse(self.run_poll([], 10)["ticket:CON-42"]["seen"])  # starred before any card
        mark = self.run_poll([worktree()], 20)["ticket:CON-42"]
        self.assertEqual((mark["seen"], mark["hosts"]), (True, ["jake1"]))
        self.assertEqual(self.run_poll([], 30)["ticket:CON-42"]["gone_since"], 30)
        self.assertIn("ticket:CON-42", self.run_poll([], 30 + M.GONE_S - 1))
        self.assertNotIn("ticket:CON-42", self.run_poll([], 30 + M.GONE_S))

    def test_coming_back_resets_gone(self):
        M.set_mark("branch:jake/con-42-thing", True, now=0)
        self.run_poll([worktree()], 1)
        self.run_poll([], 2)
        self.assertIsNone(self.run_poll([worktree()], 3)["branch:jake/con-42-thing"]["gone_since"])

    def test_merging_while_starred_drops_it(self):
        M.set_mark("ticket:CON-42", True, now=0)
        self.assertTrue(self.run_poll([worktree(), session("t1")], 1)["ticket:CON-42"]["open"])
        still = self.run_poll([worktree(column="merged"), session("t1")], 2)  # one card is still working
        self.assertIn("ticket:CON-42", still)
        self.assertNotIn("ticket:CON-42", self.run_poll([worktree(column="merged")], 3))

    def test_a_star_on_an_already_merged_card_stays_until_it_goes(self):
        M.set_mark("ticket:CON-42", True, now=0)
        for now in (1, 2):
            self.assertIn("ticket:CON-42", self.run_poll([worktree(column="merged")], now))
        self.run_poll([], 3)
        self.assertNotIn("ticket:CON-42", self.run_poll([], 3 + M.GONE_S))

    def test_a_stale_host_or_github_error_never_counts_as_gone(self):
        M.set_mark("ticket:CON-42", True, now=0)
        self.run_poll([worktree(host="jake2")], 1, fresh=("jake2",))
        for now in (2, 2 + M.GONE_S * 3):
            self.assertIsNone(self.run_poll([], now, fresh=("jake1",))["ticket:CON-42"]["gone_since"])
        self.assertIn("ticket:CON-42", self.run_poll([worktree(column="merged", host="jake2")], 5, github_ok=False))
        self.assertNotIn("ticket:CON-42", self.run_poll([worktree(column="merged", host="jake2")], 6, fresh=("jake2",)))

    def test_a_star_changed_during_the_poll_is_left_alone(self):
        M.set_mark("ticket:CON-42", True, now=0)
        real_load = state.load

        def load_then_restar(name):
            data = real_load(name)
            if name == M.NAME and not getattr(load_then_restar, "done", False):
                load_then_restar.done = True  # Jake re-stars it while the poll runs
                M.set_mark("ticket:CON-42", False)
                M.set_mark("ticket:CON-42", True, now=99)
            return data
        self.run_poll([worktree()], 1)
        with mock.patch.object(state, "load", side_effect=load_then_restar):
            M.sync(board_of(worktree(column="merged")), 5, ["jake1"])
        self.assertEqual(real_load(M.NAME)["ticket:CON-42"]["set_at"], 99)


class Prefs(TempState):
    def test_clean_filters_and_order(self):
        v = state.set_pref("filters", {"q": "x", "host": ["jake1"], "xrepo": ["api"], "star": True, "nfocus": False})
        self.assertEqual((v["q"], v["host"], v["xrepo"], v["star"], v["reap"]), ("x", ["jake1"], ["api"], True, False))
        state.set_pref("order", {"repo": ["b", "a"]})
        self.assertEqual(state.load("prefs")["order"], {"host": [], "repo": ["b", "a"], "type": [], "family": [], "model": []})
        v = state.set_pref("filters", {"family": ["claude"], "xmodel": ["opus", "sol"]})
        self.assertEqual((v["family"], v["xfamily"], v["model"], v["xmodel"]), (["claude"], [], [], ["opus", "sol"]))

    def test_refuses_bad_values(self):
        for name, value in (("theme", {}), ("filters", {"evil": 1}), ("filters", {"host": "jake1"}),
                            ("filters", {"host": ["x"] * 51}), ("filters", {"focus": "yes"}), ("order", {"host": [1]}),
                            ("filters", []), ("order", {"other": []})):
            with self.assertRaises(ValueError, msg=(name, value)):
                state.clean_pref(name, value)

    def test_dry_run_uses_its_own_file(self):
        with mock.patch.dict(os.environ, {"SSWT_BOARD_DRY_RUN": "1"}):
            self.assertTrue(state.path("marks").endswith("marks.dry-run.json"))
        self.assertTrue(state.path("marks").endswith("/marks.json"))


class Served(TempState):
    """A board server on a free port (no tests of its own)."""

    def setUp(self):
        super().setUp()
        server = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = "http://127.0.0.1:%d" % server.server_port

    def post(self, path, body, host=None):
        headers = {"Content-Type": "application/json", "Origin": self.base}
        if host:
            headers["Host"] = host
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), headers=headers, method="POST")
        return urllib.request.urlopen(req, timeout=2)

    def code(self, path, body, host=None):
        try:
            with self.post(path, body, host) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code


class Endpoints(Served):
    def test_productivity_history_stays_local(self):
        for header in ({"Host": "board.example.ts.net"}, {"Origin": "https://board.example.ts.net"}):
            request = urllib.request.Request(self.base + "/api/productivity", headers=header)
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=2)
            self.assertEqual(error.exception.code, 403)

    def test_mark_checks_token_tailnet_and_key_then_stars_the_cached_board(self):
        card = worktree()
        with mock.patch.dict(board._state, {"board": board_of(card)}):
            self.assertEqual(self.code("/api/mark", {"token": "wrong", "key": "ticket:CON-42", "on": True}), 403)
            self.assertEqual(self.code("/api/mark", {"token": serve.TOKEN, "key": "ticket:CON-42", "on": True},
                                       host="mac.tail1.ts.net"), 403)
            self.assertEqual(self.code("/api/mark", {"token": serve.TOKEN, "key": "nope", "on": True}), 400)
            self.assertEqual(state.load(M.NAME), {})
            self.assertEqual(self.code("/api/mark", {"token": serve.TOKEN, "key": "ticket:CON-42", "on": True}), 200)
            self.assertEqual(card["starred"], ["ticket:CON-42"])
            self.assertEqual(self.code("/api/mark", {"token": serve.TOKEN, "key": "ticket:CON-42", "on": False}), 200)
            self.assertEqual((card["starred"], state.load(M.NAME)), ([], {}))

    def test_prefs_are_saved_and_inlined_into_the_page_escaped(self):
        self.assertEqual(self.code("/api/prefs", {"token": "wrong", "name": "order", "value": {}}), 403)
        self.assertEqual(self.code("/api/prefs", {"token": serve.TOKEN, "name": "theme", "value": {}}), 400)
        body = {"token": serve.TOKEN, "name": "filters", "value": {"q": "</script><b>", "repo": ["api"]}}
        self.assertEqual(self.code("/api/prefs", body), 200)
        with urllib.request.urlopen(self.base + "/", timeout=2) as r:
            page = r.read().decode()
        inline = page.split('<script id="prefs" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", inline)
        self.assertEqual(json.loads(inline)["filters"]["q"], "</script><b>")
        self.assertEqual(json.loads(inline)["filters"]["repo"], ["api"])


if __name__ == "__main__":
    unittest.main()

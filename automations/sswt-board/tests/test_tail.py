"""With no Decisions block, the reply's last section is shown: Next gets "go", Verdict/Notes a plain reply."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import actions  # noqa: E402
import board  # noqa: E402
import decisions as D  # noqa: E402

MARKDOWN = "**Notes**\n- one surprise\n\n**Verdict**\nIt worked.\n\n**Next**\n1. Close the tab\n2. Push the fix\n\n✅ Done\n"
SCREEN = "  Verdict\n  It worked. Committed `abc`.\n\n  Next\n  1. Close the tab\n     (wrapped line)\n  2. Push\n\n  ✅ Done\n\n──────────────\n❯ \n"
DECISIONS = "**Verdict**\nOk.\n\n`❖ Decisions ───────────`\nShip?\n  **`A`** Yes (recommended)\n  **`B`** Drop it\n\n💬 hi\n"


class Tail(unittest.TestCase):
    def test_last_title_wins_and_stops_at_the_status_line(self):
        t = D.tail_section(MARKDOWN)
        self.assertEqual((t["kind"], t["title"], t["text"]), ("next", "Next", "1. Close the tab\n2. Push the fix"))

    def test_verdict_and_notes_are_found_when_they_are_last(self):
        self.assertEqual(D.tail_section("**Notes**\n- a\n\n**Verdict**\nOk.\n\n✅ x")["kind"], "verdict")
        self.assertEqual(D.tail_section("**Notes**\n- only this\n\n💬 x")["kind"], "notes")

    def test_screen_text_without_markdown_and_with_wrapping(self):
        t = D.tail_section(SCREEN)
        self.assertEqual(t["kind"], "next")
        self.assertEqual(t["text"], "1. Close the tab\n   (wrapped line)\n2. Push")

    def test_a_decisions_block_owns_the_reply(self):
        self.assertIsNone(D.tail_section(DECISIONS))
        self.assertIsNotNone(D.parse(DECISIONS))

    def test_a_newer_reply_after_an_old_banner_still_counts(self):
        self.assertEqual(D.tail_section(DECISIONS + "\n**Verdict**\nLater.\n\n✅ x")["kind"], "verdict")

    def test_nothing_without_a_title_an_empty_body_or_after_a_user_prompt(self):
        for text in ("", None, "just an answer\n💬 x", "**Next**\n\n✅ x", MARKDOWN + "\n> next thing\n"):
            self.assertIsNone(D.tail_section(text), repr(text))

    def test_hash_changes_with_the_content(self):
        self.assertNotEqual(D.tail_section(MARKDOWN)["hash"], D.tail_section(MARKDOWN.replace("Push", "Ship"))["hash"])


class Enrich(unittest.TestCase):
    HOST = mock.Mock(local=True)

    def card(self, facts):
        card = {"terminals": [{"id": "T1", "agent": "claude", "state": "idle"}], "path": None, "workspace_id": "W1", "git": None}
        with mock.patch.object(board.C, "bindings", return_value={}), mock.patch.object(board.C, "transcript_facts", return_value=facts), \
                mock.patch.object(board.C, "screen_facts", return_value=facts):
            card["terminals"][0]["agent"] = "codex"
            return board.enrich(card, self.HOST, {})

    def test_tail_is_set_only_without_decisions(self):
        tail = D.tail_section(MARKDOWN)
        card = self.card({"decisions": None, "tail": tail, "at": 1, "plan": None, "ask_user": None})
        self.assertEqual((card["tail"]["kind"], card["tail"]["terminal"]), ("next", "T1"))
        card = self.card({"decisions": D.parse(DECISIONS), "tail": None, "at": 1, "plan": None, "ask_user": None})
        self.assertNotIn("tail", card)
        self.assertIn("decisions", card)


class Go(unittest.TestCase):
    TAIL = D.tail_section(MARKDOWN)
    CARD = {"id": "S1", "kind": "session", "workspace_id": "W1", "local": True, "host_id": "local", "host": "h", "project": "p",
            "branch": "b", "agent_terminal": "T1", "terminals": [{"id": "T1", "agent": "codex", "state": "idle"}],
            "tail": dict(TAIL, terminal="T1"), "actions": ["focus", "reply"]}
    TERM = {"id": "T1", "title": "t", "agent": "codex", "state": "idle", "ws": "W1"}

    def plan(self, text="go", tail=None, fresh=None, card=None):
        with mock.patch.object(actions, "fresh_terminal", return_value=self.TERM), \
                mock.patch.object(actions.C, "screen_facts", return_value={"decisions": None, "tail": fresh or self.TAIL}), \
                mock.patch.object(actions.board, "refresh_soon"):
            return actions.plan(card or self.CARD, "reply", {"text": text, "tail": tail or self.TAIL["hash"]})

    def test_go_types_go_when_the_next_list_is_unchanged(self):
        cmds, note = self.plan()
        self.assertEqual(note, "go")
        self.assertEqual(cmds[0][-3:], ["--text", "go", "--no-submit"])

    def test_go_is_refused_when_the_session_moved_on(self):
        newer = D.tail_section(MARKDOWN.replace("Push", "Ship"))
        with self.assertRaisesRegex(actions.Refused, "moved on"):
            self.plan(fresh=newer)
        with self.assertRaisesRegex(actions.Refused, "moved on"):
            self.plan(fresh={"hash": "x"})

    def test_go_only_means_go_on_a_next_list(self):
        with self.assertRaises(actions.Refused):
            self.plan(text="deploy it")
        with self.assertRaises(actions.Refused):
            self.plan(card=dict(self.CARD, tail=dict(self.CARD["tail"], kind="verdict")))


if __name__ == "__main__":
    unittest.main()


class Compacted(unittest.TestCase):
    """A session compacted while idle ends in a summary entry; the question before it still counts."""

    def write(self, rows):
        import json
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        f.write("\n".join(json.dumps(r) for r in rows))
        f.close()
        self.addCleanup(lambda: Path(f.name).unlink())
        return f.name

    def test_compact_summary_does_not_hide_the_last_decisions_block(self):
        import collect
        reply = {"type": "assistant", "message": {"content": [{"type": "text", "text": DECISIONS}]}}
        boundary = {"type": "system", "subtype": "compact_boundary"}
        summary = {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}}
        facts = collect.transcript_facts(self.write([reply, boundary, summary]))
        self.assertIsNotNone(facts["decisions"])

    def test_a_real_prompt_after_the_summary_still_clears_it(self):
        import collect
        reply = {"type": "assistant", "message": {"content": [{"type": "text", "text": DECISIONS}]}}
        summary = {"type": "user", "isCompactSummary": True, "message": {"content": "summary"}}
        prompt = {"type": "user", "message": {"content": "go"}}
        self.assertIsNone(collect.transcript_facts(self.write([reply, summary, prompt]))["decisions"])


class FailedTurn(unittest.TestCase):
    def test_the_api_error_text_becomes_the_failure_reason(self):
        import json
        import tempfile
        import collect
        import stages
        err = {"type": "assistant", "isApiErrorMessage": True, "error": "server_error",
               "message": {"content": [{"type": "text", "text": "API Error: Can't reach the API server\n  (ENOTFOUND)"}]}}
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps(err))
        self.addCleanup(lambda: Path(f.name).unlink())
        facts = collect.transcript_facts(f.name)
        self.assertEqual(facts["error"], "API Error: Can't reach the API server (ENOTFOUND)")
        self.assertIsNone(facts["decisions"])
        card = {"turn_failed": True, "turn_error": facts["error"]}
        self.assertEqual(stages.needs_jake(card), ["turn failed: API Error: Can't reach the API server (ENOTFOUND)"])
        self.assertEqual(stages.needs_jake({"turn_failed": True}), ["turn failed"])

"""The pane shows every Notes / Verdict / Next section of a session's latest reply, with Decisions last."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import board  # noqa: E402
import decisions as D  # noqa: E402

FULL = ("**Notes**\n- First surprise\n- Second\n\n**Verdict**\nIt worked.\nCommitted `abc`.\n\n**Next**\n1. Close the tab\n2. Push\n\n"
        "`❖ Decisions ───────────`\nShip?\n  **`A`** Yes (recommended)\n  **`B`** Drop it\n\n✅ Done\n")
SCREEN = ("  > earlier prompt\n  Verdict\n  Old reply.\n\n  > go\n\n  Notes\n  - fresh note\n\n  Verdict\n  Fresh verdict.\n\n  ✅ Done\n\n──────────\n❯ \n")


class Sections(unittest.TestCase):
    def kinds(self, text, **kw):
        return [(s["kind"], s["text"]) for s in D.reply_sections(text, **kw)]

    def test_every_titled_section_in_zen_order_each_ending_at_the_next_title(self):
        self.assertEqual(self.kinds(FULL), [("notes", "- First surprise\n- Second"), ("verdict", "It worked.\nCommitted abc."),
                                            ("next", "1. Close the tab\n2. Push")])

    def test_the_order_is_fixed_even_when_the_reply_lists_them_differently(self):
        text = "**Next**\n1. a\n\n**Notes**\n- b\n\n✅ x"
        self.assertEqual([k for k, _ in self.kinds(text)], ["notes", "next"])

    def test_missing_and_empty_sections_are_left_out(self):
        self.assertEqual(self.kinds("**Verdict**\nOnly this.\n\n**Next**\n\n✅ x"), [("verdict", "Only this.")])
        for text in ("", None, "no titles here\n💬 x"):
            self.assertEqual(D.reply_sections(text), [], repr(text))

    def test_a_screen_read_keeps_only_the_newest_reply(self):
        self.assertEqual(self.kinds(SCREEN, screen=True), [("notes", "- fresh note"), ("verdict", "Fresh verdict.")])
        self.assertEqual(self.kinds("**Notes**\n- n\n\n> quoted\n\n✅ x"), [("notes", "- n\n\n> quoted")])  # a quote in a transcript is text, not a prompt

    def test_a_user_prompt_after_the_last_reply_clears_it_on_screen(self):
        self.assertEqual(D.reply_sections("Verdict\nOld.\n\n> next ask\n", screen=True), [])

    def test_the_tail_section_still_works_the_same(self):
        self.assertEqual(D.tail_section(FULL), None)
        self.assertEqual(D.tail_section(FULL.split("`❖")[0])["kind"], "next")


class Enrich(unittest.TestCase):
    HOST = mock.Mock(local=True)

    def card(self, terms):
        card = {"terminals": [dict(id=i, agent="codex", state="idle") for i in terms], "path": None, "workspace_id": "W", "git": None}
        by_id = {"T1": {"decisions": D.parse(FULL), "tail": None, "sections": D.reply_sections(FULL), "at": 1, "plan": None, "ask_user": None},
                 "T2": {"decisions": None, "tail": D.tail_section("**Verdict**\nNewer.\n\n✅ x"), "sections": D.reply_sections("**Verdict**\nNewer.\n\n✅ x"),
                        "at": 2, "plan": None, "ask_user": None},
                 "T3": {"decisions": None, "tail": None, "sections": [], "at": 3, "plan": None, "ask_user": None}}
        with mock.patch.object(board.C, "screen_facts", side_effect=lambda host, ws, t: by_id[t["id"]]):
            return board.enrich(card, self.HOST, {})

    def test_the_card_carries_the_sections_of_the_tab_that_owns_the_decisions(self):
        card = self.card(["T2", "T1"])
        self.assertEqual([s["kind"] for s in card["sections"]], ["notes", "verdict", "next"])
        self.assertEqual(card["decisions_terminal"], "T1")

    def test_without_decisions_the_tail_tab_provides_them(self):
        card = self.card(["T2", "T3"])
        self.assertEqual([s["text"] for s in card["sections"]], ["Newer."])

    def test_no_sections_is_an_empty_list(self):
        self.assertEqual(self.card(["T3"])["sections"], [])


if __name__ == "__main__":
    unittest.main()

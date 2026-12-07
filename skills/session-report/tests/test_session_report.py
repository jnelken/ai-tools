import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect  # noqa: E402
import render  # noqa: E402


def session(tid, state="idle", title="tab", host="jake1", **extra):
    return {"terminal_id": tid, "state": state, "title": title, "host": host, "agent": "claude",
            "link": f"paradev://v2-workspace/w?terminalId={tid}", "glyph": None, **extra}


class RenderTest(unittest.TestCase):
    def data(self):
        return {"generated_at": "2026-12-07T17:00:00Z", "skipped": [], "warnings": [],
                "sessions": [session("a", "working"), session("b", glyph="🛑"), session("c")]}

    def test_every_session_lands_once_and_bad_ids_are_reported(self):
        report = {"headline": "h", "groups": [
            {"goal": "G1", "sessions": [{"terminal_id": "a", "doing": "x"}, {"terminal_id": "zz"}]},
            {"goal": "G2", "sessions": [{"terminal_id": "a"}, {"terminal_id": "b"}]},
        ]}
        groups, problems = render.merge(self.data(), report)
        placed = [r["terminal_id"] for g in groups for r in g["rows"]]
        self.assertEqual(sorted(placed), ["a", "b", "c"])
        self.assertEqual(groups[-1]["goal"], "Unassigned / unclear")
        self.assertEqual(len(problems), 2)

    def test_summary_counts_and_escaping(self):
        data = self.data()
        data["sessions"][0]["title"] = "<script>x</script>"
        page, summary = render.render(data, {"headline": "a & b", "groups": [
            {"goal": "G", "sessions": [{"terminal_id": t} for t in "abc"]}]})
        self.assertEqual((summary["sessions"], summary["goals"], summary["waiting_on_jake"], summary["working"]),
                         (3, 1, 1, 1))
        self.assertNotIn("<script>x", page)
        self.assertIn("a &amp; b", page)


class CodexTranscriptTest(unittest.TestCase):
    def test_last_user_and_assistant(self):
        rows = [
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                  "content": [{"type": "input_text", "text": "<environment_context>"}]}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "first ask"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "old answer"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "second ask"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                  "content": [{"type": "output_text", "text": "new answer"}]}},
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.addCleanup(Path(f.name).unlink)
        s = collect.codex_summary(f.name)
        self.assertEqual(s["first_prompt"], "first ask")
        self.assertEqual(s["last_user_message"], "second ask")
        self.assertEqual(s["final_message"], "new answer")


if __name__ == "__main__":
    unittest.main()

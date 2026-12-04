import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect


class CollectionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()

    def write(self, relative_path, records):
        path = self.home / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in records))

    def test_direct_only_with_context_and_replay_dedup(self):
        def claude(event, seconds, origin, text, **extra):
            return {"type": "user", "uuid": event, "sessionId": "claude", "cwd": str(self.home),
                    "timestamp": f"2026-12-03T18:00:{seconds:02d}Z", "turnOrigin": origin,
                    "message": {"content": text}, **extra}

        self.write(".claude/projects/repo/claude.jsonl", [
            {"type": "assistant", "message": {"content": "❖ Decisions\n**`B`** Run it"}},
            claude("auto", 1, "task_notification", "Task done"),
            claude("tool", 2, "human", "tool result", sourceToolUseID="123"),
            claude("human", 3, "human", "B?"),
            claude("replay", 4, "human", "B?"),
            claude("handoff", 5, "human", "Handoff: some generated instructions"),
        ])
        self.write(".claude/projects/repo/claude/subagents/agent.jsonl",
                   [claude("sub", 8, "human", "delegated prompt")])

        def codex(text):
            return {"type": "response_item", "timestamp": "2026-12-03T19:00:00Z",
                    "payload": {"type": "message", "role": "user",
                                "content": [{"type": "input_text", "text": text}]}}

        for source in ("cli", "exec"):
            self.write(f".codex/sessions/2026/12/03/{source}.jsonl", [
                {"type": "session_meta", "payload": {"source": source, "id": source}},
                codex('<codex_internal_context source="goal">Continue</codex_internal_context>'),
                codex("Check the live PR"),
            ])
        _, start, end = collect.bounds("2026-12-04T10:13:00-05:00")
        turns, counts = collect.collect(self.home, start, end)
        self.assertEqual([t.message for t in turns], ["B?", "Check the live PR"])
        self.assertIn("Run it", turns[0].preceding)
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(collect.summarize(turns)["weighted_turns"], 3)

    def test_checkout_weight_uses_git_layout(self):
        repo = self.home / "repo"
        wt = self.home / "alternate"
        for args in (("init", "-q", str(repo)),
                     ("-C", str(repo), "-c", "user.name=Audit", "-c", "user.email=audit@example.test",
                      "commit", "-qm", "initial", "--allow-empty"),
                     ("-C", str(repo), "worktree", "add", "--detach", str(wt))):
            subprocess.run(("git", *args), check=True, capture_output=True)
        self.assertEqual(collect.weight(str(repo)), 2)
        self.assertEqual(collect.weight(str(wt)), 1)
        self.assertEqual(collect.weight(str(self.home)), 2)
        self.assertEqual(collect.weight(str(self.home / "missing")), 1)

    def test_window_is_half_open_and_uses_new_york_dates(self):
        older, start, end = collect.bounds("2026-03-12T10:00:00")
        self.assertEqual(start.isoformat(), "2026-03-05T10:00:00-05:00")
        self.assertEqual(end.isoformat(), "2026-03-12T10:00:00-04:00")
        self.assertEqual(older.date().isoformat(), "2026-02-26")
        self.assertEqual(collect.bounds(end.isoformat()), (older, start, end))

    def test_empty_index_is_distinct_from_query_failure(self):
        with patch.object(collect, "run_command", side_effect=[
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 1, "", ""),
        ]):
            _, start, _ = collect.bounds("2026-12-04")
            report = collect.memex_coverage(start)
        self.assertIsNone(report["claude"]["latest_activity"])
        self.assertEqual(report["codex"]["error"], "index query failed")


if __name__ == "__main__":
    unittest.main()

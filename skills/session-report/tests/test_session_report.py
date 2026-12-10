import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hooks"))
import agent_tree  # noqa: E402
import collect  # noqa: E402
import render  # noqa: E402


def session(tid, state="idle", title="tab", host="jake1", **extra):
    return {"terminal_id": tid, "state": state, "title": title, "host": host, "agent": "claude",
            "link": f"paradev://v2-workspace/w?terminalId={tid}", "glyph": None, **extra}


class RenderTest(unittest.TestCase):
    def data(self):
        return {"generated_at": "2026-12-07T17:00:00Z", "skipped": [], "warnings": [],
                "sessions": [session("a", "working"), session("b", glyph="🤷"), session("c")]}

    def test_every_session_lands_once_and_bad_ids_are_reported(self):
        report = {"headline": "h", "groups": [
            {"goal": "G1", "sessions": [{"terminal_id": "a", "doing": "x"}, {"terminal_id": "zz"}]},
            {"goal": "G2", "sessions": [{"terminal_id": "a"}, {"terminal_id": "b"}]},
        ]}
        groups, _, problems = render.merge(self.data(), report)
        placed = [r["terminal_id"] for g in groups for r in g["members"]]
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


    def test_children_nest_under_parent_and_follow_its_goal(self):
        data = self.data()
        data["sessions"][1]["parent_terminal_id"] = "a"
        data["sessions"][2]["parent_terminal_id"] = "b"
        report = {"groups": [{"goal": "G1", "sessions": [{"terminal_id": "a"}]},
                             {"goal": "G2", "sessions": [{"terminal_id": "b"}, {"terminal_id": "c"}]}]}
        groups, kids, _ = render.merge(data, report)
        self.assertEqual([g["goal"] for g in groups], ["G1"])
        self.assertEqual([m["terminal_id"] for m in groups[0]["members"]], ["a", "b", "c"])
        page, _ = render.render(data, report)
        self.assertEqual(page.count('<details class="tree" open>'), 2)


class AgentTreeTest(unittest.TestCase):
    def test_spawn_parsing_and_origin(self):
        out = json.dumps({"workspace": {"id": "W1"}, "terminals": [{"id": "T1"}], "agents": []})
        ev = agent_tree.spawn_event("superset workspaces create --host H --project P --agent claude --prompt x",
                                    out, {"parent_session_id": "S0", "parent_terminal_id": "T0"}, "claude",
                                    "2026-12-07T10:00:00Z")
        self.assertEqual((ev["child_workspace_id"], ev["child_terminal_ids"]), ("W1", ["T1"]))
        self.assertIsNone(agent_tree.spawn_event("paradev workspaces list", out, {}, "claude"))
        self.assertIsNone(agent_tree.spawn_event("paradev agents create --workspace $ws", "error", {}, "claude"))
        agents = agent_tree.spawn_event("paradev agents create --workspace W2 --agent codex",
                                        json.dumps({"kind": "terminal", "sessionId": "T2"}), {}, "codex")
        self.assertEqual((agents["child_workspace_id"], agents["child_terminal_ids"]), ("W2", ["T2"]))

        boot = lambda sid, term, ws, ts, source="startup": {  # noqa: E731
            "event": "boot", "session_id": sid, "terminal_id": term, "workspace_id": ws, "ts": ts, "source": source}
        ws_only = {"event": "spawn", "ts": "2026-12-07T11:00:00Z", "parent_session_id": "S9",
                   "child_workspace_id": "W3", "child_terminal_ids": []}
        tree = agent_tree.Tree([ev, ws_only, boot("S1", "T1", "W1", "2026-12-07T10:00:05Z"),
                                boot("S2", "T5", "W5", "2026-12-07T10:00:05Z"),
                                boot("S3", "T6", "W3", "2026-12-07T11:02:00Z"),
                                boot("S4", "T7", "W3", "2026-12-07T15:00:00Z")])
        self.assertEqual(tree.origin("S1")["parent_session_id"], "S0")
        self.assertEqual(tree.origin("S2")["origin"], "jake")
        self.assertEqual(tree.origin("S3")["parent_session_id"], "S9")
        self.assertEqual(tree.origin("S4")["origin"], "jake")  # opened hours later in the same workspace
        self.assertEqual(tree.origin(None, "T1", None)["origin"], "agent")  # remote row: terminal only
        self.assertEqual(tree.origin("S-old", "T-old", "W-old")["origin"], "unknown")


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

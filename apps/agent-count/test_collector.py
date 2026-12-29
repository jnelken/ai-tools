import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import collector as c


def snapshot(provider="claude", state="working"):
    return {"workspaces": [{"id": "w", "terminals": [
        {"id": "t", "agent": {"id": provider, "state": state}}]}]}


class CollectorTests(unittest.TestCase):
    def test_dead_and_reused_claude_pids_are_not_counted(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            registry = home / ".claude/sessions"
            registry.mkdir(parents=True)
            for pid, state in [(1, "busy"), (2, "waiting"), (3, "idle"), (4, "busy")]:
                (registry / (str(pid) + ".json")).write_text(json.dumps({"pid": pid, "status": state}))
            (registry / "broken.json").write_text("{")
            result = c.claude_group({"1": "claude", "2": "claude", "4": "zsh"}, home)
            self.assertEqual(result, {"provider": "claude", "working": 1, "waiting": 1, "total": 2})

    def test_open_rollout_overrides_stale_hook_and_ignores_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / "rollout-session.jsonl"
            def write_events(events):
                path.write_text("\n".join(json.dumps({"type": "event_msg", "payload": {"type": e}}) for e in events) + "\n")
            processes = {"1": "codex", "2": "codex-code-mode-host"}
            files = "p1\nn%s\np2\nn%s\n" % (path, path)
            write_events(["task_started"])
            self.assertEqual(c.codex_group(processes, home, files)[0]["working"], 1)
            write_events(["task_started", "task_complete"])
            self.assertEqual(c.codex_group(processes, home, files)[0]["working"], 0)
            write_events(["task_started", "turn_aborted"])
            self.assertEqual(c.codex_group(processes, home, files)[0]["working"], 0)
            self.assertEqual(c.codex_group({}, home, files)[0]["total"], 0)

    def test_long_turn_and_chunk_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rollout.jsonl"
            path.write_text(json.dumps({"type": "event_msg", "payload": {"type": "task_started"}}) + "\n" +
                            json.dumps({"type": "response_item", "payload": {"text": "x" * 300000}}) + "\n{partial")
            self.assertEqual(c.rollout_status(path), "active")

    def test_local_sources_are_not_added_twice(self):
        local = [c.group("claude", ["busy", "idle"]), c.group("codex", ["active"])]
        merged = c.merge_local(local, snapshot())
        self.assertEqual(sum(g["working"] for g in merged), 2)
        self.assertEqual(sum(g["total"] for g in merged), 3)
        self.assertEqual(c.merge_local([], snapshot("cursor"))[0]["working"], 1)

    def test_snapshot_deduplicates_terminals_and_excludes_non_agents(self):
        data = snapshot()
        data["workspaces"][0]["terminals"] *= 2
        data["workspaces"][0]["terminals"].append({"id": "shell", "agent": None})
        self.assertEqual(c.snapshot_groups(data)[0]["total"], 1)
        self.assertEqual(c.snapshot_groups(snapshot(state="blocked"))[0]["waiting"], 1)

    def test_unreachable_host_replaces_old_count_and_marks_unknown(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(c, "CACHE", Path(directory)):
            cache = c.CACHE / "hosts.json"
            cache.write_text(json.dumps({"timestamp": time.time() - 31, "hosts": [{"groups": [c.group("claude", ["busy"])]}]}))
            with patch.object(c, "run", return_value=json.dumps([
                {"id": "self", "name": "self", "online": "local"},
                {"id": "remote", "name": "remote", "online": "yes"},
                {"id": "offline", "name": "offline", "online": "no"}])), \
                    patch.object(c, "local_host_id", return_value="self-id"):
                with patch.object(c, "cli_snapshot", side_effect=subprocess.TimeoutExpired("superset", 7)):
                    result = c.remote_hosts("superset")
            self.assertEqual(len(result["hosts"]), 2)
            self.assertTrue(all(h["error"] and not h["groups"] for h in result["hosts"]))
            with patch.object(c, "run", side_effect=AssertionError("Must use fresh cache")):
                self.assertEqual(c.remote_hosts("superset"), result)

    def test_this_mac_listed_as_online_host_is_not_counted_again(self):
        hosts = [{"id": "me", "name": "Jakes-MacBook-Pro", "online": "yes"},
                 {"id": "other", "name": "jake2", "online": "yes"}]
        def fake_run(args):
            return json.dumps({"hostId": "me"} if args[1] == "status" else hosts)
        with tempfile.TemporaryDirectory() as directory, patch.object(c, "CACHE", Path(directory)), \
                patch.object(c, "run", side_effect=fake_run), \
                patch.object(c, "cli_snapshot", return_value=snapshot()) as snap:
            result = c.remote_hosts("superset")
        self.assertEqual([h["name"] for h in result["hosts"]], ["jake2"])
        snap.assert_called_once_with("superset", "other")
        self.assertEqual(result["errors"], [])

    def test_unknown_local_host_id_is_flagged(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(c, "CACHE", Path(directory)), \
                patch.object(c, "run", side_effect=lambda args: (_ for _ in ()).throw(OSError())
                             if args[1] == "status" else "[]"):
            self.assertIn("counted twice", c.remote_hosts("superset")["errors"][0])

    def test_superset_discovery_failure_is_visible(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(c, "CACHE", Path(directory)):
            with patch.object(c, "run", side_effect=OSError("offline")):
                self.assertTrue(c.remote_hosts("superset")["errors"])

    def test_markup_in_host_names_cannot_add_actions(self):
        self.assertNotIn("|", c.safe("host\n| bash=/bin/sh"))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            c.menu({"working": 2, "waiting": 1, "total": 5, "hosts": [], "errors": ["unreachable"]})
        self.assertTrue(output.getvalue().startswith("2 ! |"))


    def test_offline_host_is_listed_once_and_still_flags_coverage(self):
        host = {"name": "jake2", "groups": [], "error": "Offline; activity unknown",
                "timestamp": time.time()}
        with patch.object(c, "collect_local", return_value=([], [], [])), \
                patch.object(c, "remote_hosts", return_value={"hosts": [host], "errors": []}), \
                patch.object(c.shutil, "which", return_value="superset"), \
                patch.object(c, "cli_snapshot", return_value={}), \
                patch.object(c, "read_json", return_value={}):
            data = c.collect()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            c.menu(data)
        self.assertEqual(output.getvalue().count("Offline; activity unknown"), 1)
        self.assertIn(" !", output.getvalue().splitlines()[0])

    def cursor_total(self, sessions, data):
        states = c.cursor_outside(sessions, data)
        rows = c.add_cursor(c.merge_local([], data), states)
        return next((g for g in rows if g["provider"] == "cursor"), None)

    def test_cursor_inside_and_outside_superset_are_added(self):
        inside = snapshot("cursor-composer")
        # Same terminal: once. A second session outside: both. No snapshot: keep all.
        self.assertEqual(self.cursor_total([("t", "active")], inside)["working"], 1)
        self.assertEqual(self.cursor_total([("t", "active"), (None, "active")], inside)["working"], 2)
        self.assertEqual(self.cursor_total([("t", "active"), (None, "idle")], {}),
                         {"provider": "cursor", "working": 1, "waiting": 0, "total": 2})
        self.assertIsNone(self.cursor_total([], {}))

    def test_cursor_run_nested_under_another_agent_still_counts(self):
        self.assertEqual(self.cursor_total([("t", "active")], snapshot("claude"))["working"], 1)

    def test_cursor_kept_when_superset_snapshot_fails(self):
        with patch.object(c, "collect_local", return_value=([], [("t", "active")], [])), \
                patch.object(c, "remote_hosts", return_value={"hosts": [], "errors": []}), \
                patch.object(c.shutil, "which", return_value="superset"), \
                patch.object(c, "cli_snapshot", side_effect=OSError("down")), \
                patch.object(c, "read_json", return_value={}):
            self.assertEqual(c.collect()["working"], 1)

    def test_cursor_processes_exclude_helpers_and_unrelated_agent_binaries(self):
        index = "/u/.local/share/cursor-agent/versions/1/index.js"
        commands = {"1": "/u/.local/bin/agent --use-system-ca %s -p PARADEV_TERMINAL_ID=fake PARADEV_TERMINAL_ID=t A=b" % index,
                    "2": "/opt/other/agent --serve", "4": "/u/.local/bin/agent %s" % index}
        processes = {"1": "agent", "2": "agent", "3": "node", "4": "agent"}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(c, "run", side_effect=lambda args: commands[args[3]]):
            self.assertEqual(c.cursor_sessions(processes, Path(directory)), [("t", "unknown"), (None, "unknown")])

    def test_cursor_turn_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory)
            path = logs / "session-2026-12-29T00-00-00-000Z-7-1.log"
            start, end = ('{"message":"agent_cli.turn.%s"}\n' % e for e in ("start", "outcome"))
            for text, expected in (("", "idle"), (start, "active"), (start + end, "idle"),
                                   (start + end + start, "active")):
                path.write_text(text)
                self.assertEqual(c.cursor_status("7", logs), expected)
            self.assertEqual(c.cursor_status("77", logs), "unknown")


if __name__ == "__main__":
    unittest.main()

"""The Chat tab's engine (engine.py): the claude argv and environment, and every way a call fails."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E  # noqa: E402

SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}}
OK = {"is_error": False, "subtype": "success", "result": "{}", "structured_output": {"reply": "hi"}}


@unittest.skipIf(os.name == "nt", "POSIX only, like the rest of the board")
class Haiku(unittest.TestCase):
    def stub(self, reply=OK, code=0, sleep=0):
        """A stand-in claude that records its argv, env, cwd and stdin, then prints `reply`."""
        d = tempfile.mkdtemp()
        self.record = os.path.join(d, "record.json")
        path = os.path.join(d, "claude")
        with open(path, "w") as f:
            f.write("#!%s\n" % sys.executable)
            f.write("import json, os, sys, time\n")
            f.write("rec = dict(argv=sys.argv[1:], env=dict(os.environ), cwd=os.getcwd(), files=os.listdir('.'), stdin=sys.stdin.read())\n")
            f.write("open(%r, 'w').write(json.dumps(rec))\n" % self.record)
            f.write("time.sleep(%r)\nprint(%r)\nsys.exit(%d)\n" % (sleep, reply if isinstance(reply, str) else json.dumps(reply), code))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        env = mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_CLAUDE_BIN": path})
        env.start()
        self.addCleanup(env.stop)

    def seen(self):
        with open(self.record) as f:
            return json.load(f)

    def test_argv_has_no_tools_settings_or_transcript_and_the_env_no_api_key(self):
        self.stub()
        secrets = {"ANTHROPIC_API_KEY": "sk-x", "ANTHROPIC_BASE_URL": "http://x", "CLAUDE_CODE_SESSION_ID": "s", "GH_TOKEN": "t"}
        with mock.patch.dict(os.environ, secrets):
            self.assertEqual(E.haiku("sys", "the prompt", SCHEMA), {"reply": "hi"})
        rec = self.seen()
        argv = rec["argv"]
        for flag, value in (("--model", "haiku"), ("--tools", ""), ("--setting-sources", ""), ("--system-prompt", "sys"),
                            ("--output-format", "json")):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        for flag in ("-p", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
            self.assertIn(flag, argv)
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), SCHEMA)
        self.assertNotIn("the prompt", argv)
        self.assertEqual(rec["stdin"], "the prompt")
        self.assertFalse([k for k in rec["env"] if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "GH_"))])
        self.assertTrue(rec["env"]["USER"])
        self.assertIn(E.SANDBOX_PREFIX, rec["cwd"])
        self.assertEqual(rec["files"], [])
        self.assertFalse(os.path.exists(rec["cwd"]), "the sandbox is removed")

    def test_user_is_filled_in_when_launchd_leaves_it_out(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = E.child_env()
        self.assertTrue(env["USER"] and env["HOME"] and env["LOGNAME"])

    def test_every_failure_raises(self):
        for name, kw in (("is_error with subtype success", dict(reply=dict(OK, is_error=True, result="Login expired"))),
                         ("exit code", dict(code=1)), ("no JSON", dict(reply="nope")),
                         ("no structured output", dict(reply={"is_error": False, "result": "{}"}))):
            self.stub(**kw)
            with self.assertRaises(E.EngineError, msg=name):
                E.haiku("s", "u", SCHEMA)

    def test_timeout(self):
        self.stub(sleep=20)
        with mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_TIMEOUT_S": "1"}):
            with self.assertRaisesRegex(E.EngineError, "timed out"):
                E.haiku("s", "u", SCHEMA)

    def test_missing_binary(self):
        with mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_CLAUDE_BIN": "/no/such/claude"}):
            with self.assertRaisesRegex(E.EngineError, "couldn't start"):
                E.haiku("s", "u", SCHEMA)


class Selection(unittest.TestCase):
    def test_forced_then_dry_run_then_saved(self):
        with mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_ENGINE": "haiku", "SSWT_BOARD_DRY_RUN": "1"}):
            self.assertEqual(E.selected(), "haiku")
        with mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_ENGINE": "", "SSWT_BOARD_DRY_RUN": "1"}):
            self.assertEqual(E.selected("haiku"), "fake")
        with mock.patch.dict(os.environ, {"SSWT_BOARD_CHAT_ENGINE": "", "SSWT_BOARD_DRY_RUN": "0"}):
            self.assertEqual((E.selected(), E.selected("luna"), E.selected("fake")), ("haiku", "haiku", "haiku"))

    def test_luna_is_registered_but_hidden(self):
        self.assertIn("luna", E.ENGINES)
        self.assertNotIn("luna", E.VISIBLE)
        with self.assertRaises(E.EngineError):
            E.ask("luna", "s", "u", SCHEMA)


if __name__ == "__main__":
    unittest.main()

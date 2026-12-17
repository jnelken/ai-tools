"""Offline tests for resolve-model.py against a fake `codex` on PATH.

Run: python3 -m unittest discover -s ~/.ai-tools/skills/peer-review/scripts
"""
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resolve-model.py")

# Answers initialize and model/list, then stays alive until stdin closes, the
# way the real app server does.
FAKE_SERVER = textwrap.dedent(
    """\
    import json, sys
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("method") == "initialize":
            result = {}
        elif message.get("method") == "model/list":
            result = {"data": [{"model": m} for m in MODELS]}
        else:
            continue
        print(json.dumps({"id": message["id"], "result": result}), flush=True)
    """
)


def resolve(models, launcher, *args):
    """Run the resolver with a fake `codex`; `launcher` is the shell line that starts the server."""
    with tempfile.TemporaryDirectory() as bin_dir:
        server = os.path.join(bin_dir, "fake-server.py")
        with open(server, "w") as handle:
            handle.write(f"MODELS = {models!r}\n{FAKE_SERVER}")
        codex = os.path.join(bin_dir, "codex")
        with open(codex, "w") as handle:
            handle.write(f"#!/bin/bash\n{launcher.format(python=sys.executable, server=server)}\n")
        os.chmod(codex, os.stat(codex).st_mode | stat.S_IXUSR)
        env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"])
        # A hang shows up as TimeoutExpired, well inside the lookup's own limit.
        return subprocess.run(
            [sys.executable, SCRIPT, *(args or ("gpt-latest-sol",))],
            env=env, capture_output=True, text=True, timeout=10,
        )


@unittest.skipIf(os.name == "nt", "fake codex is a bash script")
class ResolveModel(unittest.TestCase):
    MODELS = ["gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-5.6-sol"]

    def test_picks_newest_sol(self):
        result = resolve(self.MODELS, 'exec "{python}" "{server}"')
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "gpt-6.2-sol"), result.stderr)

    def test_claude_tiers_use_newest_supported_family(self):
        models = self.MODELS + ["gpt-6.1-terra", "gpt-6.10-terra", "gpt-6.2-terra", "gpt-6-luna"]
        for claude, codex in (("claude-opus-5-5", "gpt-6.2-sol"),
                              ("claude-sonnet-5-5", "gpt-6.10-terra"),
                              ("claude-haiku-4-5", "gpt-6-luna")):
            with self.subTest(model=claude):
                result = resolve(models, 'exec "{python}" "{server}"', "--claude-model", claude)
                self.assertEqual((result.returncode, result.stdout.strip()), (0, codex), result.stderr)

    def test_returns_when_codex_is_a_wrapper_that_does_not_exec(self):
        # Superset's wrapper runs the real binary as a child and starts a
        # background watcher; killing only the wrapper used to hang the lookup.
        launcher = 'sleep 30 &\n"{python}" "{server}"\nexit $?'
        result = resolve(self.MODELS, launcher)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "gpt-6.2-sol"), result.stderr)

    def test_no_current_sol_is_an_error(self):
        result = resolve(["gpt-5.6-sol", "gpt-6.2-astra"], 'exec "{python}" "{server}"')
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not resolve gpt-latest-sol", result.stderr)


if __name__ == "__main__":
    unittest.main()

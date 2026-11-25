"""Exercise the POSIX CLI wrapper with temporary scripts, HOME and logs."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

RUN_SH = Path(__file__).resolve().parents[1] / "run.sh"


class RunShTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="merge-batch-wrapper-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script_dir = self.root / "scripts with spaces"
        self.script_dir.mkdir()
        self.runner = self.script_dir / "run.sh"
        shutil.copyfile(RUN_SH, self.runner)
        (self.script_dir / "merge_batch.py").write_text(
            "import json, sys\nprint('ARGV ' + json.dumps(sys.argv[1:]), flush=True)\n"
            "print('STDERR line', file=sys.stderr)\nsys.exit(7)\n", encoding="utf-8")
        self.home = self.root / "home"
        automation = self.home / ".ai-tools/bin/script-automation"
        automation.parent.mkdir(parents=True)
        automation.write_text('#!/bin/sh\necho "AUTOMATION $*"\n', encoding="utf-8")
        automation.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home))
        self.log = self.home / ".claude/automations/internal-tools-merge-batch/logs/merge_batch.log"

    def invoke(self, *args):
        return subprocess.run(["sh", str(self.runner), *args], cwd=self.root,
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_non_tty_cli_prints_and_appends_log_preserving_python_exit_code(self):
        for args in (("--status",), ("--dry-run", "--now"), ("enqueue", "12")):
            with self.subTest(args=args):
                result = self.invoke(*args)
                line = "ARGV " + json.dumps(list(args))
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertIn(line, result.stdout)
                self.assertIn("STDERR line", result.stdout)
                self.assertEqual(result.stderr, "")
                self.assertIn(line, self.log.read_text())
        self.assertEqual(self.log.read_text().count("STDERR line"), 3)

    def test_no_args_uses_script_automation(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "AUTOMATION internal-tools-merge-batch merge_batch.py\n")
        self.assertFalse(self.log.exists())

    def test_shell_syntax(self):
        result = subprocess.run(["sh", "-n", str(self.runner)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

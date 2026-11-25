"""The release entry point preserves merge-now timing and dry-run flags."""

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "release", Path(__file__).resolve().parents[3] / "skills/release/scripts/release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def test_merge_now_argv_and_exit_status(self):
        for dry in (False, True):
            with self.subTest(dry=dry), patch.dict(os.environ, USER="jake"), \
                    patch.object(release.os.path, "exists", return_value=True) as exists, \
                    patch.object(release.subprocess, "run", return_value=subprocess.CompletedProcess([], 7)) as run:
                flags = ["--merge-now"] + (["--dry-run"] if dry else [])
                self.assertEqual(release.main(flags), 7)
                run.assert_called_once_with([release.MERGE_RUN, "--now"] + (["--dry-run"] if dry else []))
                exists.assert_called_once_with(release.MERGE_RUN)

    def test_merge_now_on_jake2_exits_three_without_running(self):
        for dry in (False, True):
            with self.subTest(dry=dry), patch.dict(os.environ, USER="jake2"), \
                    patch.object(release.os.path, "exists", return_value=True), \
                    patch.object(release.subprocess, "run") as run, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(release.main(["--merge-now"] + (["--dry-run"] if dry else [])), 3)
                run.assert_not_called()

    def test_missing_merge_runner_exits_four_without_running(self):
        with patch.dict(os.environ, USER="jake"), patch.object(release.os.path, "exists", return_value=False), \
                patch.object(release.subprocess, "run") as run, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(release.main(["--merge-now"]), 4)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_batch  # noqa: E402


class SlackPostDetailTests(unittest.TestCase):
    def run_with_stderr(self, stderr):
        logged = []
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "post.mjs"
            script.write_text("")
            done = subprocess.CompletedProcess([], 1, stdout="", stderr=stderr)
            with patch.object(daily_batch, "slackagent_script", return_value=script), \
                 patch.object(daily_batch.shutil, "which", return_value="/usr/bin/node"), \
                 patch.object(daily_batch.subprocess, "run", return_value=done), \
                 patch.object(daily_batch.shared, "log", side_effect=logged.append):
                self.assertFalse(daily_batch.post_slack_summary(Path(temp)))
        return logged[-1]

    def test_missing_token_names_the_cause(self):
        line = self.run_with_stderr("at x (y.mjs:3)\nError: SLACK_BOT_TOKEN is not set\n    at z\n")
        self.assertEqual(line, "Slackagent batch post failed: Error: SLACK_BOT_TOKEN is not set")

    def test_roadmap_slack_error_still_wins(self):
        line = self.run_with_stderr("Error: Roadmap Slack channel missing\nError: other\n")
        self.assertEqual(line, "Slackagent batch post failed: Error: Roadmap Slack channel missing")


if __name__ == "__main__":
    unittest.main()

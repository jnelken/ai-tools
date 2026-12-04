import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reap-remote-head.py"
SPEC = importlib.util.spec_from_file_location("reap_remote_head", SCRIPT)
reap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reap)

REPO = "owner/repo"
BRANCH = "jake/topic"
REF = f"refs/heads/{BRANCH}"
SHA = "a" * 40


class GitHubGates(unittest.TestCase):
    def setUp(self):
        side = {"repo": {"full_name": REPO}, "ref": BRANCH, "sha": SHA}
        self.pr = {"number": 1, "merged": True, "head": side, "base": dict(side, ref="main")}
        self.repo = {"full_name": REPO, "default_branch": "main"}
        self.branch = {"name": BRANCH, "commit": {"sha": SHA}, "protected": False}
        self.rules = []
        self.head_pages = [[]]
        self.base_pages = [[]]

    def api(self, path, *, paginate=False):
        if path.endswith("/pulls/1"):
            return self.pr
        if "/rules/" in path:
            return self.rules
        if "/branches/" in path:
            return self.branch
        if "/pulls?" in path:
            self.assertTrue(paginate)
            return self.head_pages if "&head=" in path else self.base_pages
        self.assertEqual(path, f"repos/{REPO}")
        return self.repo

    def verify(self, live=SHA):
        with patch.object(reap, "api", self.api), patch.object(reap, "advertised_head", return_value=live):
            return reap.verify(REPO, 1, "unused")

    def test_verified_and_absent(self):
        self.assertEqual(self.verify(), (REF, SHA))
        self.assertIsNone(self.verify(live=None))

    def test_moved_head(self):
        with self.assertRaisesRegex(reap.Kept, "moved"):
            self.verify(live="b" * 40)

    def test_fork_default_and_protected_heads_are_kept(self):
        self.pr["head"]["repo"] = {"full_name": "another/repo"}
        with self.assertRaisesRegex(reap.Kept, "same repository"):
            self.verify()
        self.pr["head"]["repo"] = {"full_name": REPO}
        self.repo["default_branch"] = BRANCH
        with self.assertRaisesRegex(reap.Kept, "default branch"):
            self.verify()
        self.repo["default_branch"] = "main"
        self.branch["protected"] = True
        with self.assertRaisesRegex(reap.Kept, "protection"):
            self.verify()
        self.branch["protected"] = False
        self.rules = [{"type": "deletion"}]
        with self.assertRaisesRegex(reap.Kept, "deletion rule"):
            self.verify()

    def test_open_prs_and_incomplete_lookups_keep_ref(self):
        self.head_pages = [[], [{"number": 2}]]
        with self.assertRaisesRegex(reap.Kept, "uses the branch as head"):
            self.verify()
        self.head_pages, self.base_pages = [[]], [[{"number": 3}]]
        with self.assertRaisesRegex(reap.Kept, "uses the branch as base"):
            self.verify()
        self.base_pages = []
        with self.assertRaisesRegex(reap.Kept, "incomplete open PR lookup"):
            self.verify()


class LeasedDeletion(unittest.TestCase):
    def test_moves_after_check_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, remote = (Path(directory) / name for name in ("repo", "remote.git"))

            def git(*args):
                return subprocess.run(("git", *args), check=True, capture_output=True, text=True)

            git("init", "-q", "--bare", str(remote))
            git("init", "-q", str(repo))
            for message in ("first", "second"):
                git("-C", str(repo), "-c", "user.name=Audit", "-c", "user.email=audit@example.test",
                    "commit", "-q", "--allow-empty", "-m", message)
                git("-C", str(repo), "push", str(remote), f"HEAD:{REF}")
                if message == "first":
                    verified = reap.advertised_head(str(remote), REF)
            with self.assertRaisesRegex(reap.Kept, "leased deletion rejected"):
                reap.delete_ref(str(remote), REF, verified)
            moved = reap.advertised_head(str(remote), REF)
            self.assertNotEqual(verified, moved)
            self.assertEqual(reap.delete_ref(str(remote), REF, moved), "deleted")
            self.assertIsNone(reap.advertised_head(str(remote), REF))

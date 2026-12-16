import datetime, os, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import cards, limits  # noqa: E402

TEXT = "# Accepted limits\nExpires: 2027-01-31\n\n## Haiku only\nCovers: lab runs\nWhy: cost\n"
TODAY = datetime.date(2026, 12, 16)


class LimitsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        p = mock.patch.object(cards, "APPROVALS", os.path.join(self.root, "a.json"))
        p.start()
        self.addCleanup(p.stop)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(os.path.join(self.repo, "tests", "cards"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.file = os.path.join(self.repo, "tests", limits.NAME)
        self.card = os.path.join(self.repo, "tests", "cards", "t.md")

    def write(self, text=TEXT):
        with open(self.file, "w") as f:
            f.write(text)

    def test_no_file(self):
        self.assertEqual(limits.load(self.card), (None, None, None))

    def test_expiry_required_and_checked(self):
        self.assertEqual(limits.status(self.file, "## Haiku only\nCovers: x", TODAY), "no_expiry")
        self.assertEqual(limits.status(self.file, TEXT.replace("2027-01-31", "2026-12-01"), TODAY), "expired")
        self.assertEqual(limits.status(self.file, TEXT, TODAY), "unapproved")

    def test_approval_kept_until_edited(self):
        self.write()
        limits.record(self.file, TEXT)
        self.assertEqual(limits.status(self.file, TEXT, TODAY), "approved")
        self.assertEqual(limits.status(self.file, TEXT + "\n## Hooks off\nCovers: all", TODAY), "unapproved")

    def test_expired_approval_is_not_used(self):
        self.write()
        limits.record(self.file, TEXT)
        self.assertEqual(limits.status(self.file, TEXT, datetime.date(2027, 2, 1)), "expired")

    def test_load_finds_the_cards_project_file(self):
        self.write()
        f, text, _ = limits.load(self.card)
        self.assertEqual((f, text), (self.file, TEXT))
        self.assertEqual(limits.load(os.path.join(cards.FALLBACK_DIR, "t.md")), (None, None, None))

    def test_worktrees_share_one_approval(self):
        git = lambda *a: subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        wt = os.path.join(self.root, "wt")
        git("worktree", "add", "-q", wt)
        os.makedirs(os.path.join(wt, "tests"))
        other = os.path.join(wt, "tests", limits.NAME)
        self.write()
        limits.record(self.file, TEXT)
        self.assertEqual(limits.status(other, TEXT, TODAY), "approved")


if __name__ == "__main__":
    unittest.main()

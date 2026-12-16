import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import cards  # noqa: E402

FULL = "\n".join(f"## {h}\ntext" for h in cards.SECTIONS)


class CardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "approvals.json")
        patcher = mock.patch.object(cards, "APPROVALS", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_ref_from_bash_token(self):
        r = cards.card_ref("Bash", {"command": "TESTCARD=tests/cards/a.md python3 bench.py"}, "/proj")
        self.assertEqual(r, "/proj/tests/cards/a.md")

    def test_ref_from_agent_prompt(self):
        r = cards.card_ref("Agent", {"prompt": "Do the run.\nTest card: /proj/tests/cards/b.md\nGo."}, "/x")
        self.assertEqual(r, "/proj/tests/cards/b.md")

    def test_ref_from_workflow_script(self):
        r = cards.card_ref("Workflow", {"script": "// Test card: /proj/tests/cards/w.md\nexport const meta = {}"}, "/x")
        self.assertEqual(r, "/proj/tests/cards/w.md")

    def test_no_ref_returns_none(self):
        self.assertIsNone(cards.card_ref("Bash", {"command": "python3 bench.py"}, "/proj"))
        # a note that only mentions the prefix is not a card (it blocked a notes edit as card ",")
        self.assertIsNone(cards.card_ref("Bash", {"command": "cat >> NOTES.md <<'E'\nsteps without TESTCARD=, so\nE"}, "/p"))
        r = cards.card_ref("Bash", {"command": "echo TESTCARD=, && TESTCARD=tests/cards/a.md python3 b.py"}, "/p")
        self.assertEqual(r, "/p/tests/cards/a.md")

    def test_card_dir_git_and_fallback(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(repo, ".git"))
        os.makedirs(os.path.join(repo, "sub"))
        self.assertEqual(cards.card_dir(os.path.join(repo, "sub")), os.path.join(repo, "tests", "cards"))
        self.assertEqual(cards.card_dir("/"), cards.FALLBACK_DIR)

    def test_invalid_location_rejected(self):
        self.assertTrue(cards.valid_location("/p/tests/cards/x.md"))
        self.assertTrue(cards.valid_location(os.path.join(cards.FALLBACK_DIR, "x.md")))
        self.assertFalse(cards.valid_location("/p/notes/x.md"))
        self.assertFalse(cards.valid_location("/p/tests/cards/x.txt"))

    def test_approval_roundtrip(self):
        self.assertFalse(cards.is_approved("/p/tests/cards/a.md", FULL, "sess1"))
        cards.record_approval("/p/tests/cards/a.md", FULL, "sess1")
        self.assertTrue(cards.is_approved("/p/tests/cards/a.md", FULL, "sess1"))

    def test_edit_after_approval_not_approved(self):
        cards.record_approval("/p/tests/cards/a.md", FULL, "sess1")
        self.assertFalse(cards.is_approved("/p/tests/cards/a.md", FULL + "\nchanged", "sess1"))

    def test_approval_is_per_session(self):
        cards.record_approval("/p/tests/cards/a.md", FULL, "sess1")
        self.assertFalse(cards.is_approved("/p/tests/cards/a.md", FULL, "sess2"))
        self.assertTrue(cards.approved_before("/p/tests/cards/a.md", FULL, "sess2"))
        self.assertFalse(cards.approved_before("/p/tests/cards/a.md", FULL, "sess1"))  # same session: not "before"
        self.assertFalse(cards.approved_before("/p/tests/cards/a.md", FULL + "x", "sess2"))  # edited since

    def test_old_path_only_approvals_no_longer_count(self):
        with open(cards.APPROVALS, "w") as f:
            f.write('{"/p/tests/cards/a.md": {"sha256": "%s", "session": "old"}}' % cards.card_hash(FULL))
        self.assertFalse(cards.is_approved("/p/tests/cards/a.md", FULL, "old"))
        self.assertTrue(cards.approved_before("/p/tests/cards/a.md", FULL, "new"))

    def test_edited_since_approval(self):
        self.assertFalse(cards.edited_since_approval("/p/tests/cards/a.md", FULL, "sess1"))  # never approved
        cards.record_approval("/p/tests/cards/a.md", FULL, "sess1")
        self.assertFalse(cards.edited_since_approval("/p/tests/cards/a.md", FULL, "sess1"))
        self.assertTrue(cards.edited_since_approval("/p/tests/cards/a.md", FULL + "\nchanged", "sess1"))

    def test_corrupt_approvals_file_is_empty(self):
        with open(self.state, "w") as f:
            f.write("[1, 2]")
        self.assertFalse(cards.is_approved("/p/tests/cards/a.md", FULL, "sess1"))

    def test_same_project(self):
        self.assertTrue(cards.same_project("/p/tests/cards/a.md", "/p/src"))
        self.assertFalse(cards.same_project("/p/tests/cards/a.md", "/other"))
        self.assertTrue(cards.same_project(os.path.join(cards.FALLBACK_DIR, "a.md"), "/"))

    def test_worktrees_of_one_repo_are_one_project(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            main, wt, other = (os.path.join(t, n) for n in ("main", "wt", "other"))
            git = lambda *a, cwd=main: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
            os.makedirs(main); os.makedirs(other)
            git("init", "-q")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
            git("worktree", "add", "-q", wt)
            git("init", "-q", cwd=other)
            card = os.path.join(wt, "tests", "cards", "a.md")
            self.assertTrue(cards.same_project(card, main))  # card in a worktree, command in the main checkout
            self.assertTrue(cards.same_project(os.path.join(main, "tests", "cards", "a.md"), wt))
            self.assertFalse(cards.same_project(card, other))  # a different repo
            # a folder that only claims to be a worktree (a hand-written .git file) is not part of the repo
            fake = os.path.join(t, "fake")
            os.makedirs(fake)
            with open(os.path.join(fake, ".git"), "w") as f:
                f.write(f"gitdir: {main}/.git/worktrees/wt\n")
            self.assertIsNone(cards._repo_id(fake))
            self.assertFalse(cards.same_project(os.path.join(main, "tests", "cards", "a.md"), fake))

    def test_missing_sections(self):
        self.assertEqual(cards.missing_sections(FULL), [])
        self.assertEqual(cards.missing_sections("## Goal\nx"), cards.SECTIONS[1:])


if __name__ == "__main__":
    unittest.main()

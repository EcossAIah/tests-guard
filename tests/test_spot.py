import os, sys, unittest, urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import spot  # noqa: E402


def answers(st, ic):
    return {"answers": {"starts_test": {"probabilities": {"yes": st, "no": 1 - st}},
                        "installs_candidate": {"probabilities": {"yes": ic, "no": 1 - ic}}}}


class CloudOnlyTest(unittest.TestCase):
    """Default since 2026-11-13: no local d1; every command off the skip list goes to the cloud check."""

    def test_default_is_cloud_only(self):
        self.assertFalse(spot.LOCAL_SCREEN)

    def test_non_skip_command_flags_without_d1(self):
        with mock.patch("spot._post") as p:
            r = spot.spot("Bash", {"command": "herdr agent start codex"})
        self.assertTrue(r["flag"])
        self.assertEqual(r["skipped"], "cloud-only")
        p.assert_not_called()

    def test_skip_list_still_skips(self):
        with mock.patch("spot._post") as p:
            r = spot.spot("Bash", {"command": "ls -la"})
        self.assertFalse(r["flag"])
        p.assert_not_called()


class SpotTest(unittest.TestCase):
    """The local d1 screen, kept behind LOCAL_SCREEN = True."""

    def setUp(self):
        p = mock.patch.object(spot, "LOCAL_SCREEN", True)
        p.start()
        self.addCleanup(p.stop)

    def test_agent_always_flags(self):
        with mock.patch("spot._post") as p:
            r = spot.spot("Agent", {"prompt": "research things"})
        self.assertTrue(r["flag"])
        self.assertEqual(r["skipped"], "subagent")
        p.assert_not_called()

    def test_below_thresholds_allows(self):
        with mock.patch("spot._post", return_value=answers(0.59, 0.69)):
            r = spot.spot("Bash", {"command": "python3 notes.py", "description": "notes"})
        self.assertFalse(r["flag"])
        self.assertAlmostEqual(r["starts_test"], 0.59)

    def test_starts_test_flags(self):
        with mock.patch("spot._post", return_value=answers(0.6, 0.0)):
            self.assertTrue(spot.spot("Bash", {"command": "python bench.py"})["flag"])

    def test_install_flags(self):
        with mock.patch("spot._post", return_value=answers(0.0, 0.7)):
            self.assertTrue(spot.spot("Bash", {"command": "uv tool install basic-memory"})["flag"])

    def test_ollama_down_fails_open(self):
        with mock.patch("spot._post", side_effect=urllib.error.URLError("refused")):
            r = spot.spot("Bash", {"command": "python bench.py"})
        self.assertFalse(r["flag"])
        self.assertTrue(r["skipped"].startswith("ollama"))

    def test_safe_list_skips_d1(self):
        for cmd in ("ls -la", "git status && git diff", "cat a.txt | grep x | wc -l", "rtk git log -5", "sed -n 1,20p f.py",
                    "find . -name '*.md'", "ls 2>&1 | head",
                    "for f in *.json; do wc -l $f; done", "if [ -f a ]; then cat a; else echo none; fi",
                    "# look\nls -la", "while read l; do echo $l; done < f", "ps aux | grep ollama", "rm -f out.txt"):
            with mock.patch("spot._post") as p:
                r = spot.spot("Bash", {"command": cmd})
            self.assertFalse(r["flag"], cmd)
            self.assertTrue(r.get("safe_list"), cmd)
            p.assert_not_called()

    def test_anything_that_runs_programs_still_goes_to_d1(self):
        for cmd in ("python3 bench.py", "ls && python3 bench.py", "ls & python3 bench.py", "TESTCARD=c.md ls",
                    "cat $(python3 x.py)", "echo `./run.sh`", "find . -exec python3 {} \\;", "ls | xargs python3",
                    "git clone https://x/y", "git -C x status", "cat <<EOF | python3\nx\nEOF", "brew install tailscale",
                    "./bench.sh", "rg --pre ./x foo", "",
                    # holes found in the 2026-11-04 audit
                    "./ls", "/tmp/x/cat a", "find . $X", "git diff $OPTS", "git diff --ext-diff", "git grep -O foo",
                    "git " + "commit -m x", "git add .", "ls *(e:'python3 b.py':)", "cat =(python3 b.py)", "echo ${(e)X}",
                    "for f in *.py; do python3 $f; done", "if python3 b.py; then ls; fi", "while ./run.sh; do sleep 1; done",
                    "cp tool /usr/local/bin/", "time ls", "curl -s localhost:8080", "awk 'BEGIN{system(\"x\")}'",
                    "! python3 b.py", "ls | sh", "echo x | zsh", "sort --compress-program=./b x"):
            with mock.patch("spot._post", return_value=answers(0.1, 0.1)) as p:
                spot.spot("Bash", {"command": cmd})
            p.assert_called_once()

    def test_action_text_capped(self):
        with mock.patch("spot._post", return_value=answers(0.1, 0.1)) as p:
            spot.spot("Bash", {"command": "x" * 10000, "description": "d"})
        action = p.call_args[0][0]["state"]["action"]
        self.assertLessEqual(action.split("content:\n", 1)[1].__len__(), 2000)

    def test_keeps_model_loaded_and_waits_for_cold_start(self):
        with mock.patch("spot._post", return_value=answers(0.1, 0.1)) as p:
            spot.spot("Bash", {"command": "python3 notes.py"})
        self.assertEqual(p.call_args[0][0]["keep_alive"], "30m")
        self.assertGreaterEqual(spot.TIMEOUT, 15)

    def test_workflow_always_flags_and_text_from_script(self):
        r = spot.spot("Workflow", {"script": "export const meta = {name: 'retrieval-test'}"})
        self.assertTrue(r["flag"])
        self.assertIn("retrieval-test", spot.action_text("Workflow", {"script": "export const meta = {name: 'retrieval-test'}"}))

    def test_workflow_text_from_script_path(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write("export const meta = {name: 'bench-from-file'}")
        try:
            self.assertIn("bench-from-file", spot.action_text("Workflow", {"scriptPath": f.name}))
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()

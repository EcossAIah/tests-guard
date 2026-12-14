import os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import evidence  # noqa: E402


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


class EvidenceTest(unittest.TestCase):
    def test_redacts_env_assignments(self):
        out = evidence.redact('SM_KEY="abc123secret" python run.py; export OPENROUTER_API_KEY=xyz789')
        self.assertNotIn("abc123secret", out)
        self.assertNotIn("xyz789", out)
        self.assertIn("[REDACTED]", out)
        self.assertIn("python run.py", out)

    def test_redacts_json_and_flag_and_url_secrets(self):
        out = evidence.redact('{"password": "hunter2", "api_key": "abcd1234"} --api-key flagval9 postgres://bob:pw777@db:5432/x')
        for secret in ("hunter2", "abcd1234", "flagval9", "pw777"):
            self.assertNotIn(secret, out)
        self.assertIn("postgres://", out)

    def test_redacts_bearer_and_sk(self):
        out = evidence.redact("curl -H 'Authorization: Bearer tok_live_123' ; key sk-or-v1-aaaabbbbcccc")
        self.assertNotIn("tok_live_123", out)
        self.assertNotIn("sk-or-v1-aaaabbbbcccc", out)

    def test_reads_named_script(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "run.py"), "RECALL_ENABLED = False\n")
            out = evidence.collect("Bash", {"command": f"cd {d} && python3 run.py"}, "/", "")
        self.assertIn("RECALL_ENABLED = False", out)

    def test_skips_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, ".env"), "PLAIN_VALUE_SHOULD_NOT_APPEAR\n")
            write(os.path.join(d, "api_key.json"), '{"v": "ALSO_HIDDEN"}')
            out = evidence.collect("Bash", {"command": "cat .env api_key.json"}, d, "")
        self.assertNotIn("PLAIN_VALUE_SHOULD_NOT_APPEAR", out)
        self.assertNotIn("ALSO_HIDDEN", out)

    def test_reads_card_evidence_files(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config.toml")
            write(cfg, "[recall]\nenabled = false\n")
            card = f"## Goal\nx\n## Evidence files\n- {cfg}\n"
            out = evidence.collect("Bash", {"command": "echo hi"}, d, card)
        self.assertIn("enabled = false", out)

    def test_redact_is_fast_on_long_text(self):
        import time
        t = time.time()
        evidence.redact("x" * 60000 + " TOKEN=abc")
        self.assertLess(time.time() - t, 0.2)

    def test_caps_total_size(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("a.py", "b.py"):
                write(os.path.join(d, n), "x" * 30000)
            out = evidence.collect("Bash", {"command": "python3 a.py b.py"}, d, "")
        self.assertLessEqual(len(out), evidence.MAX_CHARS)


if __name__ == "__main__":
    unittest.main()

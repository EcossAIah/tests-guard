"""Key and model lookup order, and path overrides."""
import importlib, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "guards"))
import config  # noqa: E402

CLEAN = {k: "" for k in ("CLAUDE_PLUGIN_OPTION_OPENROUTER_API_KEY", "OPENROUTER_API_KEY", "TESTS_GUARD_MODEL",
                         "CLAUDE_PLUGIN_OPTION_DECISION_MODEL", "TESTS_GUARD_STATE", "TESTS_GUARD_CARDS")}


class Config(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.own, self.dg = os.path.join(d, "own.env"), os.path.join(d, "dg.env")
        self.env = {**CLEAN, "TESTS_GUARD_ENV_FILE": self.own, "DECISION_GUARD_ENV_FILE": self.dg}

    def load(self, **extra):
        with mock.patch.dict(os.environ, {**self.env, **extra}):
            return importlib.reload(config)

    def tearDown(self):
        importlib.reload(config)

    def key(self, **extra):
        c = self.load(**extra)
        with mock.patch.dict(os.environ, {**self.env, **extra}):
            return c.api_key()

    def test_key_order(self):
        self.assertIsNone(self.key())
        self.assertEqual(self.key(OPENROUTER_API_KEY="env"), "env")
        open(self.dg, "w").write("OPENROUTER_API_KEY=dg\n")
        self.assertEqual(self.key(OPENROUTER_API_KEY="env"), "dg")  # an env file beats the shell's general key
        open(self.own, "w").write('OPENROUTER_API_KEY="own"\n')
        self.assertEqual(self.key(OPENROUTER_API_KEY="env"), "own")
        self.assertEqual(self.key(CLAUDE_PLUGIN_OPTION_OPENROUTER_API_KEY="plugin"), "plugin")

    def test_model(self):
        self.assertEqual(self.load().MODEL, config.DEFAULT_MODEL)
        self.assertEqual(self.load(CLAUDE_PLUGIN_OPTION_DECISION_MODEL="a/b").MODEL, "a/b")
        self.assertEqual(self.load(CLAUDE_PLUGIN_OPTION_DECISION_MODEL="a/b", TESTS_GUARD_MODEL="c/d").MODEL, "c/d")

    def test_paths(self):
        c = self.load(TESTS_GUARD_STATE="/tmp/x/.tests-guard", TESTS_GUARD_CARDS="~/cards")
        self.assertEqual(c.STATE, "/tmp/x/.tests-guard")
        self.assertEqual(c.FALLBACK_CARDS, os.path.expanduser("~/cards"))


if __name__ == "__main__":
    unittest.main()

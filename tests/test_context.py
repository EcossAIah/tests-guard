import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import context  # noqa: E402


def line(role, content):
    return json.dumps({"type": role, "message": {"role": role, "content": content}})


def text(t):
    return {"type": "text", "text": t}


def tool(tid):
    return {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "x"}}


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.main = os.path.join(self.tmp.name, "sess1.jsonl")

    def write(self, path, rows):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("\n".join(rows) + "\n")

    def test_only_assistant_text_newest_last(self):
        self.write(self.main, [line("user", "USER WORDS okay"), line("assistant", [text("first plan")]),
                               line("user", "ok"), line("assistant", [text("I will install Tailscale for herdr")])])
        out = context.agent_messages(self.main)
        self.assertNotIn("USER WORDS", out)
        self.assertTrue(out.rstrip().endswith("I will install Tailscale for herdr"))
        self.assertIn("first plan", out)

    def test_keeps_last_messages_within_cap(self):
        self.write(self.main, [line("assistant", [text("old %d " % i + "y" * 900)]) for i in range(10)])
        out = context.agent_messages(self.main, max_chars=2000)
        self.assertLessEqual(len(out), 2000)
        self.assertIn("old 9", out)
        self.assertNotIn("old 0", out)

    def test_stops_at_tool_use(self):
        self.write(self.main, [line("assistant", [text("before"), tool("t1")]), line("assistant", [text("after")])])
        out = context.agent_messages(self.main, upto_tool_use_id="t1")
        self.assertIn("before", out)
        self.assertNotIn("after", out)

    def test_subagent_reads_own_transcript(self):
        self.write(self.main, [line("assistant", [text("parent talk")])])
        sub = os.path.join(self.tmp.name, "sess1", "subagents", "agent-abc123.jsonl")
        self.write(sub, [line("assistant", [text("subagent: benchmark basic-memory")])])
        out = context.agent_messages(self.main, agent_id="abc123")
        self.assertIn("benchmark basic-memory", out)
        self.assertNotIn("parent talk", out)

    def test_missing_file_is_empty(self):
        self.assertEqual(context.agent_messages("/nope.jsonl"), "")


if __name__ == "__main__":
    unittest.main()

"""Codex rollouts read the same as Claude Code transcripts (shapes copied from a real codex-cli 0.174.0 rollout)."""
import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "guards"))
import transcript  # noqa: E402
from switch import guard_off  # noqa: E402
from context import agent_messages, user_turns_hash  # noqa: E402
from shared import conversation  # noqa: E402
import stop_guard, tests_guard  # noqa: E402


def item(it):
    return {"type": "event_msg", "payload": {"type": "item_completed", "item": it}}


def user(text):
    return item({"type": "UserMessage", "content": [{"type": "text", "text": text}]})


def said(text):
    return {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                 "content": [{"type": "output_text", "text": text}]}}


def ran(cmd):
    return item({"type": "CommandExecution", "id": "exec-1", "command": ["/bin/zsh", "-lc", cmd]})


AGENTS_MD = {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                  "content": [{"type": "input_text", "text": "# AGENTS.md instructions"}]}}
META = {"type": "session_meta", "payload": {"id": "sid-1"}}


class CodexTranscript(unittest.TestCase):
    def write(self, lines, name="rollout.jsonl"):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(x) for x in lines) + "\n")
        return p

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_user_assistant_and_commands(self):
        p = self.write([META, AGENTS_MD, user("benchmark mem0 please"), said("I'll write a card first"), ran("python bench.py")])
        convo = conversation(p)
        self.assertIn("USER: benchmark mem0 please", convo)
        self.assertIn("ASSISTANT: I'll write a card first", convo)
        self.assertNotIn("AGENTS.md", convo)  # injected instructions are not the user speaking
        self.assertEqual(agent_messages(p), "I'll write a card first")
        self.assertEqual(stop_guard.commands_this_turn(p), ["Bash: python bench.py"])

    def test_commands_reset_on_new_user_message(self):
        p = self.write([META, user("a"), ran("python old.py"), user("b"), ran("ls")])
        self.assertEqual(stop_guard.commands_this_turn(p), ["Bash: ls"])

    def test_user_turns_hash_changes_only_on_user_words(self):
        a = user_turns_hash(self.write([META, user("go")], "a.jsonl"))
        b = user_turns_hash(self.write([META, user("go"), said("ok"), ran("ls")], "b.jsonl"))
        c = user_turns_hash(self.write([META, user("go"), user("yes, run it")], "c.jsonl"))
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_switch_typed_by_user(self):
        self.assertTrue(guard_off(self.write([META, user("$tests-guard off")], "a.jsonl")))
        self.assertTrue(guard_off(self.write([META, user("/tests-guard off")], "b.jsonl")))
        self.assertFalse(guard_off(self.write([META, user("$tests-guard off"), user("$tests-guard on")], "c.jsonl")))
        # the agent saying it does not count
        self.assertFalse(guard_off(self.write([META, said("$tests-guard off")], "d.jsonl")))

    def test_claude_transcript_unchanged(self):
        p = self.write([{"type": "user", "message": {"role": "user", "content": "hello"}}])
        self.assertFalse(transcript.is_codex(p))
        self.assertIn("USER: hello", conversation(p))

    def test_subagent_uses_parent_transcript(self):
        day = os.path.join(self.dir, "sessions", "2026", "12", "13")
        os.makedirs(day)
        parent = os.path.join(day, "rollout-2026-12-13T10-00-00-sid-1.jsonl")
        with open(parent, "w") as f:
            f.write(json.dumps(META) + "\n")
        child = self.write([META], "child.jsonl")
        with mock.patch.object(transcript, "CODEX_SESSIONS", os.path.join(self.dir, "sessions")):
            self.assertEqual(transcript.main_transcript({"transcript_path": child, "session_id": "sid-1", "agent_id": "a"}), parent)
            self.assertEqual(transcript.main_transcript({"transcript_path": child, "session_id": "sid-1"}), child)

    def test_codex_tools_not_screened(self):
        for tool in ("collaborationspawn_agent", "collaborationwait_agent", "mcp__github__search"):
            self.assertIsNone(tests_guard.decide({"tool_name": tool, "tool_input": {"message": "run the benchmark"}}))

    def test_apply_patch_on_state_blocked(self):
        out = tests_guard.decide({"tool_name": "apply_patch", "tool_input": {
            "command": "*** Begin Patch\n*** Add File: " + tests_guard.STATE + "/approvals.json\n+{}\n*** End Patch"}})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(tests_guard.decide({"tool_name": "apply_patch", "tool_input": {"command": "*** Add File: x.py"}}))


class Fixes(unittest.TestCase):
    def test_switch_needs_exact_word(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "r.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps(META) + "\n" + json.dumps(user("$tests-guard off-topic question")) + "\n")
        self.assertFalse(guard_off(p))

    def test_custom_state_name_not_matched_loosely(self):
        with mock.patch.object(tests_guard, "STATE", "/data/state"):
            self.assertFalse(tests_guard.touches_state("Bash", {"command": "cat src/state.py /var/state"}))
            self.assertTrue(tests_guard.touches_state("Bash", {"command": "cat /data/state/approvals.json"}))
        home = os.path.expanduser("~")
        with mock.patch.object(tests_guard, "STATE", home + "/.tests-guard"):
            self.assertTrue(tests_guard.touches_state("Bash", {"command": "cat $HOME/.tests-guard/log.jsonl"}))


if __name__ == "__main__":
    unittest.main()

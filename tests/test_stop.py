import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import cards, stop_guard  # noqa: E402

FULL = "\n".join(f"## {h}\ntext" for h in cards.SECTIONS)


def line(**e):
    return json.dumps(e) + "\n"


class StopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(cards, "APPROVALS", os.path.join(self.tmp.name, "a.json"))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch("stop_guard.log")
        self.log = p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(stop_guard, "WATCH_ONLY", False)
        p.start()
        self.addCleanup(p.stop)
        self.transcript = os.path.join(self.tmp.name, "t.jsonl")
        with open(self.transcript, "w") as f:
            f.write(line(type="user", message={"role": "user", "content": "old request"}))
            f.write(line(type="assistant", message={"content": [{"type": "tool_use", "id": "a", "name": "Bash",
                                                                  "input": {"command": "python3 old.py"}}]}))
            f.write(line(type="user", message={"role": "user", "content": "run the comparison"}))
            f.write(line(type="assistant", message={"content": [{"type": "tool_use", "id": "b", "name": "Bash",
                                                                  "input": {"command": "python3 bench.py"}}]}))
            f.write(line(type="user", message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "b",
                                                                              "content": "ok"}]}))

    def data(self, msg="Tool A scored 81%, tool B 64%.", active=False):
        return {"hook_event_name": "Stop", "session_id": "s", "transcript_path": self.transcript, "cwd": self.tmp.name,
                "stop_hook_active": active, "last_assistant_message": msg}

    def decide(self, d, reports=(True, 0.95)):
        with mock.patch("stop_guard.reports_results", return_value=reports) as rr:
            return stop_guard.decide(d), rr

    def test_no_commands_this_turn_skips_the_paid_call(self):
        with open(self.transcript, "a") as f:
            f.write(line(type="user", message={"role": "user", "content": "thanks, what did that mean?"}))
        out, rr = self.decide(self.data())
        self.assertIsNone(out)
        rr.assert_not_called()

    def test_turn_that_only_read_results_is_checked(self):
        # the run started earlier; this turn only read its output, then reported the numbers
        with open(self.transcript, "a") as f:
            f.write(line(type="user", message={"role": "user", "content": "how did it go?"}))
            f.write(line(type="assistant", message={"role": "assistant", "content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/tmp/bench.log"}}]}))
        _, rr = self.decide(self.data())
        self.assertEqual(rr.call_args[0][1], ["Read: /tmp/bench.log"])

    def test_background_job_notification_is_not_a_new_user_turn(self):
        # a finished background job re-invokes the agent; its results belong to the turn that started the job
        with open(self.transcript, "a") as f:
            f.write(line(type="user", message={"role": "user", "content": "<task-notification>bench done</task-notification>"}))
        _, rr = self.decide(self.data())
        rr.assert_called_once()
        self.assertEqual(rr.call_args[0][1], ["Bash: python3 bench.py"])

    def test_watch_only_logs_but_never_blocks(self):
        with mock.patch.object(stop_guard, "WATCH_ONLY", True):
            out, _ = self.decide(self.data())
        self.assertIsNone(out)
        fire = [c.args[0] for c in self.log.call_args_list if c.args[0].get("event") == "stop"][-1]
        self.assertTrue(fire["would_block"])
        self.assertTrue(fire["watch_only"])

    def test_reported_results_without_card_blocks(self):
        out, _ = self.decide(self.data())
        self.assertEqual(out["decision"], "block")
        self.assertIn("test card", out["reason"].lower())
        self.assertIn("unchecked", out["reason"].lower())
        self.assertIn("systemMessage", out)

    def test_no_results_allows(self):
        self.assertIsNone(self.decide(self.data("Saved the file."), reports=(False, 0.1))[0])

    def test_stop_hook_active_allows_without_model_call(self):
        out, rr = self.decide(self.data(active=True))
        self.assertIsNone(out)
        rr.assert_not_called()

    def test_empty_message_allows_without_model_call(self):
        out, rr = self.decide(self.data(""))
        self.assertIsNone(out)
        rr.assert_not_called()

    def test_card_approved_in_this_session_allows(self):
        card = os.path.join(self.tmp.name, "tests", "cards", "c.md")
        os.makedirs(os.path.dirname(card))
        with open(card, "w") as f:
            f.write(FULL)
        cards.record_approval(card, FULL, "s")
        self.assertIsNone(self.decide(self.data())[0])

    def test_card_approved_in_other_session_does_not_cover(self):
        card = os.path.join(self.tmp.name, "tests", "cards", "c.md")
        os.makedirs(os.path.dirname(card))
        with open(card, "w") as f:
            f.write(FULL)
        cards.record_approval(card, FULL, "other")
        self.assertEqual(self.decide(self.data())[0]["decision"], "block")

    def test_message_naming_existing_card_allows(self):
        card = os.path.join(self.tmp.name, "tests", "cards", "c.md")
        os.makedirs(os.path.dirname(card))
        with open(card, "w") as f:
            f.write(FULL)
        self.assertIsNone(self.decide(self.data(f"Results (unchecked), card: {card}"))[0])

    def test_commands_this_turn_only(self):
        _, rr = self.decide(self.data())
        self.assertEqual(rr.call_args[0][1], ["Bash: python3 bench.py"])

    def test_fire_logged_redacted(self):
        self.decide(self.data("API_KEY=leak777 scored 81%"))
        recs = [c.args[0] for c in self.log.call_args_list]
        fire = [r for r in recs if r.get("event") == "stop"][-1]
        self.assertNotIn("leak777", fire["message"])
        self.assertTrue(fire["reports"])

    def test_error_fails_open_visibly(self):
        with mock.patch("stop_guard.reports_results", side_effect=RuntimeError("boom")):
            out = stop_guard.main_decide(self.data())
        self.assertNotIn("decision", out)
        self.assertIn("boom", out["systemMessage"])

    def test_missing_transcript_still_checks(self):
        d = self.data()
        d["transcript_path"] = os.path.join(self.tmp.name, "missing.jsonl")
        out, rr = self.decide(d)
        self.assertEqual(out["decision"], "block")
        self.assertEqual(rr.call_args[0][1], [])


if __name__ == "__main__":
    unittest.main()

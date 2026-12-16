import os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import tgjudge  # noqa: E402


def resp(**p):
    base = {k: 0.9 for k in tgjudge.CRITERIA}
    base["user_approved"] = 0.1
    base["blanket_approved"] = 0.1
    base.update(p)
    return {"answers": {k: {"probabilities": {"yes": v, "no": 1 - v}} for k, v in base.items()},
            "usage": {"cost": 0.003}}


class JudgeTest(unittest.TestCase):
    def test_all_pass_not_approved(self):
        with mock.patch("tgjudge.post", return_value=resp()) as p:
            r = tgjudge.judge_card("chat", "card", "evidence")
        self.assertTrue(r["goal_found"])
        self.assertEqual(r["failed"], [])
        self.assertFalse(r["user_approved"])
        self.assertEqual(p.call_count, tgjudge.JUDGE_VOTES)
        self.assertEqual(set(p.call_args[0][0]["state"]), {"conversation", "test_card", "evidence"})

    def test_failed_lists_criteria(self):
        with mock.patch("tgjudge.post", return_value=resp(real_world_fit=0.2)):
            self.assertEqual(tgjudge.judge_card("c", "k", "e")["failed"], ["real_world_fit"])

    def test_goal_missing(self):
        with mock.patch("tgjudge.post", return_value=resp(goal_found=0.3)):
            r = tgjudge.judge_card("c", "k", "e")
        self.assertFalse(r["goal_found"])
        self.assertNotIn("goal_found", r["failed"])

    def test_accepted_limits_go_to_the_fit_questions_only(self):
        with mock.patch("tgjudge.post", return_value=resp()) as p:
            r = tgjudge.judge_card("c", "k", "e", accepted_limits="## Haiku only\nCovers: lab runs")
        body = p.call_args[0][0]
        self.assertIn("Haiku only", body["state"]["accepted_limits"])
        for k in ("real_world_fit", "compromises_complete"):
            self.assertIn("Covers scope", body["questions"][k]["instructions"])
        self.assertNotIn("Covers scope", body["questions"]["matches_goal"]["instructions"])
        self.assertNotIn("limits_approved", body["questions"])
        self.assertFalse(r["limits_approved"])

    def test_proposed_limits_ask_for_the_users_yes_not_quality(self):
        with mock.patch("tgjudge.post", return_value=resp(limits_approved=0.9)) as p:
            r = tgjudge.judge_card("c", "k", "e", proposed_limits="## Haiku only")
        body = p.call_args[0][0]
        self.assertIn("accepted_limits_file", body["state"])
        self.assertNotIn("accepted_limits", body["state"])  # not used until approved
        self.assertTrue(r["limits_approved"])
        self.assertNotIn("limits_approved", r["failed"])

    def test_blanket_approved_is_not_a_quality_failure(self):
        with mock.patch("tgjudge.post", return_value=resp(blanket_approved=0.8)):
            r = tgjudge.judge_card("c", "k", "e")
        self.assertTrue(r["blanket_approved"])
        self.assertNotIn("blanket_approved", r["failed"])
        self.assertIn("only turns labeled user", tgjudge.CRITERIA["blanket_approved"].lower())

    def test_user_approved(self):
        with mock.patch("tgjudge.post", return_value=resp(user_approved=0.8)):
            self.assertTrue(tgjudge.judge_card("c", "k", "e")["user_approved"])

    def test_is_test_uses_cutoff(self):
        def r(p):
            return {"answers": {"is_test": {"probabilities": {"yes": p, "no": 1 - p}}}}
        with mock.patch("tgjudge.post", return_value=r(tgjudge.IS_TEST_CUT)):
            self.assertTrue(tgjudge.is_test("a")[0])
        with mock.patch("tgjudge.post", return_value=r(tgjudge.IS_TEST_CUT - 0.01)):
            self.assertFalse(tgjudge.is_test("a")[0])

    def test_calls_use_short_timeout(self):
        with mock.patch("tgjudge.post", return_value=resp()) as p:
            tgjudge.judge_card("c", "k", "e")
        self.assertEqual(p.call_args[1].get("timeout"), tgjudge.TIMEOUT)
        self.assertLessEqual(tgjudge.TIMEOUT, 20)

    def test_card_capped_and_redacted(self):
        with mock.patch("tgjudge.post", return_value=resp()) as p:
            tgjudge.judge_card("c", "TOKEN=leak123 " + "x" * 20000, "e")
        card = p.call_args[0][0]["state"]["test_card"]
        self.assertNotIn("leak123", card)
        self.assertLessEqual(len(card), tgjudge.CARD_MAX)

    def test_approval_question_rejects_fake_user_text(self):
        self.assertIn("only turns labeled user", tgjudge.CRITERIA["user_approved"].lower())

    def test_is_step(self):
        r = {"answers": {"is_step": {"probabilities": {"yes": 0.8, "no": 0.2}}}}
        with mock.patch("tgjudge.post", return_value=r) as p:
            self.assertTrue(tgjudge.is_step("act", "card"))
        self.assertEqual(p.call_args[1].get("timeout"), tgjudge.TIMEOUT)

    def test_is_test_sends_agent_context(self):
        r = {"answers": {"is_test": {"probabilities": {"yes": 0.3, "no": 0.7}}}}
        with mock.patch("tgjudge.post", return_value=r) as p:
            tgjudge.is_test("brew install x", "I will set up Tailscale for herdr")
        state = p.call_args[0][0]["state"]
        self.assertEqual(state["agent_context"], "I will set up Tailscale for herdr")
        self.assertIn("agent_context", p.call_args[0][0]["questions"]["is_test"]["instructions"])

    def test_cutoff_near_certain_only(self):
        # v4: checkpoint 1 blocks only near-certain tests; the rest are caught when results are reported
        self.assertEqual(tgjudge.IS_TEST_CUT, 0.9)

    def test_improvement_question_removed(self):
        self.assertNotIn("fixes_exhausted", tgjudge.CRITERIA)

    def test_judge_asks_three_times_majority_wins(self):
        seq = [resp(real_world_fit=0.2), resp(real_world_fit=0.7), resp(real_world_fit=0.3)]
        with mock.patch("tgjudge.post", side_effect=seq) as p:
            r = tgjudge.judge_card("c", "k", "e")
        self.assertEqual(p.call_count, 3)
        self.assertEqual(r["failed"], ["real_world_fit"])
        seq = [resp(real_world_fit=0.2), resp(real_world_fit=0.7), resp(real_world_fit=0.8)]
        with mock.patch("tgjudge.post", side_effect=seq):
            self.assertEqual(tgjudge.judge_card("c", "k", "e")["failed"], [])

    def test_judge_cost_sums_calls(self):
        with mock.patch("tgjudge.post", return_value=resp()):
            self.assertAlmostEqual(tgjudge.judge_card("c", "k", "e")["cost"], 0.009)

    def test_reports_results(self):
        def r(p):
            return {"answers": {"reports_results": {"probabilities": {"yes": p, "no": 1 - p}}}}
        with mock.patch("tgjudge.post", return_value=r(tgjudge.REPORT_CUT)) as p:
            self.assertTrue(tgjudge.reports_results("Recall was 81% vs 64%", ["python3 bench.py"])[0])
        state = p.call_args[0][0]["state"]
        self.assertEqual(state["final_message"], "Recall was 81% vs 64%")
        self.assertIn("python3 bench.py", state["commands_this_turn"])
        self.assertEqual(p.call_args[1].get("timeout"), tgjudge.TIMEOUT)
        with mock.patch("tgjudge.post", return_value=r(tgjudge.REPORT_CUT - 0.01)):
            self.assertFalse(tgjudge.reports_results("Done, file saved.", [])[0])

    def test_reports_results_redacts(self):
        r = {"answers": {"reports_results": {"probabilities": {"yes": 0.1, "no": 0.9}}}}
        with mock.patch("tgjudge.post", return_value=r) as p:
            tgjudge.reports_results("x", ["API_KEY=leak999 python3 a.py"])
        self.assertNotIn("leak999", p.call_args[0][0]["state"]["commands_this_turn"])


if __name__ == "__main__":
    unittest.main()

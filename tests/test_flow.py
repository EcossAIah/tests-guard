import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import cards, limits, tests_guard  # noqa: E402

FULL = "\n".join(f"## {h}\ntext" for h in cards.SECTIONS)
FLAG = {"flag": True, "starts_test": 0.9, "installs_candidate": 0.1, "skipped": None}
NOFLAG = {"flag": False, "starts_test": 0.1, "installs_candidate": 0.1, "skipped": None}


def verdict(goal=True, failed=(), approved=False, blanket=False):
    return {"goal_found": goal, "failed": list(failed), "user_approved": approved, "blanket_approved": blanket, "cost": 0.0}


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cards = os.path.join(self.tmp.name, "tests", "cards")
        os.makedirs(self.cards)
        self.card = os.path.join(self.cards, "t.md")
        with open(self.card, "w") as f:
            f.write(FULL)
        for mod, name, value in ((cards, "APPROVALS", os.path.join(self.tmp.name, "a.json")),
                                 (tests_guard, "WARN_FILE", os.path.join(self.tmp.name, "warn")),
                                 (tests_guard, "VERDICTS", os.path.join(self.tmp.name, "v.json")),
                                 (tests_guard, "BLOCKS", os.path.join(self.tmp.name, "b.json")),
                                 (tests_guard, "REVIEWS", os.path.join(self.tmp.name, "r.json"))):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        for target, kw in (("tests_guard.conversation", {"return_value": "USER: goal"}),
                           ("tests_guard.log", {})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def data(self, command):
        return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s",
                "transcript_path": "/dev/null", "cwd": self.tmp.name, "tool_input": {"command": command}}

    def run_flow(self, command, spot=FLAG, is_test=(True, 0.9), judged=None, is_step=True):
        with mock.patch("tests_guard.spot", return_value=spot), \
             mock.patch("tests_guard.is_step", return_value=is_step), \
             mock.patch("tests_guard.is_test", return_value=is_test), \
             mock.patch("tests_guard.judge_card", return_value=judged or verdict()) as jc:
            return tests_guard.decide(self.data(command)), jc

    def reason(self, out):
        self.assertIn("systemMessage", out)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_not_flagged_allows(self):
        self.assertIsNone(self.run_flow("ls", spot=NOFLAG)[0])

    def test_approved_card_allows(self):
        cards.record_approval(self.card, FULL, "s")
        out, jc = self.run_flow(f"TESTCARD={self.card} python3 bench.py")
        self.assertIsNone(out)
        jc.assert_not_called()

    def test_not_a_test_allows(self):
        self.assertIsNone(self.run_flow("python3 notes.py", is_test=(False, 0.1))[0])

    def test_named_card_is_checked_even_if_screens_say_not_a_test(self):
        # a real miss: a corpus build started over ssh, named with TESTCARD=, scored 0.09 on is_test and ran unreviewed
        out, jc = self.run_flow(f"TESTCARD={self.card} gcloud compute ssh vm --command='nohup sh build.sh &'",
                                spot=NOFLAG, is_test=(False, 0.09))
        self.assertIn("deny", out["hookSpecificOutput"]["permissionDecision"])
        jc.assert_called_once()

    def test_named_card_skips_the_paid_test_screen(self):
        with mock.patch("tests_guard.is_test") as it, mock.patch("tests_guard.spot") as sp, \
             mock.patch("tests_guard.judge_card", return_value=verdict()):
            tests_guard.decide(self.data(f"TESTCARD={self.card} python3 bench.py"))
        it.assert_not_called()
        sp.assert_not_called()

    def test_no_card_denies_with_template_path(self):
        r = self.reason(self.run_flow("python3 bench.py")[0])
        self.assertIn(cards.TEMPLATE, r)
        self.assertIn("TESTCARD=", r)

    def test_bad_card_location_denies(self):
        bad = os.path.join(self.tmp.name, "notes.md")
        with open(bad, "w") as f:
            f.write(FULL)
        self.assertIn("tests/cards", self.reason(self.run_flow(f"TESTCARD={bad} python3 bench.py")[0]))

    def test_goal_missing_denies(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py", judged=verdict(goal=False))[0])
        self.assertIn("goal", r.lower())

    def test_goal_missing_also_lists_failures(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py",
                                      judged=verdict(goal=False, failed=["real_world_fit"]))[0])
        self.assertIn("goal", r.lower())
        self.assertIn(tests_guard.PLAIN["real_world_fit"], r)

    def test_failed_criteria_listed(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py",
                                      judged=verdict(failed=["real_world_fit"]))[0])
        self.assertIn(tests_guard.PLAIN["real_world_fit"], r)

    def test_verdict_remembered_under_old_questions_not_reused(self):
        # a verdict saved before a question was removed or reworded must not decide today's card (2026-11-13)
        card = f"TESTCARD={self.card} python3 bench.py"
        self.run_flow(card, judged=verdict(failed=["fixes_exhausted"]))
        with mock.patch.dict("tests_guard.tgjudge.CRITERIA", {"real_world_fit": "a reworded question"}):
            out, jc = self.run_flow(card, judged=verdict())
        jc.assert_called_once()
        self.assertIn("passed the checks", self.reason(out))

    def test_awaiting_user_denies(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py")[0])
        self.assertIn("recommend", r.lower())
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def say(self, words):
        """The user writes a new chat message (changes the user-turns fingerprint)."""
        p = mock.patch("tests_guard.user_turns_hash", return_value=words)
        p.start()
        self.addCleanup(p.stop)

    def test_user_approved_after_guard_review_records_and_allows(self):
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("goal")
        self.assertIn("recommend", self.reason(self.run_flow(cmd)[0]).lower())  # guard reviews first
        self.say("yes, run it")
        out, _ = self.run_flow(cmd, judged=verdict(approved=True))
        self.assertIsNone(out)
        self.assertTrue(cards.is_approved(self.card, FULL, "s"))

    def test_yes_given_before_the_guard_saw_the_card_does_not_count(self):
        # agents ask for a yes before the card has been through the guard
        out, _ = self.run_flow(f"TESTCARD={self.card} python3 bench.py", judged=verdict(approved=True))
        r = self.reason(out)
        self.assertIn("before the tests guard", r)
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def test_yes_needs_a_user_message_after_the_guards_last_review(self):
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("yes, run it")  # said up front
        self.reason(self.run_flow(cmd, judged=verdict(approved=True))[0])
        out, _ = self.run_flow(cmd, judged=verdict(approved=True))  # nothing new from the user
        self.reason(out)
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def test_no_card_deny_offers_not_a_test(self):
        self.assertIn("NOT_A_TEST=", self.reason(self.run_flow("python3 bench.py")[0]))

    def test_not_a_test_retry_after_block_allows_and_logs(self):
        self.reason(self.run_flow("herdr agent start codex")[0])  # wrongly blocked first
        out, _ = self.run_flow('NOT_A_TEST="opening advisors the user asked for" herdr agent start codex')
        self.assertIsNone(out)
        recs = [c.args[0] for c in tests_guard.log.call_args_list]
        self.assertTrue(any(r.get("not_a_test") == "opening advisors the user asked for" for r in recs))

    def test_not_a_test_without_earlier_block_is_ignored(self):
        # the loophole: the line up front must not skip the checks
        out, _ = self.run_flow('NOT_A_TEST="trust me" python3 bench.py')
        self.reason(out)
        recs = [c.args[0] for c in tests_guard.log.call_args_list]
        self.assertTrue(any(r.get("not_a_test_ignored") == "trust me" for r in recs))

    def test_not_a_test_retry_of_a_different_command_is_ignored(self):
        self.reason(self.run_flow("herdr agent start codex")[0])
        self.reason(self.run_flow('NOT_A_TEST="x" python3 bench.py')[0])

    def test_not_a_test_retry_after_window_is_ignored(self):
        self.reason(self.run_flow("herdr agent start codex")[0])
        with mock.patch("tests_guard.time.time", return_value=tests_guard.time.time() + tests_guard.RETRY_WINDOW + 5):
            self.reason(self.run_flow('NOT_A_TEST="x" herdr agent start codex')[0])

    def test_not_a_test_retry_from_other_session_is_ignored(self):
        self.reason(self.run_flow("herdr agent start codex")[0])
        d = self.data('NOT_A_TEST="x" herdr agent start codex')
        d["session_id"] = "other"
        with mock.patch("tests_guard.spot", return_value=FLAG), mock.patch("tests_guard.is_test", return_value=(True, 0.95)):
            self.reason(tests_guard.decide(d))

    def test_empty_not_a_test_does_not_allow(self):
        self.reason(self.run_flow("python3 bench.py")[0])
        self.reason(self.run_flow('NOT_A_TEST="" python3 bench.py')[0])

    def test_agent_prompt_not_a_test_line_after_block_allows(self):
        d = self.data("")
        d["tool_name"], d["tool_input"] = "Agent", {"prompt": "Research X."}
        with mock.patch("tests_guard.spot", return_value=FLAG), mock.patch("tests_guard.is_test", return_value=(True, 0.95)):
            self.reason(tests_guard.decide(d))
            d["tool_input"] = {"prompt": "Research X.\nNot a test: plain research the user asked for"}
            self.assertIsNone(tests_guard.decide(d))

    def revise(self):
        with open(self.card, "a") as f:
            f.write("\nrevised")
        with open(self.card) as f:
            return f.read()

    def test_user_approval_is_final_over_quality_failures_after_a_revision(self):
        cmd, bad = f"TESTCARD={self.card} python3 bench.py", verdict(failed=["real_world_fit"])
        self.say("goal")
        self.reason(self.run_flow(cmd, judged=bad)[0])
        text = self.revise()
        self.reason(self.run_flow(cmd, judged=bad)[0])  # still short after a real try
        self.say("accept the limits, run it")
        out, _ = self.run_flow(cmd, judged=verdict(failed=["real_world_fit"], approved=True))
        self.assertIsNone(out)
        self.assertTrue(cards.is_approved(self.card, text, "s"))

    def test_yes_over_failures_without_any_revision_does_not_count(self):
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("goal")
        self.reason(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"]))[0])
        self.say("yes")  # the agent went straight to the user
        r = self.reason(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"], approved=True))[0])
        self.assertIn("Improve", r)
        self.assertIn(tests_guard.PLAIN["real_world_fit"], r)
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def test_yes_for_a_revision_the_guard_never_reviewed_does_not_count(self):
        cmd, bad = f"TESTCARD={self.card} python3 bench.py", verdict(failed=["real_world_fit"])
        self.say("goal")
        self.reason(self.run_flow(cmd, judged=bad)[0])
        text = self.revise()  # edited, then straight to the user
        self.say("yes")
        self.reason(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"], approved=True))[0])
        self.assertFalse(cards.is_approved(self.card, text, "s"))

    def test_blanket_yes_covers_cards_reviewed_before_it(self):
        # one yes for a batch runs the cards the guard had already reviewed, even ones that fell short
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("goal")
        self.reason(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"]))[0])  # guard reviews first
        self.say("yes, run the whole batch")
        out, _ = self.run_flow(cmd, judged=verdict(failed=["real_world_fit"], blanket=True))
        self.assertIsNone(out)
        self.assertTrue(cards.is_approved(self.card, FULL, "s"))

    def test_blanket_yes_does_not_cover_cards_written_after_it(self):
        # "yes, run the lab tests" must not approve tests the user never saw
        self.say("yes, run the whole batch")
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py", judged=verdict(blanket=True))[0])
        self.assertIn("batch yes came before", r)
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def test_approval_does_not_carry_over_to_a_new_session(self):
        cards.record_approval(self.card, FULL, "earlier-session")
        out, jc = self.run_flow(f"TESTCARD={self.card} python3 bench.py")
        self.assertIn("earlier session", self.reason(out))
        jc.assert_called_once()

    def test_card_approved_earlier_needs_only_a_new_yes(self):
        # already reviewed and revised in the earlier session: no second revise loop, just the user's yes
        cards.record_approval(self.card, FULL, "earlier-session")
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("goal")
        self.assertNotIn("revise the card", self.reason(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"]))[0]))
        self.say("yes, run it again")
        self.assertIsNone(self.run_flow(cmd, judged=verdict(failed=["real_world_fit"], approved=True))[0])

    def test_review_from_another_session_does_not_count(self):
        cmd = f"TESTCARD={self.card} python3 bench.py"
        self.say("goal")
        self.reason(self.run_flow(cmd)[0])  # reviewed in session "s"
        self.say("yes")
        d = self.data(cmd)
        d["session_id"] = "other"
        with mock.patch("tests_guard.spot", return_value=FLAG), mock.patch("tests_guard.is_step", return_value=True), \
             mock.patch("tests_guard.is_test", return_value=(True, 0.95)), \
             mock.patch("tests_guard.judge_card", return_value=verdict(approved=True)):
            self.reason(tests_guard.decide(d))
        self.assertFalse(cards.is_approved(self.card, FULL, "s"))

    def test_early_yes_note_on_goal_missing_path(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py",
                                      judged=verdict(goal=False, approved=True))[0])
        self.assertIn("before the tests guard", r)

    def test_first_failure_does_not_offer_asking_the_user(self):
        cmd, bad = f"TESTCARD={self.card} python3 bench.py", verdict(failed=["real_world_fit"])
        r = self.reason(self.run_flow(cmd, judged=bad)[0])
        self.assertNotIn("recommendation", r)
        self.revise()
        r = self.reason(self.run_flow(cmd, judged=bad)[0])
        self.assertIn("recommendation", r)  # after a real try, the user may decide

    def test_fire_logs_action_text_redacted(self):
        self.run_flow("SM_KEY=supersecret python3 bench.py")
        recs = [c.args[0] for c in tests_guard.log.call_args_list if "is_test" in c.args[0]]
        self.assertIn("bench.py", recs[-1]["action"])
        self.assertNotIn("supersecret", recs[-1]["action"])

    def test_failure_message_names_area_not_fix(self):
        self.assertNotIn("fixes_exhausted", tests_guard.PLAIN)
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py",
                                      judged=verdict(failed=["real_world_fit"]))[0])
        self.assertIn("your own knowledge", r)

    def test_unchanged_retry_reuses_verdict(self):
        card = f"TESTCARD={self.card} python3 bench.py"
        _, jc1 = self.run_flow(card, judged=verdict())
        out, jc2 = self.run_flow(card, judged=verdict())
        self.assertEqual(jc1.call_count, 1)
        jc2.assert_not_called()  # same card, evidence and user messages: no second paid call
        self.assertIn("wait for the user's decision", self.reason(out))

    def test_new_user_message_or_card_edit_asks_judge_again(self):
        card = f"TESTCARD={self.card} python3 bench.py"
        self.run_flow(card, judged=verdict())
        with mock.patch("tests_guard.user_turns_hash", return_value="user said yes"):
            out, jc = self.run_flow(card, judged=verdict(approved=True))
        jc.assert_called_once()
        self.assertIsNone(out)
        with open(self.card, "a") as f:
            f.write("\nedited")
        _, jc = self.run_flow(card, judged=verdict())
        jc.assert_called_once()

    def test_cloud_calls_logged_with_cost(self):
        import tgjudge
        resp = {"answers": {"is_test": {"probabilities": {"yes": 0.1, "no": 0.9}}}, "usage": {"cost": 0.00002}}
        with mock.patch("tests_guard.spot", return_value=FLAG), mock.patch("tgjudge.post", return_value=resp):
            tests_guard.main_decide(self.data("python3 notes.py"))
        rec = [c.args[0] for c in tests_guard.log.call_args_list if "cloud" in c.args[0]]
        self.assertEqual(rec[-1]["cloud"], [{"q": "is_test", "cost": 0.00002}])
        self.assertAlmostEqual(rec[-1]["cost"], 0.00002)
        self.assertEqual(tgjudge.CALLS, [{"q": "is_test", "cost": 0.00002}])

    def test_exception_fails_open_visibly(self):
        with mock.patch("tests_guard.spot", side_effect=RuntimeError("boom")):
            out = tests_guard.main_decide(self.data("python3 bench.py"))
        self.assertNotIn("hookSpecificOutput", out)
        self.assertIn("boom", out["systemMessage"])

    def test_is_test_input_redacted(self):
        with mock.patch("tests_guard.spot", return_value=FLAG), \
             mock.patch("tests_guard.is_test", return_value=(False, 0.1)) as it:
            tests_guard.decide(self.data("SM_KEY=supersecret python3 bench.py"))
        self.assertNotIn("supersecret", it.call_args[0][0])

    def test_bash_touching_guard_state_denied(self):
        with mock.patch("tests_guard.spot") as sp:
            out = tests_guard.decide(self.data("python3 -c 'open(\"/Users/x/.claude/hooks/.tests-guard/approvals.json\",\"w\")'"))
        sp.assert_not_called()
        self.assertIn("approval", self.reason(out).lower())

    def test_prose_mention_of_guard_state_allowed(self):
        with mock.patch("tests_guard.spot", return_value=NOFLAG):
            out = tests_guard.decide(self.data("echo 'state lives in .tests-guard, approvals.json' >> notes.txt"))
        self.assertIsNone(out)

    def test_write_to_guard_state_denied(self):
        d = self.data("")
        d["tool_name"], d["tool_input"] = "Write", {"file_path": os.path.expanduser("~/.claude/hooks/.tests-guard/approvals.json"), "content": "{}"}
        self.reason(tests_guard.decide(d))

    def test_workflow_test_without_card_denied(self):
        d = self.data("")
        d["tool_name"], d["tool_input"] = "Workflow", {"script": "export const meta = {name: 'retrieval-test'}"}
        with mock.patch("tests_guard.is_test", return_value=(True, 0.9)):
            self.assertIn("no test card", self.reason(tests_guard.decide(d)))

    def test_agent_context_passed_to_is_test(self):
        d = self.data("brew install --cask tailscale-app")
        d["agent_id"] = "abc"
        with mock.patch("tests_guard.spot", return_value=FLAG), \
             mock.patch("tests_guard.agent_messages", return_value="setting up Tailscale for herdr") as am, \
             mock.patch("tests_guard.is_test", return_value=(False, 0.1)) as it:
            self.assertIsNone(tests_guard.decide(d))
        am.assert_called_once_with("/dev/null", agent_id="abc")
        self.assertEqual(it.call_args[0][1], "setting up Tailscale for herdr")

    def test_ordinary_write_allowed_without_model_calls(self):
        d = self.data("")
        d["tool_name"], d["tool_input"] = "Write", {"file_path": "/tmp/notes.md", "content": "x"}
        with mock.patch("tests_guard.spot") as sp:
            self.assertIsNone(tests_guard.decide(d))
        sp.assert_not_called()

    def test_ollama_down_warns_visibly_once(self):
        down = {"flag": False, "starts_test": None, "installs_candidate": None, "skipped": "ollama: refused"}
        first, _ = self.run_flow("python3 bench.py", spot=down)
        self.assertIn("local check", first["systemMessage"])
        self.assertNotIn("hookSpecificOutput", first)
        self.assertIsNone(self.run_flow("python3 bench.py", spot=down)[0])

    def test_oversized_card_denied(self):
        with open(self.card, "w") as f:
            f.write(FULL + "x" * 30000)
        self.assertIn("too long", self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py")[0]))

    def test_approved_card_other_project_not_reused(self):
        cards.record_approval(self.card, FULL, "s")
        d = self.data(f"TESTCARD={self.card} python3 bench.py")
        d["cwd"] = "/somewhere/else"
        with mock.patch("tests_guard.spot", return_value=FLAG), mock.patch("tests_guard.is_step", return_value=True), \
             mock.patch("tests_guard.is_test", return_value=(True, 0.9)), mock.patch("tests_guard.judge_card") as jc:
            out = tests_guard.decide(d)
        self.assertIsNotNone(out)

    def test_approved_card_unrelated_action_denied(self):
        cards.record_approval(self.card, FULL, "s")
        out, jc = self.run_flow(f"TESTCARD={self.card} python3 other_bench.py", is_step=False)
        self.assertIn("not part of the approved test", self.reason(out))
        jc.assert_not_called()

    def test_edited_approved_card_says_why_it_is_blocked(self):
        # the lab wrote run notes into approved cards; the next step was blocked with no hint why
        cards.record_approval(self.card, FULL, "s")
        with open(self.card, "a") as f:
            f.write("\nrun notes: session abc")
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py")[0])
        self.assertIn("edited after the user approved it", r)

    def test_unedited_card_has_no_edit_warning(self):
        r = self.reason(self.run_flow(f"TESTCARD={self.card} python3 bench.py")[0])
        self.assertNotIn("edited after", r)

    def test_how_to_card_says_every_step_and_no_edits(self):
        t = tests_guard.how_to_card(self.tmp.name)
        self.assertIn("every action of the test", t)
        self.assertIn("cancels the approval", t)

    def limits_file(self, expires="2099-01-01"):
        text = f"# Accepted limits\nExpires: {expires}\n\n## Haiku only\nCovers: lab runs\n"
        f = os.path.join(self.tmp.name, "tests", limits.NAME)
        with open(f, "w") as fh:
            fh.write(text)
        return f, text

    def test_approved_limits_reach_the_judge(self):
        f, text = self.limits_file()
        limits.record(f, text)
        _, jc = self.run_flow(f"TESTCARD={self.card} python3 bench.py")
        self.assertEqual(jc.call_args.kwargs["accepted_limits"], text)
        self.assertIsNone(jc.call_args.kwargs["proposed_limits"])

    def test_users_yes_to_limits_is_recorded_and_kept(self):
        f, text = self.limits_file()
        _, jc = self.run_flow(f"TESTCARD={self.card} python3 bench.py", judged={**verdict(), "limits_approved": True})
        self.assertEqual(jc.call_args.kwargs["proposed_limits"], text)
        self.assertEqual(limits.status(f, text), "approved")
        out, _ = self.run_flow(f"TESTCARD={self.card} python3 bench.py")
        self.assertIsNotNone(out)  # limits never approve a test: the user's yes is still needed

    def test_expired_limits_are_not_used_and_the_agent_is_told(self):
        f, text = self.limits_file(expires="2020-01-01")
        limits.record(f, text)
        out, jc = self.run_flow(f"TESTCARD={self.card} python3 bench.py", judged=verdict(failed=["real_world_fit"]))
        self.assertIsNone(jc.call_args.kwargs["accepted_limits"])
        self.assertIn("has expired", self.reason(out))


if __name__ == "__main__":
    unittest.main()

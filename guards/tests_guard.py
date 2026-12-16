#!/usr/bin/env python3
"""Tests guard hook: a test, benchmark, evaluation or tool trial may run only after an approved test card.


PreToolUse Bash|Agent|Task:
  1. spot      local d1:3b screens Bash commands (subagent launches skip to 2)       -> not flagged: allow
  2. card      action names an approved, unchanged card                              -> allow (step inside a test)
  3. is_test   cloud model confirms it really starts a test                         -> no: allow
  4. no card / bad card                                                             -> deny with how to write one
  5. judge     card + chat + real evidence: goal, fit, limits, compromises, fixes    -> deny until sound
  6. user      USER approved in chat, after the guard reviewed this card and (if it
               fell short) after the agent revised it once                          -> record approval, allow
               (a blanket yes covering several tests, e.g. a workflow's, counts at once)
Fails open (visibly) on errors, like the decision guard.
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shared import conversation  # noqa: E402
from spot import spot, action_text, action_body  # noqa: E402
from evidence import collect, redact  # noqa: E402
from tgjudge import is_test, is_step, judge_card, CARD_MAX  # noqa: E402
import cards  # noqa: E402
import limits  # noqa: E402
from context import agent_messages, user_turns_hash  # noqa: E402
import tgjudge  # noqa: E402
from switch import guard_off  # noqa: E402
from transcript import main_transcript  # noqa: E402

from config import STATE  # noqa: E402
WARN_FILE = os.path.join(STATE, "ollama-warned")
WARN_EVERY = 600  # seconds between "local check down" messages
VERDICTS = os.path.join(STATE, "verdicts.json")  # judge answers remembered by card + evidence + user messages
VERDICTS_KEEP = 50
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch")  # apply_patch: Codex's file edit tool
SCREENED = ("Bash", "Agent", "Task", "Workflow")  # every other tool passes: e.g. Codex spawn_agent (encrypted prompt), MCP tools
PLAIN = {
    "matches_goal": "the test does not measure what the user's goal needs (it tests something narrower or different)",
    "real_world_fit": "the tested system is not set up the way it really ships (features off, wrong usage path, or synthetic/hard-coded data)",
    "limits_listed": "the environment limits on the card don't match the evidence",
    "compromises_complete": "some gaps between this test and real use are missing from Compromises",
}
# v4: a rare wrong block clears itself. The agent, which knows why it acts, declares it; the declaration is logged,
# and stop_guard.py still catches any test results reported without a card.
NOT_A_TEST_BASH = re.compile(r"(?:^|[\s;&|(])NOT_A_TEST=(?:\"([^\"]*)\"|'([^']*)'|([^\s;&|]*))")
NOT_A_TEST_LINE = re.compile(r"^\s*(?://|#)?\s*Not a test:\s*(.*?)\s*$", re.M | re.I)


def not_a_test(tool, ti):
    if tool == "Bash":
        m = NOT_A_TEST_BASH.search(ti.get("command", ""))
        reason = next((g for g in m.groups() if g), "") if m else ""
    else:
        m = NOT_A_TEST_LINE.search(action_body(ti))
        reason = m.group(1) if m else ""
    return reason.strip()


# The declaration counts only as a retry of an action this guard blocked as a test, in the same session, recently
# (closes a loophole). Up front, it is ignored and the normal checks run.
BLOCKS = os.path.join(STATE, "recent_blocks.json")
RETRY_WINDOW = 1800  # seconds
BLOCKS_KEEP = 200


def _block_key(data, tool, ti):
    body = action_body(ti)
    body = NOT_A_TEST_BASH.sub(" ", body) if tool == "Bash" else NOT_A_TEST_LINE.sub("", body)
    body = " ".join(body.split())
    return cards.card_hash("\0".join([data.get("session_id", ""), tool, body]))


def _load_blocks():
    try:
        with open(BLOCKS) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def record_block(data, tool, ti):
    d = _load_blocks()
    d[_block_key(data, tool, ti)] = time.time()
    d = dict(sorted(d.items(), key=lambda kv: kv[1])[-BLOCKS_KEEP:])
    try:
        os.makedirs(STATE, exist_ok=True)
        tmp = f"{BLOCKS}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, BLOCKS)
    except OSError:
        pass


def was_blocked(data, tool, ti):
    t = _load_blocks().get(_block_key(data, tool, ti))
    return t is not None and 0 <= time.time() - t <= RETRY_WINDOW


# The user's yes counts only after the guard has reviewed the card, and, if the card fell short, after the agent
# revised it at least once (otherwise agents ask for a yes before the guard has seen the card).
# Per session and card: the user-turns fingerprint at the guard's last word on it, the card text it last judged,
# the card text that first fell short, and whether a different version was judged since.
REVIEWS = os.path.join(STATE, "reviews.json")
REVIEWS_KEEP = 200


def _load_reviews():
    try:
        with open(REVIEWS) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _review_key(data, path):
    return data.get("session_id", "") + "\0" + path


def record_review(data, path, text, turns, failed):
    d = _load_reviews()
    key = _review_key(data, path)
    r = d.pop(key, None) or {}
    h = cards.card_hash(text)
    if failed:
        if not r.get("failed_hash"):
            r["failed_hash"] = h
        elif r["failed_hash"] != h:
            r["revised"] = True
    r.update(turns=turns, last_hash=h, t=time.time())
    d[key] = r
    d = dict(list(d.items())[-REVIEWS_KEEP:])
    try:
        os.makedirs(STATE, exist_ok=True)
        tmp = f"{REVIEWS}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, REVIEWS)
    except OSError:
        pass


def log(rec):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "log.jsonl"), "a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **rec}) + "\n")
    except OSError:
        pass


def deny(reason, short):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": "TESTS GUARD: " + reason},
            "systemMessage": "tests-guard: " + short}


def how_to_card(cwd):
    return (f"Copy the template {cards.TEMPLATE} into {cards.card_dir(cwd)}/<date>-<name>.md and fill every section "
            "(goal quoted from the user, real-world fit, environment limits, compromises, how representative, possible fixes, "
            "recommendation, evidence files). Then name it in every action of the test, setup and cleanup included: "
            "shell `TESTCARD=<path> <command>`, subagent prompt line `Test card: <path>`. Don't edit the card once the user "
            "approves it: any edit cancels the approval. Put results and run notes in other files.")


def state_needles():
    """Path-shaped mentions of STATE, so notes that merely name the folder still pass. The folder's bare name counts
    too when it's the distinctive default (it catches $HOME/... and relative forms); a custom name like `state` wouldn't be."""
    home = os.path.expanduser("~")
    needles = [STATE]
    if STATE.startswith(home + "/"):
        rel = STATE[len(home) + 1:]
        needles += ["~/" + rel, "$HOME/" + rel, "${HOME}/" + rel]
    if os.path.basename(STATE).startswith(".tests-guard"):
        needles.append("/" + os.path.basename(STATE))
    return needles


def touches_state(tool, ti):
    """The approvals live in STATE; an agent writing them could approve its own test."""
    if tool in ("Bash", "apply_patch"):  # apply_patch (Codex): the patch text names every file it touches
        text = ti.get("command", "") if tool == "Bash" else json.dumps(ti)
        return any(n in text for n in state_needles())
    path = os.path.abspath(os.path.expanduser(ti.get("file_path") or ti.get("notebook_path") or ""))
    return path == STATE or path.startswith(STATE + "/")


def ollama_warning(skipped):
    """Visible (not just logged) when the local check is down, at most every WARN_EVERY seconds."""
    log({"skipped": skipped})
    try:
        if time.time() - os.path.getmtime(WARN_FILE) < WARN_EVERY:
            return None
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(WARN_FILE), exist_ok=True)
        open(WARN_FILE, "w").close()
    except OSError:
        pass
    return {"systemMessage": f"tests-guard: local check down, shell commands are not being screened for tests ({skipped[:80]})"}


def cached_verdict(key):
    try:
        with open(VERDICTS) as f:
            return (json.load(f) or {}).get(key)
    except (OSError, ValueError, AttributeError):
        return None


def save_verdict(key, v):
    try:
        with open(VERDICTS) as f:
            data = json.load(f)
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data.pop(key, None)
    data[key] = v
    data = dict(list(data.items())[-VERDICTS_KEEP:])
    try:
        os.makedirs(STATE, exist_ok=True)
        tmp = f"{VERDICTS}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, VERDICTS)
    except OSError:
        pass


def judge(data, tool, ti, cwd, text, turns, accepted=None, proposed=None):
    """The judge's verdict. Same card, same evidence, same accepted limits and no new user message -> same inputs that
    matter, so the remembered verdict is reused instead of paying for the call again."""
    evidence = collect(tool, ti, cwd, text)
    # a removed or reworded question must not reuse old answers
    questions = json.dumps([tgjudge.CRITERIA, tgjudge.LIMITS_NOTE, tgjudge.LIMITS_APPROVED_Q], sort_keys=True)
    key = cards.card_hash("\0".join([text, evidence, turns, questions, "a:" + (accepted or ""), "p:" + (proposed or "")]))
    v = cached_verdict(key)
    if v is not None:
        log({"card": cards.card_hash(text)[:12], "verdict": v, "cached": True})
        return v
    v = judge_card(conversation(main_transcript(data)), text, evidence, accepted_limits=accepted, proposed_limits=proposed)
    save_verdict(key, v)
    return v


def decide(data):
    tool, ti = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    sid = data.get("session_id", "")
    if touches_state(tool, ti):
        return deny(f"actions may not read or change the tests guard's approval records ({STATE}). Only the user approves "
                    "tests, in the chat.", "blocked an action on the tests guard's approval records")
    if tool not in SCREENED:  # includes WRITE_TOOLS
        return None
    if guard_off(main_transcript(data)):  # the user typed /tests-guard off in this session
        return None
    declared = not_a_test(tool, ti)
    if declared:
        honoured = was_blocked(data, tool, ti)
        log({"tool": tool, ("not_a_test" if honoured else "not_a_test_ignored"): declared[:300],
             "action": redact(action_text(tool, ti, cap=500)), "transcript": os.path.basename(data.get("transcript_path") or "")})
        if honoured:
            return None
    path = cards.card_ref(tool, ti, cwd)
    # Naming a test card is the agent saying "this is a test": skip the screens and check the card. Otherwise a run the
    # screens misread (say, a data build started over ssh) would go ahead without the card's review or the user's yes.
    s = {"flag": True, "skipped": "card named"} if path else spot(tool, ti)
    if (s.get("skipped") or "").startswith("ollama"):
        return ollama_warning(s["skipped"])
    if not s["flag"]:
        return None
    action = redact(action_text(tool, ti, cap=4000))
    text = None
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
        if cards.is_approved(path, text, sid):
            if cards.same_project(path, cwd) and is_step(action, text):
                return None
            return deny(f"this action is not part of the approved test on {path} (different project, or a different test). "
                        "Write a new test card for it. " + how_to_card(cwd), "action not covered by the approved test card")
    ctx = redact(agent_messages(data.get("transcript_path", ""), agent_id=data.get("agent_id")))
    test, p = (True, 1.0) if path else is_test(action, ctx)
    log({"tool": tool, "spot": s, "is_test": round(p, 3), "card": path, "agent_id": data.get("agent_id"), "ctx_chars": len(ctx),
         "action": action[:500], "transcript": os.path.basename(data.get("transcript_path") or "")})
    if not test:
        return None
    if not path:
        record_block(data, tool, ti)
        return deny("this action looks like it starts a test, benchmark, evaluation or tool trial, and no test card is named. "
                    + how_to_card(cwd) + " If it is not a test, retry this same action within 30 minutes with "
                    "NOT_A_TEST=\"<why, in one line>\" before the command (subagent prompt: a line `Not a test: <why>`). "
                    "It counts only as a retry of a blocked action; it is logged, and test results reported later "
                    "without a card are still caught.", "blocked a test with no test card")
    if text is None:
        return deny(f"the named test card {path} does not exist. " + how_to_card(cwd), "test card not found")
    if not cards.valid_location(path):
        return deny(f"test cards must be .md files in a project's tests/cards/ folder or {cards.FALLBACK_DIR}; got {path}.",
                    "test card in the wrong place")
    if len(text) > CARD_MAX:
        return deny(f"the test card {path} is too long ({len(text)} chars, max {CARD_MAX}). Shorten it; put long material "
                    "in files listed under Evidence files.", "test card too long")
    missing = cards.missing_sections(text)
    if missing:
        return deny(f"the test card {path} is missing sections: {', '.join(missing)}. See {cards.TEMPLATE}.",
                    "test card incomplete")
    turns = user_turns_hash(main_transcript(data))
    lim_file, lim_text, lim_status = limits.load(path)
    v = judge(data, tool, ti, cwd, text, turns, accepted=lim_text if lim_status == "approved" else None,
              proposed=lim_text if lim_status == "unapproved" else None)
    log({"card": path, "verdict": v, "limits": lim_status})
    if lim_status == "unapproved" and v.get("limits_approved"):  # standing limits: kept across sessions until they expire
        limits.record(lim_file, lim_text)
        log({"limits_approved": lim_file})
        lim_status = "approved"
    review = _load_reviews().get(_review_key(data, path)) or {}
    h = cards.card_hash(text)
    # A yes counts only for a card the guard reviewed (in this exact text) before the user's latest message.
    seen_before_yes = review.get("last_hash") == h and review.get("turns") != turns
    # Approved in an earlier session and unchanged: it was already reviewed and revised, so only the user's yes is missing.
    before = cards.approved_before(path, text, sid)
    revised = before or bool(review.get("revised")) or bool(review.get("failed_hash")) and review["failed_hash"] != h
    if v.get("blanket_approved"):  # one yes for a batch: covers only the cards the user could see in it
        if seen_before_yes:
            log({"card": path, "blanket_yes": True})
            cards.record_approval(path, text, sid)
            return None
        log({"card": path, "blanket_yes_too_early": True})
    if v["user_approved"]:
        # The user's call is final, even over quality failures, once the guard has had its say:
        # the yes must come after the guard's last review of this exact card text in this session, and a card that
        # fell short must have been revised (and that revision reviewed) first.
        if seen_before_yes and (not v["failed"] or revised):
            cards.record_approval(path, text, sid)
            return None
        log({"card": path, "early_yes": True, "reviewed_before": bool(review), "revised": revised})
    record_review(data, path, text, turns, v["failed"])
    early = ("The user's yes came before the tests guard finished with this card, so it does not count yet. "
             if v["user_approved"] else
             "The user's batch yes came before the tests guard reviewed this card, so it does not cover it. Show the user "
             "this card and ask again. " if v.get("blanket_approved") else "")
    if before:
        early = (f"The user approved {path} in an earlier session. Approvals last one session: ask the user again "
                 "before running it in this one. ") + early
    if cards.edited_since_approval(path, text, sid):
        early = (f"The card {path} was edited after the user approved it, so that approval no longer counts. Undo the edit "
                 "to continue under the old approval, or get a new yes for the edited card. Don't write results or run "
                 "notes into an approved card; put them in other files. ") + early
    lim_note = {"unapproved": f"\nThe accepted limits file {lim_file} is not approved yet, so it was not used: show it to the "
                              "user and ask them to approve it.",
                "expired": f"\nThe accepted limits file {lim_file} has expired, so it was not used: ask the user to renew it.",
                "no_expiry": f"\nThe accepted limits file {lim_file} has no `Expires: YYYY-MM-DD` line, so it was not used.",
                }.get(lim_status, "")
    items = "\n".join(f"  - {PLAIN[k]}" for k in v["failed"] if k in PLAIN)
    also = f"\nAlso fix these before retrying:\n{items}" if items else ""
    if not v["goal_found"]:
        return deny(early + "the user's goal for this test is not visible in the chat. State the goal on the card, quoting the user's "
                    "words, and ask the user to confirm it before retrying." + also,
                    "test goal not found; agent must confirm it with you")
    if v["failed"]:
        then = ("If you cannot improve it further, give the user your recommendation (accept the limits and run, or "
                "reject) with reasons, and wait for the user's decision." if revised else
                "Do not ask the user to approve yet: revise the card and retry, so the guard checks the improved test first.")
        return deny(f"{early}the test card {path} falls short on:\n{items}\nImprove the test using your own knowledge of the "
                    "project and the user's goal (the guard does not know how), or fix the card if it was wrong, then retry. "
                    + then + lim_note, "test blocked: " + "; ".join(PLAIN[k].split(" (")[0] for k in v["failed"] if k in PLAIN))
    return deny(f"{early}the card passed the checks. Give the user a recommendation (accept the limits and run, or reject the "
                "test) with reasons, quoting the card, and wait for the user's decision before retrying.",
                "test card ready; waiting for your accept/reject decision")


def main_decide(data):
    tgjudge.CALLS.clear()
    try:
        return decide(data)
    except Exception as e:  # fail open, but visibly
        log({"error": str(e)[:300], "tool": data.get("tool_name")})
        return {"systemMessage": f"tests-guard: check skipped ({str(e)[:120]})"}
    finally:
        if tgjudge.CALLS:  # every paid call, with its cost, so spend can be audited
            log({"cloud": list(tgjudge.CALLS), "cost": round(sum(c["cost"] for c in tgjudge.CALLS), 8),
                 "tool": data.get("tool_name"), "transcript": os.path.basename(data.get("transcript_path") or "")})


def main():
    out = main_decide(json.load(sys.stdin))
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()

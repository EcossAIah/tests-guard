#!/usr/bin/env python3
"""Tests guard, checkpoint 2 (Stop hook): test results reported without a test card.

Checkpoint 1 (tests_guard.py) blocks only near-certain tests before they run. A test it lets through is caught here,
when the agent reports its results: the agent may not end its turn until it writes a test card and tells the user
the results are unchecked.

Blocks at most once per stop (stop_hook_active), so the agent can't be trapped. Fails open, visibly.
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cards  # noqa: E402
import tgjudge  # noqa: E402
from tgjudge import reports_results  # noqa: E402
from switch import guard_off  # noqa: E402
from evidence import redact  # noqa: E402
from transcript import entries, main_transcript  # noqa: E402

from config import STATE  # noqa: E402
# Watch-only: log what would have been nudged, never nudge, so false fires can be counted before this checkpoint
# acts. Set False to let it act.
WATCH_ONLY = True
CARD_PATH = re.compile(r"[\w~./-]*tests/cards/[\w.-]+\.md|" + re.escape(cards.FALLBACK_DIR) + r"/[\w.-]+\.md")


def log(rec):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "log.jsonl"), "a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **rec}) + "\n")
    except OSError:
        pass


def _real_user(e):
    msg = e.get("message") or {}
    if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain") or msg.get("role") != "user":
        return False
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    # a background job's notification is not the user: its results belong to the turn that started the job
    return isinstance(c, str) and bool(c.strip()) and not c.lstrip().startswith(("<local-command", "<command-",
                                                                                  "<task-notification"))


def commands_this_turn(transcript_path):
    """Every tool the agent used since the user's last message: commands and subagent prompts in full, other tools
    (reading a job's output, a log file) by name and target, so a turn that only read results is still checked."""
    cmds = []
    try:
        for e in entries(transcript_path):
            if _real_user(e):
                cmds = []
                continue
            if e.get("type") != "assistant":
                continue
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    i = b.get("input") or {}
                    c = (i.get("command") or i.get("prompt") or (i.get("script") or "")[:200]
                         or i.get("file_path") or i.get("path") or i.get("task_id") or i.get("bash_id") or "")
                    cmds.append(f'{b.get("name")}: {c}'.rstrip(": "))
    except OSError:
        return []
    return cmds


def covered(data, message):
    """An approved card from this session, or a card the agent names in its message."""
    sid = data.get("session_id", "")
    if sid and any(r.get("session") == sid for r in cards._load().values() if isinstance(r, dict)):
        return True
    cwd = data.get("cwd") or os.getcwd()
    for p in CARD_PATH.findall(message):
        if os.path.isfile(os.path.normpath(os.path.join(cwd, os.path.expanduser(p)))):
            return True
    return False


def decide(data):
    if data.get("stop_hook_active"):
        return None
    message = (data.get("last_assistant_message") or "").strip()
    if not message or guard_off(main_transcript(data)):
        return None
    tp = data.get("transcript_path") or ""
    cmds = commands_this_turn(tp)
    if not cmds and os.path.isfile(tp):  # no tool used this turn, so no fresh results to check: skip the paid call
        return None  # (an unreadable transcript still gets checked)
    hit, p = reports_results(message, cmds)
    ok = hit and covered(data, message)
    log({"event": "stop", "reports": hit, "p": round(p, 3), "covered": ok, "would_block": hit and not ok,
         "watch_only": WATCH_ONLY, "commands": [redact(c)[:200] for c in cmds[-10:]], "message": redact(message)[-1500:],
         "transcript": os.path.basename(data.get("transcript_path") or "")})
    if not hit or ok or WATCH_ONLY:
        return None
    return {"decision": "block",
            "reason": "TESTS GUARD: this reply reports results of a test, benchmark, evaluation or comparison, and no test "
                      f"card covers it. Before ending: write a test card (template {cards.TEMPLATE}, in "
                      f"{cards.card_dir(data.get('cwd') or os.getcwd())}/<date>-<name>.md), tell the user these results are "
                      "unchecked and name the card's path, and give your recommendation. If the reply does not report test "
                      "results, say so in one line and end.",
            "systemMessage": "tests-guard: results reported without a test card; agent asked to write one"}


def main_decide(data):
    tgjudge.CALLS.clear()
    try:
        return decide(data)
    except Exception as e:  # fail open, but visibly
        log({"event": "stop", "error": str(e)[:300]})
        return {"systemMessage": f"tests-guard: end-of-turn check skipped ({str(e)[:120]})"}
    finally:
        if tgjudge.CALLS:
            log({"cloud": list(tgjudge.CALLS), "cost": round(sum(c["cost"] for c in tgjudge.CALLS), 8), "tool": "Stop",
                 "transcript": os.path.basename(data.get("transcript_path") or "")})


def main():
    out = main_decide(json.load(sys.stdin))
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()

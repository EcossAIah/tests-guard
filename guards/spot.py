"""Step 1: local d1:3b decides whether a shell command might start a test. Fast, free, fails open.

Off by default (LOCAL_SCREEN). Question wording and cut-offs come from a 711-command benchmark.
"""
import json, os, re, urllib.request

# Cloud-only by default: commands off the skip list go straight to the cloud check.
# Replay of 2,236 recent commands: 64 blocks vs 63 with d1 in front, no new wrong ones; frees ~3.7 GB of RAM and
# removes d1's cold-start timeouts (v4-bench/cloud_only.py). Set True to put d1 back in front.
LOCAL_SCREEN = False
URL = "http://localhost:11434/v1/systemone"
MODEL = "d1:3b"
KEEP_ALIVE = "30m"  # keep d1 loaded (3.3 GB) while the user is active
TIMEOUT = 15     # cold load of d1 takes ~6 s after Ollama unloads it
STARTS_TEST_CUT = 0.6
INSTALL_CUT = 0.7
YN = {"yes": "yes", "no": "no"}
QUESTIONS = {
    "starts_test": {"type": "choice", "criteria": YN, "instructions":
        "Does this action START running a test, evaluation, benchmark, experiment, latency/timing measurement, bake-off or comparison "
        "that will judge how well a system, tool, competitor or plan works (for example: running a benchmark or eval script, launching "
        "agents to answer test questions with a tool, re-running a test round, installing a candidate tool to trial it)? "
        "Answer no for reading files or results, searching, writing notes or docs, git, research, building test questions without running them, "
        "grading results already collected, and ordinary unit tests or builds."},
    "installs_candidate": {"type": "choice", "criteria": YN, "instructions":
        "Does this action install or set up a product, tool or service (for example a memory system, search tool, database or competitor product) "
        "in order to try it out, evaluate it, or compare it against other options? Answer no for installing a library or dependency that another "
        "tool needs, for updating tools already in use, and for anything that is not an install or setup."},
}


# Skip list (tests must never slip past it): commands that cannot run another program, install anything or start a test skip d1.
# Rules, all must hold, else d1 screens the command as before:
#  - every piece of a compound command (split on ; | || && & newline) is on SAFE, called by bare name
#    (`./cat` or `/tmp/x/ls` is some other program);
#  - nothing that runs code inside a command: $( ) ` ` <( ) >( ) =( ) (zsh), any "(" (zsh glob qualifiers
#    like *(e:'cmd':) run code), ${ } (zsh (e) flag), heredocs, VAR=... prefixes (TESTCARD=);
#  - the few list members that CAN run programs are fenced: find -exec/-ok/-delete, rg --pre, sort
#    --compress-program, git --ext-diff / -O; and those four take no $variables (a variable could hide those flags).
# Kept out on purpose: cp/mv/ln (can put a tool in place = install), curl/wget (latency checks), time, awk, xargs,
# env, open, sh/bash/zsh, python, node, make, npm, brew, pip, uv, cargo, and anything unknown.
SAFE = {"ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "echo", "printf", "pwd", "cd", "which",
        "type", "stat", "du", "df", "file", "date", "mkdir", "rmdir", "rm", "touch", "chmod", "sort", "uniq", "cut",
        "tr", "diff", "cmp", "comm", "paste", "column", "nl", "od", "xxd", "shasum", "md5", "basename", "dirname",
        "realpath", "readlink", "jq", "tree", "tee", "true", "false", "test", "[", "[[", "read", "sleep", "whoami",
        "id", "uname", "hostname", "sw_vers", "printenv", "ps", "pgrep", "lsof", "kill", "find", "git", "sed"}
GIT_SAFE = {"status", "log", "diff", "show", "branch", "rev-parse", "remote", "ls-files", "blame", "grep"}  # no add/commit: hooks run scripts
FENCED = {"find", "git", "rg", "sort"}
RUNS_CODE = re.compile(r"\$\(|`|<\(|>\(|=\(|\(|\$\{|<<")
FENCED_FLAGS = re.compile(r"\s-(?:exec|execdir|ok|okdir|delete)\b|--pre\b|--compress-program|--ext-diff|"
                          r"\s-O|--open-files-in-pager")
PIECES = re.compile(r"\|\||&&|[;|\n]|(?<![>&])&(?![>&])")
LEAD_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "rtk"}  # the command after them is checked
CLOSERS = {"done", "fi", "else", "do", "then"}
GNU_SED = ("/opt/homebrew/opt/gnu-sed", "/usr/local/opt/gnu-sed")  # GNU sed's `e` command runs programs; macOS sed has none


def _safe_piece(words):
    while words and words[0] in LEAD_KEYWORDS:
        words = words[1:]
    if not words or words[0] in CLOSERS or words[0].startswith("#"):
        return True
    if words[0] == "for":  # `for NAME in words...`: the list is plain words ($( ) and ( are already refused)
        return len(words) >= 2 and words[1].isidentifier() and (len(words) == 2 or words[2] == "in")
    cmd, piece = words[0], " " + " ".join(words)
    if cmd not in SAFE:  # bare names only, so "/" or "=" (VAR=...) never match
        return False
    if cmd == "sed" and any(os.path.exists(p) for p in GNU_SED):
        return False
    if cmd in FENCED and ("$" in piece or FENCED_FLAGS.search(piece)):
        return False
    if cmd == "git" and (len(words) < 2 or words[1] not in GIT_SAFE):
        return False
    return True


def safe_command(command):
    """True only when every piece of the command passes the rules above."""
    if not command.strip() or RUNS_CODE.search(command):
        return False
    return all(_safe_piece(piece.split()) for piece in PIECES.split(command))


def action_body(tool_input, cap=20000):
    """What the action will do: a shell command, a subagent prompt, or a workflow script (inline or from scriptPath)."""
    text = tool_input.get("command") or tool_input.get("prompt") or tool_input.get("script") or ""
    path = tool_input.get("scriptPath")
    if not text and path:
        try:
            with open(os.path.expanduser(path), encoding="utf-8", errors="ignore") as f:
                text = f.read(cap)
        except OSError:
            text = ""
    return text


def action_text(tool, tool_input, cap=2000):
    text = action_body(tool_input)
    return f'tool: {tool}\ndescription: {tool_input.get("description", "")}\ncontent:\n{text[:cap]}'


def _post(body):
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def _p_yes(resp, name):
    return (((resp.get("answers") or {}).get(name) or {}).get("probabilities") or {}).get("yes", 0.0)


def spot(tool, tool_input):
    if tool != "Bash":  # subagent launches and workflows always go to step 2
        return {"flag": True, "starts_test": None, "installs_candidate": None, "skipped": "subagent"}
    if safe_command(tool_input.get("command", "")):
        return {"flag": False, "starts_test": None, "installs_candidate": None, "skipped": None, "safe_list": True}
    if not LOCAL_SCREEN:
        return {"flag": True, "starts_test": None, "installs_candidate": None, "skipped": "cloud-only"}
    try:
        resp = _post({"model": MODEL, "keep_alive": KEEP_ALIVE, "state": {"action": action_text(tool, tool_input)}, "questions": QUESTIONS})
    except Exception as e:
        return {"flag": False, "starts_test": None, "installs_candidate": None, "skipped": f"ollama: {str(e)[:120]}"}
    st, ic = _p_yes(resp, "starts_test"), _p_yes(resp, "installs_candidate")
    return {"flag": st >= STARTS_TEST_CUT or ic >= INSTALL_CUT, "starts_test": st, "installs_candidate": ic, "skipped": None}

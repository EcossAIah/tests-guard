"""The OpenRouter Decisions call and the chat reader.

Adapted from decision-guard (https://github.com/EcossAIah/decision-guard). A copy, not an import, so the two guards
can be installed and updated separately.
"""
import json, os, re, time, urllib.error, urllib.request

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import MODEL as DEFAULT_MODEL, api_key  # noqa: E402

ENDPOINT = os.environ.get("TESTS_GUARD_ENDPOINT", "https://openrouter.ai/api/alpha/decisions")

# A "too many requests" reply (HTTP 429) is tried again after these waits (seconds), longer if the service asks,
# but only while the wait plus RETRY_ROOM seconds for the new try still fits the caller's time limit.
RETRY_WAITS = (2, 4)
RETRY_ROOM = 3


class ContentRejected(RuntimeError):
    """The request itself was refused (400/413/422)."""


class JudgeUnavailable(RuntimeError):
    """Network down, service error, rate limit, missing key."""


def post(body, timeout=120):
    key = api_key()
    if not key:
        raise JudgeUnavailable("no OpenRouter API key (plugin setting, ~/.config/tests-guard/.env, or OPENROUTER_API_KEY)")
    body = {**body, "provider": {"data_collection": "deny"}}
    req = urllib.request.Request(ENDPOINT, json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    deadline, waits = time.time() + timeout, list(RETRY_WAITS)
    while True:
        try:
            with urllib.request.urlopen(req, timeout=max(1, deadline - time.time())) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            msg = f"HTTP {e.code}: {e.read()[:200].decode(errors='ignore')}"
            if e.code in (400, 413, 422):
                raise ContentRejected(msg)
            if e.code == 429 and waits:  # "too many requests": wait and try again, if the time limit allows
                asked = (e.headers.get("Retry-After") or "") if e.headers else ""
                wait = max(waits.pop(0), int(asked) if asked.isdigit() else 0)
                if time.time() + wait + RETRY_ROOM <= deadline:
                    time.sleep(wait)
                    continue
            raise JudgeUnavailable(msg)
        except ValueError as e:
            raise JudgeUnavailable(f"unreadable response: {e}")
        except (urllib.error.URLError, OSError) as e:
            raise JudgeUnavailable(f"network: {e}")


def cd_dirs(command, cwd):
    """Folders the command cd's into (e.g. `cd notes && python edit.py`)."""
    out, toks = [], re.sub(r"&&|\|\||[;|()]", " ", command).split()
    for i, tok in enumerate(toks[:-1]):
        if tok == "cd":
            p = os.path.normpath(os.path.join(cwd, os.path.expanduser(toks[i + 1].strip("'\""))))
            if os.path.isdir(p):
                out.append(p)
    return out


# ---------- conversation from the transcript ----------

CONTEXT_CHARS = 40000  # ~10K tokens of conversation
ANSWER_CHARS = 12000
PAIR_CHARS = 600
_ANSWERED = re.compile(r"^\s*(?:The user answered|User has answered|Your questions? (?:has|have) been answered)", re.I)


def _text(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def _strip_reminders(t):
    while "<system-reminder>" in t and "</system-reminder>" in t:
        a = t.index("<system-reminder>")
        b = t.index("</system-reminder>", a) + len("</system-reminder>")
        t = t[:a] + t[b:]
    return t.strip()


def conversation(transcript_path):
    """USER/ASSISTANT turns, newest kept, within CONTEXT_CHARS. Question-dialog answers count as USER."""
    from transcript import entries
    turns, asks = [], set()
    try:
        for e in entries(transcript_path):
            if e.get("isMeta") or e.get("isSidechain"):
                continue
            msg = e.get("message") or {}
            role, content = msg.get("role"), msg.get("content")
            if e.get("type") == "user" and role == "user":
                if isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            r = _text(b.get("content")) if not isinstance(b.get("content"), str) else b["content"]
                            if (b.get("tool_use_id") in asks and not b.get("is_error")) or _ANSWERED.match(r):
                                turns.append(("USER (answered a question)", r[:ANSWER_CHARS]))
                t = _strip_reminders(_text(content))
                if t and not t.startswith("<local-command") and not t.startswith("<command-"):
                    turns.append(("USER", t[:3000]))
            elif e.get("type") == "assistant":
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                        asks.add(b.get("id"))
                t = _text(content).strip()
                if t:
                    turns.append(("ASSISTANT", t[:1500]))
    except OSError:
        return ""
    return pack(turns)


def pack(turns, budget=CONTEXT_CHARS):
    limit = budget
    for _ in range(4):
        out = _pack(turns, limit)
        if len(out) <= budget:
            return out
        limit -= len(out) - budget + 500
    return out[-budget:]


def _pack(turns, budget):
    """Every USER message first (newest first), then the agent message each answered (shortened), then recent messages."""
    budget -= 1000
    keep, used = {}, 0

    def take(i, text):
        nonlocal used
        old = keep.get(i)
        c = len(text) - (len(old) if old is not None else -(len(turns[i][0]) + 3))
        if used + c > budget:
            return False
        keep[i], used = text, used + c
        return True

    users = [i for i in reversed(range(len(turns))) if turns[i][0].startswith("USER")]
    for i in users:
        if not take(i, turns[i][1]):
            break
    for i in users:
        j = i - 1
        if i in keep and j >= 0 and turns[j][0] == "ASSISTANT" and j not in keep:
            t = turns[j][1]
            if not take(j, t[:PAIR_CHARS] + (" [...]" if len(t) > PAIR_CHARS else "")):
                break
    for i in reversed(range(len(turns))):
        if keep.get(i) != turns[i][1] and not take(i, turns[i][1]):
            break
    out, gap = [], 0
    for i, (role, t) in enumerate(turns):
        if i in keep:
            if gap:
                out.append(f"[... {gap} message{'s' if gap > 1 else ''} left out ...]")
                gap = 0
            out.append(f"{role}: {keep[i]}")
        else:
            gap += 1
    if gap:
        out.append(f"[... {gap} message{'s' if gap > 1 else ''} left out ...]")
    return "\n".join(out)

"""The agent's own recent words: why it is about to run this action.

User turns are left out on purpose (a bare "okay" to an agent's suggestion
carries no evidence). Inside a subagent, its own transcript is read, not the parent's.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from transcript import entries  # noqa: E402

MAX_CHARS = 2000
MAX_MSGS = 3


def _transcript(transcript_path, agent_id):
    if not agent_id:
        return transcript_path
    session_dir = transcript_path[:-6] if transcript_path.endswith(".jsonl") else transcript_path
    sub = os.path.join(session_dir, "subagents", f"agent-{agent_id}.jsonl")
    return sub if os.path.isfile(sub) else transcript_path


def agent_messages(transcript_path, agent_id=None, upto_tool_use_id=None, max_chars=MAX_CHARS, max_msgs=MAX_MSGS):
    texts = []
    try:
        for e in entries(_transcript(transcript_path, agent_id)):
            msg = e.get("message") or {}
            if e.get("type") != "assistant" or not isinstance(msg.get("content"), list):
                continue
            stop = False
            for b in msg["content"]:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    texts.append(b["text"].strip())
                elif b.get("type") == "tool_use" and upto_tool_use_id and b.get("id") == upto_tool_use_id:
                    stop = True
                    break
            if stop:
                break
    except OSError:
        return ""
    out = "\n---\n".join(texts[-max_msgs:])
    return out[-max_chars:]


def user_turns_hash(transcript_path):
    """Fingerprint of the USER's own messages (same rules as the decision guard's conversation()).
    Changes only when the user says something new, so an unchanged hash means the judge's
    'did the user approve?' answer cannot have changed."""
    import hashlib, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from shared import _text, _strip_reminders
    h = hashlib.sha256()
    try:
        for e in entries(transcript_path):
            msg = e.get("message") or {}
            if e.get("isMeta") or e.get("isSidechain") or e.get("type") != "user" or msg.get("role") != "user":
                continue
            content = msg.get("content")
            if isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        r = b["content"] if isinstance(b.get("content"), str) else _text(b.get("content"))
                        if "answered" in r and "question" in r.lower():
                            h.update(r.encode("utf-8", "ignore"))
            t = _strip_reminders(_text(content))
            if t and not t.startswith("<local-command") and not t.startswith("<command-"):
                h.update(t.encode("utf-8", "ignore"))
    except (OSError, TypeError):
        return "none"
    return h.hexdigest()

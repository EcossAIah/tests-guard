"""Reads a chat transcript from Claude Code or Codex, always as Claude Code-shaped entries.

Claude Code lines pass through unchanged. A Codex rollout (first line `session_meta`) is translated:
  - the user's own messages (`UserMessage` items; not AGENTS.md or developer text) -> user entries;
    `$tests-guard off` / `/tests-guard off` typed by the user -> the same entry Claude Code saves for the slash command
  - assistant messages -> assistant entries with text blocks
  - shell commands the agent ran (`CommandExecution` items) -> assistant tool_use blocks named Bash
So every reader in the guard works on both without knowing which agent wrote the file.
"""
import glob, json, os, re

CODEX_SESSIONS = os.path.expanduser("~/.codex/sessions")
SWITCH = re.compile(r"^\s*[/$](?:tests-guard:)?tests-guard\s+(on|off)\s*$", re.I)


def _lines(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                yield json.loads(raw)
            except ValueError:
                continue


def is_codex(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return json.loads(f.readline() or "{}").get("type") == "session_meta"
    except (OSError, ValueError, TypeError):
        return False


def _user(text):
    m = SWITCH.match(text)
    if m:
        text = f"<command-name>/tests-guard</command-name>\n<command-args>{m.group(1).lower()}</command-args>"
    return {"type": "user", "message": {"role": "user", "content": text}}


def _codex(path):
    for e in _lines(path):
        p = e.get("payload") or {}
        if e.get("type") == "event_msg" and p.get("type") == "item_completed":
            item = p.get("item") or {}
            if item.get("type") == "UserMessage":
                text = "\n".join(c.get("text", "") for c in item.get("content") or [] if isinstance(c, dict))
                if text.strip():
                    yield _user(text)
            elif item.get("type") == "CommandExecution":
                cmd = item.get("command")
                cmd = cmd[-1] if isinstance(cmd, list) and cmd else cmd
                if isinstance(cmd, str) and cmd:
                    yield {"type": "assistant", "message": {"role": "assistant", "content": [
                        {"type": "tool_use", "id": item.get("id"), "name": "Bash", "input": {"command": cmd}}]}}
        elif e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
            text = "\n".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict))
            if text.strip():
                yield {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


_CACHE = {}  # one hook run reads the same transcript several times; parse it once


def entries(path):
    """Claude Code-shaped entries. Raises OSError like open() when the file can't be read."""
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = list(_codex(path)) if is_codex(path) else list(_lines(path))
    return _CACHE[key]


def main_transcript(data):
    """The main chat's transcript. A Codex subagent's hook gets the subagent's own rollout; the user's messages
    (approvals, the on/off switch) live in the parent's, found by the session id the hook also gets."""
    path = data.get("transcript_path") or ""
    sid = data.get("session_id") or ""
    if not data.get("agent_id") or not sid or not is_codex(path):
        return path
    found = glob.glob(os.path.join(CODEX_SESSIONS, "*", "*", "*", f"rollout-*-{glob.escape(sid)}.jsonl"))
    return found[0] if found else path

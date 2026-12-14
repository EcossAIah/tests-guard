"""Per-session on/off switch: the user types `/tests-guard off` or `/tests-guard on`.

Only a slash command the USER typed counts: Claude Code saves it as a user entry whose text is
`<command-name>/tests-guard</command-name> ... <command-args>off</command-args>`. Tool results, assistant
text and subagent (sidechain) entries are skipped, so an agent cannot switch the guard off itself.
The latest on/off wins; on by default. Subagents' hooks get the main chat's transcript, so they follow it.
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from transcript import entries  # noqa: E402

NAME = re.compile(r"<command-name>/(?:tests-guard:)?tests-guard</command-name>")  # plugin commands are namespaced
ARGS = re.compile(r"<command-args>\s*(on|off)\s*</command-args>", re.I)


def guard_off(transcript_path):
    off = False
    try:
        for e in entries(transcript_path):
            msg = e.get("message") or {}
            content = msg.get("content")
            if (e.get("type") != "user" or msg.get("role") != "user" or e.get("isSidechain")
                    or not isinstance(content, str) or not content.lstrip().startswith("<command-")):
                continue
            m = ARGS.search(content) if NAME.search(content) else None
            if m:
                off = m.group(1).lower() == "off"
    except (OSError, TypeError):
        return False
    return off

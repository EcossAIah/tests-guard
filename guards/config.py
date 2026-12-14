"""Where the guard keeps things, and which key and model it uses. Each one can be changed with an environment variable.

Same values under Claude Code and Codex, so both agents share one set of approvals and one log.
"""
import os


def _path(env, default):
    return os.path.abspath(os.path.expanduser(os.environ.get(env) or default))


# Approvals, remembered verdicts, log. Actions naming this folder are blocked, so its name must stay distinctive.
STATE = _path("TESTS_GUARD_STATE", "~/.claude/hooks/.tests-guard")
# Test cards made outside any git repo (inside a repo they go in <repo>/tests/cards/).
FALLBACK_CARDS = _path("TESTS_GUARD_CARDS", "~/.claude/hooks/tests-guard/cards")

DEFAULT_MODEL = "perplexity/pplx-decider-v1.2"
MODEL = (os.environ.get("TESTS_GUARD_MODEL") or os.environ.get("CLAUDE_PLUGIN_OPTION_DECISION_MODEL") or "").strip() \
    or DEFAULT_MODEL

# OpenRouter key, first found wins: the Claude Code plugin setting, the guard's own env file, the decision guard's env file
# (one key can serve both), then OPENROUTER_API_KEY from the environment.
ENV_FILES = [_path("TESTS_GUARD_ENV_FILE", "~/.config/tests-guard/.env"), _path("DECISION_GUARD_ENV_FILE", "~/.config/decision-guard/.env")]


def _from_file(path):
    try:
        with open(path) as f:
            for line in f:
                if line.strip().startswith("OPENROUTER_API_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if k:
                        return k
    except OSError:
        pass
    return None


def api_key():
    k = os.environ.get("CLAUDE_PLUGIN_OPTION_OPENROUTER_API_KEY", "").strip()
    if k:
        return k
    for f in ENV_FILES:
        k = _from_file(f)
        if k:
            return k
    return os.environ.get("OPENROUTER_API_KEY", "").strip() or None

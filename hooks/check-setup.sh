#!/bin/sh
# Runs at session start. The guard lets actions through when it can't run, so a broken setup must be loud.
# Plain sh on purpose: it has to work when Python is the thing that's missing. Prints nothing when all is well.

problems=""
add() { problems="${problems}${problems:+ }$1"; }

if ! command -v python3 >/dev/null 2>&1; then
  add "python3 was not found, so no tests are being checked. Install Python 3.9 or newer."
elif ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
  add "python3 is older than 3.9, so no tests are being checked. Install Python 3.9 or newer."
fi

has_key() { grep -Eq "^[[:space:]]*OPENROUTER_API_KEY=[\"']?[^\"'[:space:]]" "$1" 2>/dev/null; }
if [ -z "$CLAUDE_PLUGIN_OPTION_OPENROUTER_API_KEY" ] && [ -z "$OPENROUTER_API_KEY" ] &&
   ! has_key "${TESTS_GUARD_ENV_FILE:-$HOME/.config/tests-guard/.env}" &&
   ! has_key "${DECISION_GUARD_ENV_FILE:-$HOME/.config/decision-guard/.env}"; then
  add "No OpenRouter API key is set, so no tests are being checked. In Claude Code type /plugin configure tests-guard@tests-guard; in Codex put OPENROUTER_API_KEY=... in ~/.config/tests-guard/.env."
fi

# A manual install from before the plugin would run every check twice, and pay twice.
# (Plugin hooks are never stored in these two files, so any mention there is a manual install.)
if grep -qs 'tests_guard.py' "$HOME/.claude/settings.json" "$HOME/.codex/hooks.json"; then
  add "The guard is also installed by hand (in ~/.claude/settings.json or ~/.codex/hooks.json), so every check runs and is paid for twice. Remove those hook entries."
fi

[ -z "$problems" ] && exit 0

# Only fixed text goes in the message above, so it needs no JSON escaping (paths and keys are never included).
msg="tests-guard: $problems"
printf '{"systemMessage": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s Tell the user about this."}}\n' "$msg" "$msg"

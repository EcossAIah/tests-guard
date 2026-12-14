# Changelog

Newest first.

## 0.1.0 (2026-12-14): first release as a plugin

- Installs as a plugin in Claude Code and Codex, from one repo.
- Codex support: reads Codex chat files (`guards/transcript.py`); watches shell commands (and `apply_patch`, only to protect the guard's records); a Codex subagent's commands are checked, and approvals and the on/off switch are read from the main chat.
- Settings in one place (`guards/config.py`): key, model, state folder, cards folder, each overridable by environment variable. Claude Code also takes the key and model as plugin settings.
- Session-start check warns about a missing Python, a missing key, or a second hand-made install.
- On/off per session: `/tests-guard:tests-guard on|off` (Claude Code), `$tests-guard on|off` (Codex).
- Carried over from the private versions: test cards, card judge, approval tied to the exact card text and given after the guard's review, blanket yes for a batch, `NOT_A_TEST` honoured only as a retry of a blocked action, end-of-turn check (watch-only), retry on HTTP 429, remembered verdicts.

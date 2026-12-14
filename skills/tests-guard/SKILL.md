---
name: tests-guard
description: Turn the tests guard on or off for this session only. Use when the user types the tests-guard command with `on` or `off` (Claude Code `/tests-guard:tests-guard off`, Codex `$tests-guard off`).
---
The tests guard reads this command itself from the user's message; you do nothing to apply it.

Reply with one line only:
- `off`: "Tests guard is off for this session. Use the same command with `on` to turn it back on."
- `on`: "Tests guard is on for this session."
- anything else: "Use the command with `on` or `off`. It is on unless turned off."

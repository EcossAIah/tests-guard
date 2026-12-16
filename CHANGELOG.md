# Changelog

Newest first.

## 0.2.1 (2026-12-16)

- Fix (security review): a folder could pass as a worktree of an approved card's repo by holding a hand-written one-line `.git` file. Worktrees now count only when git's own records agree (the repo lists the worktree and points back to it).
- Fix (security review): the end-of-turn check skipped turns that only read results (a log file, a background job's output) or that came from a finished background job's notification. It now skips only turns with no tool use at all, and a job's notification no longer starts a new turn.
- Fix: a command whose text only mentions the card prefix (say, a note about it) was read as naming a card and blocked. Only a `.md` path now counts as a named card.

## 0.2.0 (2026-12-16)

- Approvals last one session (and its subagents). Before, an approved card stayed approved forever: any later session could re-run it, any number of times, even after the setup changed. A card approved in an earlier session needs only a new yes, with no revise loop.
- A batch yes covers only the cards the guard reviewed before it. Before, "yes, run the lab tests" also covered cards written afterwards, with no limit.
- Accepted limits: `tests/accepted-limits.md` lists gaps the user accepts for all of a project's tests, each with the tests it covers, plus an expiry date. The user approves it once; until it expires or changes, the judge doesn't fail a card for those gaps when the test is in scope and its goal doesn't need the real setting. It never approves a test.
- Old approvals (from before this version) no longer count; those cards need one new yes.

## 0.1.4 (2026-12-16)

- The repo moved to github.com/Pranalex/tests-guard. Install with `claude plugin marketplace add Pranalex/tests-guard`; the old address redirects.

## 0.1.3 (2026-12-15)

- When an approved card was edited, the block now says so: undo the edit, or get a new yes. Before, agents that wrote run notes into the card lost the approval with no hint why, and some reached for `NOT_A_TEST` instead.
- The card template and the guard's how-to now say: name the card in every step of the test (setup and cleanup too), and don't edit a card once it's approved.
- All worktrees of one repo count as one project: a card approved in one worktree covers its steps run from another.

## 0.1.2 (2026-12-14)

- Fix: an action that names a test card (`TESTCARD=` or `Test card:`) is always checked against that card. Before, the "is this a test?" screen ran first, and a run it misread (a data build started over ssh, scored 0.09) went ahead without the card's review or the user's yes. Also skips that paid screen when a card is named.

## 0.1.1 (2026-12-14)

- End-of-turn check skips its paid call when no commands ran that turn (nothing fresh to report). An unreadable chat file is still checked.

## 0.1.0 (2026-12-14): first release as a plugin

- Installs as a plugin in Claude Code and Codex, from one repo.
- Codex support: reads Codex chat files (`guards/transcript.py`); watches shell commands (and `apply_patch`, only to protect the guard's records); a Codex subagent's commands are checked, and approvals and the on/off switch are read from the main chat.
- Settings in one place (`guards/config.py`): key, model, state folder, cards folder, each overridable by environment variable. Claude Code also takes the key and model as plugin settings.
- Session-start check warns about a missing Python, a missing key, or a second hand-made install.
- On/off per session: `/tests-guard:tests-guard on|off` (Claude Code), `$tests-guard on|off` (Codex).
- Carried over from the private versions: test cards, card judge, approval tied to the exact card text and given after the guard's review, blanket yes for a batch, `NOT_A_TEST` honoured only as a retry of a blocked action, end-of-turn check (watch-only), retry on HTTP 429, remembered verdicts.

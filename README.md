# tests-guard

[![License](https://img.shields.io/github/license/Pranalex/tests-guard)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](guards)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-D97757)](#install)
[![Codex plugin](https://img.shields.io/badge/Codex-plugin-000000)](#install)

A plugin for Claude Code and Codex that checks a test **before it runs**: does it measure what you actually asked for, the way the real system works, within your machine's limits?

## Why this exists

Agents design tests themselves, run them, and report the results as done. You can't tell whether a test matches your goal. Cases this was built from:

- A competitor tested with its main feature switched off.
- Benchmark scripts that returned hard-coded numbers.
- A tool's data measured with other tools instead of the tool's own search.

Each result looked fine in the agent's report.

## How it works

```mermaid
flowchart TD
    A[Agent runs a shell command or launches a subagent] --> B{Plain read-only command?}
    B -- yes --> RUN[Runs]
    B -- no --> C{Names a test card you approved in this session?}
    C -- yes --> D{Step of that same test?}
    D -- yes --> RUN
    D -- no --> BLOCK1[Blocked: write a card for this test]
    C -- no --> E{Decision model: does this start a test, benchmark, eval or tool trial?}
    E -- no --> RUN
    E -- yes --> F{Card named and complete?}
    F -- no --> BLOCK2[Blocked: write a test card]
    F -- yes --> G{Decision model judges card + chat + real evidence}
    G -- falls short --> BLOCK3[Blocked: improve the test, retry]
    G -- sound --> H{User approved this exact card in chat, in this session, after the guard reviewed it?}
    H -- no --> BLOCK4[Blocked: agent gives you a run/reject recommendation]
    H -- yes --> RUN
```

1. **Test card.** Before a test runs, the agent writes `tests/cards/<date>-<name>.md` from [the template](guards/CARD_TEMPLATE.md): your goal in your words, real-world fit, environment limits, compromises, how representative it is, possible fixes, a recommendation, and evidence files. It names the card in the command: `TESTCARD=<path> <command>`.
2. **Judge.** A decision model reads the card, the chat, and the real evidence (the command, the scripts it runs, the files the card lists). It blocks until the test matches your goal and the real setup, within the limits. Gaps you accepted for the whole project (see below) don't block, for tests inside their scope.
3. **Your call.** The agent recommends run or reject, with reasons. The test runs only after you approve **that exact card**, after the guard has reviewed it. Your yes lasts for that session (and its subagents). Editing the card, or running it in a new session, needs a new yes; for a card you approved before, that's one question, with no revise loop.
4. **End of turn.** If the agent reports test results with no card, that's logged. It can also make the agent write a card and say the results are unchecked: set `WATCH_ONLY = False` in `guards/stop_guard.py`.

Ordinary unit tests and builds of your own project pass.

One yes can cover a batch of tests (a workflow, several subagents). It covers only the cards the guard reviewed before your yes, so you see the exact list. Cards written after it need their own yes.

### Accepted limits

Gaps you accept for all of a project's tests (say, a lab that only uses small models, or runs with hooks off) go in `tests/accepted-limits.md`, from [the template](guards/LIMITS_TEMPLATE.md). Each limit says which tests it covers, and the file has an `Expires:` date. You approve it once in chat; the guard keeps that yes in every session (and every worktree of the repo) until it expires or the file changes. The judge then doesn't block a card for a gap on the list, if the test is in that limit's scope and its goal doesn't need the real setting. Each test still needs your yes.

### Not a test?

When the guard blocks something that isn't a test, the agent retries the same action within 30 minutes with `NOT_A_TEST="<why>"` in front of it. The reason is logged. A `NOT_A_TEST` on an action the guard hasn't blocked is ignored.

### Turn it off for one session

| Agent | Off | On |
|---|---|---|
| Claude Code | `/tests-guard:tests-guard off` | `/tests-guard:tests-guard on` |
| Codex | `$tests-guard off` | `$tests-guard on` |

Only what you type counts. An agent can't switch it off.

## What it watches

| Tool | How |
|---|---|
| Shell (`Bash`) | Plain read-only commands (`ls`, `grep`, `git status`, …) pass at once. Others go to the decision model. |
| Subagents and workflows (Claude Code) | Always go to the decision model. |
| Subagents (Codex) | Codex encrypts the launch prompt, so the launch isn't checked. Each subagent's shell commands are. |
| File writes | Only to stop an agent writing the guard's own approval records. |

## Cost

It uses the OpenRouter Decisions API, default model `perplexity/pplx-decider-v1.2`.

| Call | When |
|---|---|
| `is_test` | A shell command off the read-only list, or a subagent/workflow launch |
| `is_step` | An action naming an approved card |
| `judge_card` | A real test with a complete card. Reused while the card, evidence and your messages are unchanged. |
| `reports_results` | End of a turn in which commands ran: does the reply report test results? |

Every paid call and its cost is logged in the state folder (`log.jsonl`). Measured in our own use: about $0.002 over two days of normal work.

## Install

Requirements: Python 3.9+ (standard library only), macOS or Linux, an [OpenRouter](https://openrouter.ai) API key.

### Claude Code

```bash
claude plugin marketplace add Pranalex/tests-guard
claude plugin install tests-guard@tests-guard
```

Then add your key inside Claude Code:

```
/plugin configure tests-guard@tests-guard
```

### Codex

```bash
codex plugin marketplace add Pranalex/tests-guard
codex plugin add tests-guard@tests-guard
```

Codex can't read plugin settings, so put the key in a file:

```bash
mkdir -p ~/.config/tests-guard
echo 'OPENROUTER_API_KEY=sk-or-...' > ~/.config/tests-guard/.env
chmod 600 ~/.config/tests-guard/.env
```

Then trust the plugin's hooks in Codex (`/hooks`). Codex skips hooks you haven't trusted.

If you use [decision-guard](https://github.com/Pranalex/decision-guard), its key file (`~/.config/decision-guard/.env`) works too.

A missing Python or key shows a warning when a session starts.

## Settings

| Variable | Default | What |
|---|---|---|
| `TESTS_GUARD_ENV_FILE` | `~/.config/tests-guard/.env` | File holding `OPENROUTER_API_KEY=` |
| `TESTS_GUARD_MODEL` | `perplexity/pplx-decider-v1.2` | Decision model (Claude Code: also the plugin setting) |
| `TESTS_GUARD_STATE` | `~/.claude/hooks/.tests-guard` | Approvals, remembered verdicts, log. Actions naming it are blocked. |
| `TESTS_GUARD_CARDS` | `~/.claude/hooks/tests-guard/cards` | Cards for work outside any git repo |
| `TESTS_GUARD_ENDPOINT` | OpenRouter Decisions API | Where decision-model requests go |

Key lookup order: Claude Code plugin setting, `TESTS_GUARD_ENV_FILE`, decision-guard's key file, then `OPENROUTER_API_KEY`.

Claude Code and Codex share the same state folder, so approvals and the log are in one place.

## Known limits

- **Fails open.** If the model can't be reached or anything crashes, the action runs, with a visible `tests-guard: check skipped` message.
- **Text check on the records.** A shell command naming the state folder is blocked; a path built in pieces gets past it.
- **Not watched:** MCP and browser tools, and an agent "testing by hand" with read and search tools.
- **The judge sees the newest ~40,000 characters of chat.** For an older goal, the agent quotes it on the card and asks you to confirm.
- **Codex subagent launches** aren't checked (encrypted prompt); their commands are.
- **Chat sent to the judge isn't redacted.** Commands and files are. Requests go with `data_collection: deny`.

## Development

```bash
python3 -m unittest discover -s tests -t .
```

`guards/` holds the hook code; `guards/transcript.py` reads both Claude Code and Codex chat files.

## License

Apache-2.0

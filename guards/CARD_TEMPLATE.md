# Test card: <short name>

Status: Agent proposal - not approved by the user (until the user approves running this test in chat)

Fill every section. Write the card in the project's `tests/cards/`, or, outside a git repo, in the folder the guard names (default `~/.claude/hooks/tests-guard/cards/`). Then name it in the action:
- Shell: `TESTCARD=<path> <command>`
- Subagent prompt: a line `Test card: <path>`

## Goal
What the user wants this test to prove. Quote the user's words from the chat, with the date.

## Real-world fit
How the tested system is set up compared to how it really ships: version, features on or off (and their defaults), real data or synthetic, the same path a real user takes.

## Environment limits
What this machine or setup can't do: RAM, no GPU, Rosetta, privacy rules (no third-party services for private data), speed, cost.

## Compromises
Every gap between this test and real use, one per line.

## How representative
How far the results can be trusted, and why. What they can and can't claim.

## Possible fixes
What would close each gap. If none, say why for each environment limit. "None" alone is not accepted.

## Recommendation
Accept-and-run or reject, with reasons. The user makes the final call.

## Evidence files
Paths the judge should read to check this card: config files, test scripts, question sets. One per line.

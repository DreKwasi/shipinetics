# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Solo developers who let a coding agent write most of their code. They want to know that the result works before they merge it. Teams are a second audience.

## Product Purpose
Shipinetics is a free, MIT-licensed plugin for Claude Code and Antigravity. It gives the agent one way to work on each task, and it stops the agent when it breaks the most important rules.

## Positioning
Code checks the rules, not only a prompt. The agent that writes the code can't use its edit tools on test files, and it can't open a pull request until every check passes on that exact code.

## Capabilities and Constraints
- The facts come from the README and `scripts/py/hooks.py` in the repository. The version comes from `plugin.json`.
- The guards read command text. An agent can evade one with a script that it writes. The page must not claim that evasion is impossible.
- The test rule covers the edit tools of Claude Code, not shell commands. Antigravity doesn't enforce it.
- The test rule and the pull request gate start only after `/shipinetics:setup`.
- The secrets guard doesn't protect `.env` by default. A project adds it to `.shipinetics/secret-paths`.
- The task loop and the reviews are instructions. Code doesn't enforce them.
- Codex, Copilot and OpenCode don't work yet. The page doesn't list them.

## Brand Commitments
- Black, white and greys only. No accent colour.
- The main action is to copy the install command. GitHub is a quiet second link.
- No support section and no star count for now.

## Evidence on Hand
The guard replies are real. There are no customers, quotes, benchmarks or usage numbers, so the page must not suggest any.

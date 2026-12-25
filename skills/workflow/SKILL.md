---
name: workflow
description: The standard task loop for any coding task in a shipinetics-set-up repo, from orienting and choosing a route (with the companion skills each route uses) through spec, implementation, tests, running the app, verification, review, wrap-up, and then the review comments, CI failures and merge conflicts on your PR. Use at the start of any feature, bug fix or refactor, including bug reports, error reports and Sentry issues (the fix comes first, then a regression test from test-writer), and whenever you're unsure what step comes next.
---

# The task loop

> Paths below are Shipinetics's defaults. A project can map them elsewhere in `.shipinetics/config`: run `shipinetics-config` to see this project's actual paths and commands, and use those.
>
> Text for people (docs, worksheets, reports, PR descriptions, commit messages, review comments, replies, and each label on a board, diagram or table): write it in ASD-STE100, by the plain-language guide (`${CLAUDE_PLUGIN_ROOT}/skills/explain/plain-language.md`). Where the text describes structure or flow (a call path, a data flow, states or steps), show it on a Whiteboard. In a committed file, also put a Mermaid diagram and a link to the Whiteboard, because GitHub and other people cannot open your Whiteboard. Without Whiteboard, use Mermaid only. shipinetics:explain has the rules.

This is how every task runs, interactive or autonomous. Skip steps only where the size table says you can. If the project has its own `AGENT_WORKFLOW.md`, it overrides anything here that conflicts.

## Sizes

| Size | Looks like | Skip |
|---|---|---|
| **XS** | Typo, copy change, config value, one-line fix with an obvious test | Spec, research and plan reviews. Still verify and run the app |
| **S** | One area, under an hour, clear acceptance | Research review. Plan can be a few lines in the worksheet |
| **M** | Several files or systems, a few hours | Nothing |
| **L** | Days, or unclear scope | Don't start. Split it into M or smaller tasks in the queue first |

## 1. Orient

- Read the task. If it came from `TODOS.md`, claim it (shipinetics:task-queue).
- Start or resume a worksheet: `worksheet new <slug> "<title>"` or `worksheet use <name>`. If you're resuming, read the whole worksheet and `git log --grep "Worksheet: <name>"` before touching anything.
- Find the relevant systems: `head -n 7 docs/systems/*.md`, then read the full doc for each system you'll touch. Read `GLOSSARY.md` and the ADRs in `docs/adr/` that touch the area, if they exist (when they don't, go on without them). Use the glossary's terms in code, tests and text. If the task would go against an ADR, tell the user before you start, and name the ADR.
- Give the task a size from the table above, and tell the user the size and what it skips, in one or two lines. The user can choose another size: XS for a small fix, S, or M for the full loop with a spec and a plan review. Only the size table's skips change. Verify, running the app, test-writer and the gates stay for every size. In an autonomous session, take the size and write it in the worksheet.
- For tasks S and up, offer the user routes for the task, with the companion skills that each route uses, and recommend one ("Choose a route" below).
- Run `shipinetics-verify` once before changing anything. If it already fails, note that in the worksheet. You're not responsible for pre-existing failures, but you need to know about them.

## 2. Research (M and up)

Read the code paths you'll change, end to end. Write what you learned in the worksheet's Research section: how it works now, what you'll need to change, what surprised you.

Record every factual claim the plan will rely on in the worksheet's claims table, with its evidence: `file:line` for the codebase, an official primary source URL and the date you checked it for anything external (API behavior, limits, versions). Don't write a claim you haven't checked. If you can't find evidence, mark it unresolved and say what's missing. Comments, TODOs, feedback logs and old worksheets are history, not evidence of how things work now: confirm against live config and code, and if you can't, ask the user (interactive) or mark it unresolved (autonomous). An unresolved claim that the plan depends on is a blocker, not an assumption.

If the system doc was wrong or thin, fix it now. For unfamiliar or risky systems, get a research review (shipinetics:review research), which checks the claims table row by row.

## 3. Spec and plan

- For M and up, write a spec with runnable acceptance criteria (shipinetics:spec). For S and XS, write the criteria in the worksheet, with IDs (`AC1`, `AC2` ...). Tests are only written for what a criterion states, so put each case that must not break in a criterion.
- Plan the steps as a checklist in the worksheet. Each step should leave the code working.
- M and up: get a plan review (shipinetics:review plan) before writing code. Fixing a plan is cheap. Fixing an implementation isn't.
- M and up, interactive: the spec ends with a ready-to-paste `/goal` line (shipinetics:spec). Offer it to the user so the implementation runs until its deliverables are shown, not until you feel done.
- If the plan is ambiguous on something only the user can decide, ask now (interactive) or mark the task blocked with the question (autonomous). Don't guess on product decisions.

## 4. Implement

For tasks S and up, give the plan's steps to the build agents, one agent at a time. Don't pass a model or an effort: their frontmatter sets them.

- **`shipinetics:builder`** (Opus 5.6, high) builds the steps that need design or judgment: a new mechanism, logic that is easy to get wrong, a change that crosses systems, or a bug whose cause isn't known yet. Give it the worksheet, the criteria, the steps and the base commit. Its report lists the steps that are then fully set.
- **`shipinetics:executor`** (Sonnet 5.6, high) carries out the steps that the plan or builder set completely: the files, the exact change and its check. It also applies review fixes that name the file and the change.
- Do an XS task yourself, and also a step that is quicker to do than to describe. Read each report, answer its questions, and check its commits before the next step. The rules below apply to you and to them.

- Small steps. After each one, run the targeted tests for what you touched, not the whole suite. Old tests of behaviour that you changed or removed can fail. Leave them for test-writer (step 5).
- Commit each step once it works, with the `Worksheet:` trailer. Write the message by the plain-language guide (`${CLAUDE_PLUGIN_ROOT}/skills/explain/plain-language.md`): the first line says what changed, and the body says why. Each commit leaves the code working.
- Never try to see a secret's value. To run something that needs secrets, use `bin/with-secrets <command>` (shipinetics:secrets).
- Follow `docs/conventions.md`. Look for an existing helper before writing a new one.
- Update the worksheet log as you go: what you did, what happened, what you decided and why. Write it so another agent could take over mid-step.
- If you're going in circles (same error three times, or 20 minutes with no progress), stop. Write down what you've tried in the worksheet, then step back: reread the error, check your assumptions, search the codebase for how similar things are done. If you're autonomous and still stuck, mark the task blocked and move on.

## 5. Tests, by someone else

You don't write tests for your own code (shipinetics:testing). When the implementation is committed, spawn `shipinetics:test-writer` once, with every mode the task needs:

- `acceptance` for M and up: the acceptance criteria, at the entry point.
- `unit` for domain logic: the other cases that the criteria state, through the public interface.
- `regression` for a bug that you fixed. The test passes on the fix and fails on the code before it. First make sure that a criterion states the correct behaviour: the criterion that the bug broke, or a new one in the worksheet ("AC1: Given <your smallest repro>, when <action>, then <the correct result>").
- `change` when the task changed or removed behaviour that has tests. It changes or deletes those tests, so the suite doesn't pile up tests for code that no longer exists.

For M and up, ask it for the plan first, and have `shipinetics:test-plan-reviewer` review the plan before test-writer writes the tests (shipinetics:testing, step 3). Give it the spec and the commit range (`<base>..HEAD`; in workspace mode, the package repo's range). Don't edit source while it runs. Test-writer runs only targeted tests. Run `shipinetics-verify quick` after its report. The complete verify (step 7) runs the suite. Read its net change: the number of tests grows only with new behaviour.

Read its report. "Suspected bugs" are yours to fix: fix them, commit, and send test-writer the new commit if a test needs a second look. "Proposed criteria" are behaviours that it did not test, because no criterion states them: decide on them as shipinetics:testing (step 4) says. "Gaps" usually mean the spec needs work.

If the report has "Slow test runs", the project's tests cost more time than they need to. Tell the user now, in two or three lines: the command, the time of one run of one test, how much of the task's time that cost, the likely cause and the suggested fix. Don't change the project's test setup unless the user says yes: it is their code, and a fix such as reusing the test database must not weaken CI. Write it in the worksheet. In an autonomous session, add a queue task with the numbers instead. Tell the user only once per project. If they keep the setup, write the measured cost and their choice on the fixed-cost line of `docs/testing/how-to-write-tests.md` ("Fixed cost of one run: 36 s, kept by the user on <date>"). When that line records their choice, don't tell them again.

## 6. Run the app yourself

Tests aren't enough. Start the app with `shipinetics-instance start` (or reuse the instance that `shipinetics-instance list` shows) and run the doctor check from `docs/verification/README.md` (shipinetics:verification-map), then go through the feature the way a user would, using its file in `docs/verification/features/`. Drive every entry point the file lists, not just the most convenient one. If the feature has no file, or the file is out of date, fix that in this task. If `shipinetics-config get launch` says `user`, the user runs the servers: follow the user-run rules in shipinetics:verification-map instead of launching anything. Check:

- The feature works on the main path and at least one edge case (empty, error, long input).
- What changed is really stored: read it back from a second, read-only view (a query, a GET, another screen).
- No errors in the browser console or server logs.
- Nothing nearby broke. Click through the screens next to the one you changed.

For web apps, drive it with Playwright or the Playwright MCP and take a screenshot of the result. Look at the screenshot. For CLIs and APIs, run the real commands and read the output. Write what you checked, and what you saw, in the worksheet.

Once it works, commit. **The user decides about evidence** (shipinetics:evidence). Ask the user once, "Record evidence for this change?", with your advice in one line. Nothing requires it. In an autonomous session, don't ask and don't record it. Write the answer in the worksheet's Verified section. Without evidence, write there what you ran and what you saw, and skip the rest of this paragraph. To record it, set its Commit line to that commit: for UI changes one paced recording of the flow with the time of each acceptance criterion (screenshots only when it can't be recorded), or terminal transcripts for CLIs and APIs, in `docs/evidence/<worksheet>/` and checked with `evidence check`. Recordings never go in git: `evidence upload` puts them in the project's store, or the human attaches them to the PR. Recording now lets reviewers start from it. If a review fix later changes code, `evidence check` names the files, and you re-record the criteria they affect at wrap-up.

## 7. Verify

You run verify yourself. No hook runs it when you stop.

- After a step that changes behaviour, run `shipinetics-verify quick`. It checks only the changed files. In Claude Code, a hook runs it after each `git commit` that you run, and tells you the result without blocking you. When that hook has reported a result for this code, you don't need to run it again. The hook doesn't run in other harnesses, in projects without a quick tier, or when it is off (`verify` in `hooks_off`). Until test-writer finishes step 5, old tests of behaviour that you changed or removed can fail there. That is expected. Any other failure is yours.
- If verify names a test **flaky** (it failed, then passed on a re-run), it still failed. If your change touches what the test covers, the race is probably yours: fix it. If not, add a queue task with the test and the output, and tell the user. Don't run verify again and again to get a pass (shipinetics:testing, "Catching flaky tests").
- Before you mark the task done, run `shipinetics-verify`. It runs the complete verify (`bin/verify`) and must pass. It records the pass for exactly this code, so the PR gate reuses it. The pre-push hook runs `bin/verify` again on each push, and shows the user each check. Committing the code, or editing only the worksheet, evidence or feedback log, keeps the pass. Any other change needs a new run.
- Don't run verify while a subagent is still editing or running tests. Wait for it to finish.
- Don't answer a question with a verify run. Run it only when the code changed.

"Done" always means the complete verify passed on the final code. A PR can't open without it. Never edit, skip or delete a test to get a pass. Removing the tests of behaviour that the task removes is different: test-writer does it in `change` mode and names each one. If a test seems wrong, take it to test-writer with the spec (or, for protected tests, write it up under "Test change requests" in the worksheet).

## 8. Review

Implementation review is required for every task above XS (shipinetics:review impl). That includes the security reviewer when the change touches anything security-relevant and the UI reviewer when it touches UI. Respond to every finding in the worksheet: fixed, disagree with a reason, deferred to the queue, or spec updated (shipinetics:review).

For UI changes, run `design-check` yourself before review and fix what it finds. A value outside DESIGN.md either becomes the documented token, or, if the design really needs something new, goes in the worksheet's "Design-system change requests" for a human to approve. Don't add tokens or edit DESIGN.md to make a finding go away.

For tasks M and up, also author a Whiteboard of the change for the human (shipinetics:review, "Whiteboard for the human"), if Whiteboard is installed.

## 9. Keep the docs true

- Before the person compacts the conversation (`/compact`), or when the context is getting full, run `/shipinetics:checkpoint`: it writes the session's terms, decisions and changes to the glossary, the ADRs, the system docs and the worksheet. In Claude Code, `/compact` waits for it.

- Update the system docs you changed, especially their 7-line headers (shipinetics:system-docs).
- Add new tests to `docs/testing/test-index.md`.
- If you made a mistake a linter could have caught, or a reviewer flagged the same issue twice, add a lint rule (shipinetics:lint-rule) or at least a convention.
- If you repeated a multi-step command sequence, turn it into a script in `bin/`. Give it a usage comment and `--help`. Make it non-interactive, quiet on success, and clear on failure: say how to fix the error. Use exit code 0 for success, 1 for failure and 2 for bad usage. Add a line to `docs/tools.md` in the same commit, so the next agent finds it.

## 10. Wrap up

1. If you recorded evidence and review fixes changed code since, re-record the affected criteria now (`evidence check` says which).
   If the code differs from the spec on purpose, the spec must describe what ships:
   - Get the human's yes for the change to the spec.
   - Update the spec in this branch. Keep the criterion IDs, and strike through the removed ones.
   - Send test-writer a `change` request for the tests of the changed criteria. A protected test goes through `.shipinetics/pending/`.
   - Set the spec's Status to done.

   Then run the wrap-up review for S and up (shipinetics:review wrapup).
2. Commit what's left: evidence, docs, the worksheet. The first line of the message says what changed, and the body says why. Write it by the plain-language guide (`${CLAUDE_PLUGIN_ROOT}/skills/explain/plain-language.md`). Add the trailer line `Worksheet: <name>`.
3. **Open the PR yourself.** Each task ends in an open PR. The user asked for the push and the PR when they gave you the task, so don't stop at a commit or a branch, and don't ask first. There are three exceptions: the user said not to, the project pushes to its default branch, or the task changed no files. When a PR for the same work is still open, commit to its branch. Don't make a second branch and a second PR.

   Write the body to `"$TMPDIR/pr-body.md"`. If you recorded evidence, start the file with `evidence pr-body > "$TMPDIR/pr-body.md"`, and add your summary above the Evidence section, by the PR description guide (`${CLAUDE_PLUGIN_ROOT}/skills/explain/pr-description.md`). Otherwise, say in the summary how you verified the change. Write the summary and the PR title by the plain-language guide (`${CLAUDE_PLUGIN_ROOT}/skills/explain/plain-language.md`). Before you go on, read the summary once against the guide, and check these four points:
   - Each sentence names its actor.
   - Each verb is the specific verb, not "handles" or "supports".
   - The summary states results, not intent.
   - The words that add nothing are cut, unless they carry weight.

   Then get the merge-risk grade from an independent reviewer and add it below (shipinetics:review). Then push the branch with `git push -u origin HEAD`, and run `gh pr create --title "<title>" --body-file "$TMPDIR/pr-body.md"` (shipinetics:evidence).

   If `gh` can't run (it has no login, or a sandbox stops it: on macOS the error is `x509: OSStatus -26276`), use the harness's own PR tool or button, or a GitHub connector. Give the user a command to run only when none of these works. Never take the user's token out of a keychain or a file to get around it.
4. Mark the worksheet done with a summary and exact next steps, if any. Fill in its Metrics block (shipinetics:worksheet). `worksheet tag`.
5. Update the task queue: done, or follow-ups added.
6. Append feedback to `docs/agent-feedback.md` (shipinetics:feedback).
7. Tell the user, in ASD-STE100 (shipinetics:explain), what changed, what you verified and how, and anything not done or not verified. If test-writer reported slow test runs, say it again in one line with the time it cost this task. No hedging on what's verified, no claiming what isn't. Pick the format that makes it fastest to understand (shipinetics:explain): plain controlled English for short reports, a diagram when there's structure or flow, a Whiteboard or an HTML page for anything bigger.

## 11. After the PR opens

**Take the PR to the merge.** An open PR isn't the end of your work. The user decides about the merge, and you do the rest.

1. Follow the checks until they end: `gh pr checks <n> --watch` in the background, or the harness's own PR monitor. If a check fails or the PR has a conflict, fix it as below, and don't wait for the user to report it.
2. When every check passes and no review comment is open, tell the user in a few lines: the link, the merge-risk grade, and what to read first for that grade. For a medium or high grade, wait until the user says that they reviewed the PR.
3. Offer the merge, and run it yourself: `gh pr merge <n>` with the merge method that the repo uses (`--squash`, `--merge` or `--rebase`). If `.claude/settings.json` has `Bash(gh pr merge *)` under `ask`, run the command: its permission prompt is the question, so don't ask in text too. If not, ask "Merge PR <n>?" and run it after a yes. If a deny rule refuses it, give the user the command.
4. Never merge while a check fails or still runs. Never use `--admin`: it skips the checks. If GitHub refuses the merge, tell the user which rule refused it.
5. After the merge, check that the PR's state is `MERGED`, and update the default branch in your checkout.

In an autonomous session, stop after step 2. Leave the PR ready, and don't merge it.

**Review comments on your PR.**

1. Get the threads, with whether each one is resolved:

   ```bash
   gh api graphql -F owner=<owner> -F repo=<repo> -F n=<n> -f query='query($owner:String!,$repo:String!,$n:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$n){reviewThreads(first:100){nodes{isResolved path line comments(first:50){nodes{databaseId author{login} body}}}}}}}'
   ```

   The query reads the first 100 threads. `gh pr view <n> --comments` shows the comments that are not on a line. Skip comments from bots, resolved threads, and threads where the last comment is your answer. If you aren't sure, keep the comment.
2. Set the worksheet's Status back to in progress. Add one row to its Reviews table: Stage `PR comments`, Reviewer the people who commented, and in the last column each comment with its response (shipinetics:review): fixed, disagree, deferred or spec updated. If two comments have the same cause, give them one response.
3. Make the fixes. A comment that asks for a test change goes to test-writer (step 5). Then run `shipinetics-verify`, and re-record the evidence that `evidence check` names. Regenerate the Evidence section with `evidence pr-body`. Replace only that section in `$TMPDIR/pr-body.md`, and keep the summary and `## Merge risk`. Then run `gh pr edit <n> --body-file "$TMPDIR/pr-body.md"`, because CI reads the body.
4. Push. Then show the user the replies that you want to post, and post them only after the user says yes. Start each reply with "Agent:", and link the fix commit. Write each reply to a file, never in the command line:
   - A reply in a line's thread: `gh api repos/<owner>/<repo>/pulls/<n>/comments/<databaseId>/replies -F body=@"$TMPDIR/reply.md"`. Use the `databaseId` of the thread's first comment: GitHub refuses a reply to a reply.
   - An answer to a comment that is not on a line: `gh pr comment <n> --body-file "$TMPDIR/reply.md"`.
5. Mark the worksheet done again. Don't run `worksheet tag` again: the tag from step 10 stays, and the `Worksheet:` trailers link the new commits.

**CI failed.**

1. Find the failed job: `gh pr checks <n>`, then `GH_PAGER=cat gh run view <run-id> --log-failed`.
2. Group the errors by cause. Reproduce each cause on your machine with the command that CI runs (`bin/verify --full` by default) before you fix it.
3. A test that fails only sometimes follows the flaky-test rules in shipinetics:testing.

**Merge conflicts.**

1. Resolve one file at a time. Before you commit the merge, run `git diff --cached --check`. It finds conflict markers that remain in staged files. (`git diff --check` without `--cached` doesn't see staged files.)
2. A conflict in a file in `.shipinetics/test-paths` that isn't protected: send test-writer a `change` request with the conflicted paths. Say that a merge is in progress, and name both sides (`HEAD` and `MERGE_HEAD`). Stage its result yourself.
3. A conflict in a protected file, a protected test included, needs a person. Write the merged text that you propose to `.shipinetics/pending/<path>`, and ask the user to resolve that file.
4. Don't use `git checkout --ours` or `--theirs`, or a Bash edit, on test files or protected files. That gets around the edit guard.
5. After the merge, run `shipinetics-verify` again.

## Choose a route

A route is the order of steps for a task, and the companion skills that each step uses. For tasks S and up, offer the user two or three routes before you start research. Put the route that you recommend first, and give the reason in one sentence. Then wait for the user's choice. For an XS task, or in an autonomous session, take the route that you recommend and write it in the worksheet.

Offer only routes that are really different. If one route is clearly correct, offer it with one other route, and say why the other route is weaker.

Example: the user asks for an authentication feature.

> **Route A (recommended):** `grilling` with `domain-modeling` to settle the decisions (sessions or tokens, which provider, what happens to current users), then a spec. Reason: these decisions are hard to reverse.
> **Route B:** `research` first (the provider's docs, rate limits, token lifetimes), then `grilling`, then a spec. Use it when the provider is new to the project.
> **Route C:** a `prototype` of the login flow, then a spec. Use it when you cannot decide without seeing the flow.

Use the companion skills at these steps. Where a companion's rules and Shipinetics's rules are different, Shipinetics's rules apply:

| Companion | Use it when | Step | Rules here |
|---|---|---|---|
| `grilling` with `domain-modeling` | M and up, before the spec. When you split an L task. Before each decision that is hard to reverse (a rename, a removal, a breaking change, a new public interface), whatever the task's size | 3, interactive | Terms go in `GLOSSARY.md`. Decisions that are hard to reverse go in `docs/adr/` |
| `research` | The task depends on external facts: an API, a limit, a version | 2 | Its findings go in the claims table, with the URL and the date |
| `prototype` | A question needs a runnable answer: a state model, a screen | 3, interactive | Write the answer in the spec or in the worksheet's Decisions. Delete the prototype before the PR |
| `codebase-design` | A change needs a new module or seam | 3 | Reviewers use the same words (depth, seam, adapter). Its advice to delete old tests goes to test-writer |
| `diagnosing-bugs` | A bug, an error report or a slow path | bug fixes | Before you fix a reported bug, reproduce it. Write in the worksheet the version and the environment in the report, and the ones you tested. Follow the report's steps exactly first, then try at most two changes to them, each based on the report. Record the result: reproduced, partly reproduced, not reproduced, or blocked. If it isn't reproduced or is blocked, don't fix a guess: ask the user, or mark the task blocked with what you need. Then phases 1-4 and 6 as written. Put its loop scripts in `$TMPDIR` or `bin/`, not in test paths. Fix the bug first. Write the correct behaviour as a criterion in the worksheet (or name the spec criterion that the bug broke). Then test-writer writes the regression test (phase 5) in `regression` mode, from that criterion, your smallest repro and the fix commit |
| `wait-what` | The user types `/wait-what` | any | Explain again: a little context first, ASD-STE100 (shipinetics:explain), and the terms in `GLOSSARY.md` |
| Impeccable | UI work | 3, 4, 8 | `shape` for the brief, `polish` before review, `detect` and `audit` in review (shipinetics:review) |
| tasteskill (optional) | UI work that builds or redesigns a page or an app screen: a landing page, a company site, a dashboard. Offer it as a route, with its cost: 30 to 45 minutes and a few hundred thousand tokens for a page | 4, 6 | `DESIGN.md` wins over its kit: give it the project's tokens and fonts, and put a value that the page really needs in "Design-system change requests". Without `DESIGN.md`, run `/impeccable document` after the build. Commit only the kit files that the page loads, as one vendored commit before the page's commits. Point its screenshots and browser profile at `$TMPDIR`, never into git. The prices, hours and addresses that its report says it assumed go in the worksheet's open questions. Its checkers are part of step 6. They do not replace `design-check`, the UI reviewer or the evidence |
| `security-audit` | The change touches security | 8 | Through `shipinetics:security-reviewer` |
| `merge-risk` | A PR opens | 10 | Through shipinetics:review |

If a route needs a companion that is not installed (`shipinetics-companions missing`), say so in the route. Give the companion's install command and its SkillSpector result, and also offer a route without it. Never install a companion without the user's yes.

You can use other skills too. Only test-writer writes tests (the edit guard makes sure of this), so give the test step of any skill to test-writer.

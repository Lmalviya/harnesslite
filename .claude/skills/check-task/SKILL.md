---
name: check-task
description: Check whether a built task is complete and correct, and report what remains
argument-hint: "<task number> | fixes"
disable-model-invocation: true
---

Check: $ARGUMENTS

Report only. Do not change code or tests.

If the argument is "fixes", follow "Check fixes". Otherwise follow "Check a task".

## Check a task

1. Read the task's card in docs/plans and list the changed files with `git status`.
2. Run `git add --intent-to-add` on new files that belong to the task. Otherwise a review of the diff does not see them.
3. Run the four checks from CLAUDE.md. If one fails, stop and report it. Do not spend reviews on code that fails.
4. Start these together, because neither changes files:
   - the spec-checker subagent, with the card, the approved plan if it is in this conversation, and the list of changed files
   - `/code-review low`, or `/code-review medium` if the card says High risk
   If you cannot start one, tell me to run it.
5. Check every finding against the code yourself. Drop those you cannot show to be real.
6. Report.

## Check fixes

Use the findings in this conversation. If there are none, ask me for them.

1. Run the four checks.
2. For each "Must fix" finding, confirm that it is fixed and that a test would catch it if it came back.
3. Read only the lines changed by the fixes. Did they break something?
4. Report. Do not start the reviewers again or search for new problems.

## Report

1. **Result:** "Complete" or "Not complete", with one reason.
2. **Criteria:** a table with each criterion, met or not, and the test that proves it.
3. **Must fix:** wrong behavior, a security problem, an unmet criterion, or a test that proves nothing. For each: file and line, an example that shows it, and "small fix" or "needs a plan". It needs a plan if it changes a design, an interface between modules, or more than one module.
4. **Later:** everything else, one line each, at most five.
5. **Lesson:** only if a "Must fix" could happen again in other tasks. Propose one ruff rule, test, or line for .claude/rules/python.md. Do not add it until I agree.

If the result is "Complete", tick the task in the plan. That is the only file you may edit.

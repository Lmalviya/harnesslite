---
name: build-step
description: Plan, build and review the next small step from the project plan
argument-hint: "[optional: step or focus]"
disable-model-invocation: true
---

Focus from me, if any: $ARGUMENTS

## 1. Propose

1. Read docs/plans, the related parts of docs/specs and docs/design, and the current code.
2. Take the step I named, or the first unfinished one.
3. If it is too big for one small PR, choose the smallest part I can run and see working.
4. Show me, in simple words and on one page:
   - what I will be able to do after this, with a command to try
   - spec criteria covered, by number
   - design: files and functions to add or change, and how they work together
   - what you are leaving out, and why
   - decisions I need to make, with your recommendation
5. If the step is risky or needs more design than fits here, say so and suggest /design-doc first.
6. Stop and wait for my approval.

## 2. Build, only after I approve

1. Create a branch from the latest main.
2. Write simple code and tests. Name the criterion each test covers.
3. If the spec or design does not fit, stop and tell me.
4. Run all checks.

## 3. Review
1. If the change adds more than about 100 lines of code, not counting tests, run /simplify first and wait for it to finish. Keep only changes that make the code easier to read. Run all checks again.
2. Run these at the same time, because neither changes files:
   - the spec-checker subagent, with the approved proposal, the criteria and the list of changed files
   - /code-review, without --fix
   If you cannot start one of them, tell me to run it myself.
3. Check each finding against the code. Fix the real ones yourself, in this session. Never weaken or delete a test to make it pass.
4. Run all checks again, then the command from the proposal.
5. Do this review once. Do not start another round for small issues.

## 4. Report

1. Update the plan with what is done and what remains.
2. Tell me briefly:
   - what works, and how to try it
   - problems found and fixed
   - findings you rejected, and why
   - anything not finished
3. If the step touched files, paths, permissions or commands, remind me to run /security-review when /ship-pr asks "Merge this PR?", before I say yes.
4. If the step touched files, paths, permissions or commands, tell me to run /security-review after committing.
5. Stop. Do not commit.

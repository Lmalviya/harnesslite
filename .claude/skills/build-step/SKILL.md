---
name: build-step
description: Plan and build the next small step from the project plan
argument-hint: "[optional: step or focus]"
disable-model-invocation: true
---

Focus from me, if any: $ARGUMENTS

## 1. Propose

1. Read docs/plans, docs/specs, docs/design and the current code.
2. Take the step I named, or the first unfinished one.
3. If it is too big for one small PR, choose the smallest part I can run and see working.
4. Show me, in simple words:
   - what I will be able to do after this, with a command to try
   - spec criteria covered, by number
   - what you are leaving out, and why
   - files you will change
   - decisions I need to make, with your recommendation
5. Stop and wait for my approval.

## 2. Build, only after I approve

1. Create a branch from the latest main.
2. Write simple code and tests. Name the criterion each test covers.
3. If the spec or design does not fit, stop and tell me.
4. Run all checks and the command from the proposal.
5. Update the plan with what is done and what remains.
6. Report what works, how to try it, and anything not finished. Do not commit.
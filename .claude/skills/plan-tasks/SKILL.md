---
name: plan-tasks
description: Split an approved spec and its designs into small, ordered tasks
argument-hint: "[spec number, or update: what changed]"
disable-model-invocation: true
---

Request: $ARGUMENTS

Do not write code. Do not plan how to code a task; that happens in plan mode, just before building it.

## Steps

1. Read the spec, all designs, the current plan and the code. This is the only time everything is read, so that later tasks do not have to.
2. List what already works. Check it in the code and tests, not in the plan.
3. Split the remaining work into tasks, in an order where each one works when it is merged.
4. Write docs/plans/NNN-<name>.md in the format below. Keep finished tasks as one ticked line each.
5. Run the checks, then stop and ask me to review.

For an update, change only the affected tasks and keep the existing numbers.

## A good task

- Is one small PR, at most about 300 lines of code without tests.
- Ends with something I can run or see.
- Builds safety rules before, or together with, the feature that needs them.
- Does one thing. Do not mix a cleanup with a feature.

## Format

Start with a "Gaps" section. For each gap, say where it is handled: in a task, later, or a question for me with your recommendation. Look for:

- spec, design and code that disagree
- criteria that no task can fully meet
- tasks that need something from a later task
- designs that are still Draft but needed soon

Then write one card for each task, grouped under the plan's steps:

### [ ] 3.2 Short name

- **Goal:** what I can do after this, in one sentence
- **Criteria:** C50, C51
- **Design:** 001, section "Hidden files", or "none needed"
- **Depends on:** 3.1
- **Touches:** modules
- **Not here:** what someone might expect, and which task has it
- **Risk:** Normal or High, with the reason. High means it writes files, runs commands, or decides paths or permissions.
- **Try it:** a command or action, and what I should see

## Checks

- Every criterion is in exactly one task, or is listed as already met. List any that are missing.
- No task depends on a later one.
- Each card can be understood without reading the others.

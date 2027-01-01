---
name: design-doc
description: Design one risky or complex part just before building it
argument-hint: "[feature name | update NNN], then decisions"
disable-model-invocation: true
---

Request: $ARGUMENTS

Most steps do not need this. Use it when a part is risky, affects several modules, or is hard to change later. If the request does not need a design document, say so and stop.

## Steps

1. Read the related spec criteria, docs/design/000-architecture.md, docs/plans and the current code.
2. State the scope: which plan step this is for, and what is out of scope.
3. If an important decision is missing, ask me. Give 2-3 options with trade-offs and your recommendation.
4. Write docs/design/NNN-<name>.md, or change only what an update affects. Keep the index in 000 current.
5. Run the checks, then stop and ask me to review.

## Document

1. Scope and spec criteria covered
2. Approach, in simple words, with one example traced step by step
3. Public interfaces
4. Failure cases and security
5. Tests
6. Rejected alternatives, with reasons

## Rules

- Design only what the current step needs. If something belongs to a later step, leave it out or give it one line.
- Aim for two pages. I must be able to explain it after one reading.
- Describe how, not what or why. Link to the spec instead of repeating it.
- No build order, task list or implementation code.
- Mark anything I did not decide as **(assumed)**.
- Challenge my decisions. If one causes duplication or awkward code, propose a change.
- Put a decision in 000 only if it affects the whole project.

## Checks

- Nothing in it is only needed by a later step.
- It follows the import rules in 000 and matches the current code.
- Every criterion in scope is covered.

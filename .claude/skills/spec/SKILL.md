---
name: spec
description: Interview me and write or update a feature spec
argument-hint: "[feature, or update NNN: changes]"
disable-model-invocation: true
---

Request: $ARGUMENTS

If the request starts with "update", follow "Update a spec". Otherwise follow "New spec".

## New spec

1. Read docs/specs/ for earlier decisions.
2. Interview me, a few questions at a time. Challenge vague answers such as "any", "fast" or "easy". Ask about limits, failures, platforms and security. Suggest moving extra features to non-goals.
3. Write docs/specs/NNN-<name>.md with: status (Draft), problem, users, goals, non-goals, constraints, behavior, edge cases and error handling, acceptance criteria, security risks, known limitations, open questions.
4. Run the checks below, then stop and ask me to review.

## Update a spec

1. Read the spec. Change only what my request affects, and keep the rest consistent.
2. Run the checks below.
3. Report what changed, what you assumed, and any contradictions.

## Rules

- Describe what and why, not how. Do not write code.
- Mark anything I did not decide as **(assumed)**.
- Number acceptance criteria and write them as Given/When/Then.
- Give every open question a proposed answer.
- Only set the status to Approved when I tell you to.

## Checks

- Every promise has at least one testable criterion.
- Limits have actual numbers.
- No section contradicts another.
- Open questions contain only issues that affect safety, scope or a promise. Put minor issues in known limitations.
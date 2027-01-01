---
name: design-doc
description: Write or update an architecture or feature design document
argument-hint: "[architecture | feature name | update NNN], then decisions"
disable-model-invocation: true
---

Request: $ARGUMENTS

## Steps

1. Read the related spec in docs/specs/ and docs/design/000-architecture.md if it exists.
2. If an important decision is missing, ask me. Give 2-3 options with trade-offs and your recommendation.
3. Write or update the document:
   - "architecture": docs/design/000-architecture.md
   - a feature: docs/design/NNN-<name>.md, then add it to the index in 000
   - "update NNN": change only what the request affects
4. Run the checks, then stop and ask me to review.

## Architecture document

Overview, tech stack and dependencies with a reason for each, modules with their job and allowed imports, main data types, main flow as a Mermaid diagram, error handling, platform differences, testing strategy, rejected alternatives, index of feature designs.

## Feature document

Problem and spec criteria covered, approach, public interfaces, one example traced step by step, failure cases, security, tests, rejected alternatives.

## Rules

- Describe how, not what or why. Link to the spec instead of repeating it.
- No build order or task list. That belongs in a plan.
- No implementation code. Short interface signatures are fine.
- Mark anything I did not decide as **(assumed)**.
- Keep it as short as the topic allows.
- Challenge my decisions. If one causes duplication or awkward code, say so and propose a change.

## Checks

- Every related spec requirement has a place in the design. List any that do not fit instead of working around them.
- Feature designs follow the import rules in 000.
- Every dependency is justified.
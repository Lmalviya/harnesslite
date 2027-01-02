---
name: retro
description: Learn from the last tasks and propose improvements to skills, rules and hooks
argument-hint: "[optional: first PR number, or a topic]"
disable-model-invocation: true
---

Focus from me, if any: $ARGUMENTS

Propose only. Change nothing until I approve.

## 1. Collect evidence

1. Read the newest file in docs/retros. It says which PR the last retro ended with. If there is none, start at PR #14.
2. Ask me one question: what felt slow, repeated or confusing since then? Wait for my answer.
3. Read, for the PRs since then: the descriptions with `gh pr list --state merged` and `gh pr view`, the commits, and the changes to docs/plans and .claude.
4. Do not read saved sessions. If one PR leaves an important question open, ask me.

For each task, note:

- "Must fix" problems found before the merge
- fixes merged after the task's own PR
- follow-up tasks nobody had planned
- spec or design changes needed while building

Write "not recorded" when a number is missing. Never estimate it.

## 2. Find patterns

- A pattern is the same kind of problem in at least two tasks. One case is enough only for a security problem or lost work.
- For each change the last retro made, say whether the problem came back. If the change did not help, propose to revise or remove it.

## 3. Propose at most three changes

Prefer the first option that solves the problem:

1. Remove or shorten an instruction that is unused, repeated or ignored
2. A ruff rule, test or hook, because it works every time
3. A line in .claude/rules/python.md or CLAUDE.md
4. A change to a skill
5. Split a skill, if it does two jobs that I need at different times
6. A new skill, if I did the same steps by hand at least three times and no built-in command does it

For each, show:

- the problem, with PR numbers as evidence
- the exact text to add, change or remove
- how the next retro will know that it worked

"No change needed" is a good result. Do not invent problems to fill the list.

Never propose anything that weakens a check, a test, a permission or my approval. Keep CLAUDE.md under 100 lines and python.md under 150. If an addition goes over, propose what to remove.

Then stop and wait for my decision on each change.

## 4. After I decide

1. Apply only what I approved.
2. Write docs/retros/NNN-<date>.md, at most one page: the PRs covered, the numbers for each task, the changes made with how to judge them, and the ideas I rejected with the reason.
3. Stop. Do not commit.

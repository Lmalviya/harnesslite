# How we work

## For a new version

| Step | Do | I review |
| --- | --- | --- |
| 1. What and why | `/spec` | The spec |
| 2. How, for risky parts only | `/design-doc` | Each design |
| 3. In what order | `/plan-tasks` | The tasks and the gaps |

## For every task

| Step | Do | I decide |
| --- | --- | --- |
| 1. Plan | `/clear`, then `/plan Do task 3.2` | Is the plan right? This is the most important review. |
| 2. Build | Approve the plan | Nothing, let it work |
| 3. Check | `/check-task 3.2` | Which findings to fix |
| 4. Fix | See below | |
| 5. Ship | `/ship-pr` | Read the PR, then merge |

## Fixing findings

- **Small fix:** "Fix findings 1 and 3, each with a test." No plan needed.
- **Needs a plan:** `/plan Fix finding 2`.
- Then run `/check-task fixes` once. It checks the fixes and does not search for new problems.
- If it is still not complete after that, the task was too big or the plan was wrong. Stop and rethink it instead of checking again.
- "Later" findings become a task or a GitHub issue, or are dropped.

## Changing this workflow

Change it only after finishing three tasks with it, and only for a problem that happened more than once.

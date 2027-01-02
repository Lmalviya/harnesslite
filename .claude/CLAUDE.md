# harnesslite

A small, readable coding agent harness in Python. It must work on Windows, macOS and Linux.

## Where things are

- docs/specs: what we build and why, with numbered criteria ("C39")
- docs/design/000-architecture.md: modules and import rules
- docs/design/001 and later: designs of risky parts
- docs/plans: the tasks, in order
- .claude/rules/python.md: how we write Python
- docs/workflow.md: how we work

If code and these documents disagree, stop and tell me.

## What to build ourselves

Our product is the agent. Spend as little time as possible on the rest.

- **Library first:** before writing plumbing, look for a Python built-in or a maintained package, and try it against our cases. Write our own only if it fails, and note why in the design.
- **Rare cases:** write code for one only if it could reveal a hidden or outside file, lose the user's work, or happen in an ordinary project. Otherwise list it under "Known risks" in docs/design/000-architecture.md. For bash commands, this covers only what happens by accident. List the other cases under Known risks.
- **Tests:** never test a package's own behavior. Keep one test for each of our rules, above all the safety rules.
- **One system only:** keep such code in `tools/process.py`, apart from the path rules in `paths.py`. Install a package that only one system needs with a marker, such as `; sys_platform == "win32"`.

## Planning a task

When I ask for a task by number, such as "task 3.2":

1. Read its card in docs/plans. Then read only the criteria and design sections the card names, and the code it touches. Use search to find them. Do not read whole documents.
2. Write a plan that I understand after one reading. Use short, plain sentences, and no function names outside the last part. In this order:
   - **Today and after:** what the agent cannot do now, and what it can do after this task
   - **How it will work:** one real example, step by step, with what I see on the screen
   - **Questions for me:** for each, a concrete situation, two or three options with what each costs, and your choice. Leave this out if there are none
   - **Other situations:** what else can go wrong and what then happens, one line each. Think of bad input, missing files, links, limits, hidden files and differences between systems. Each gets a test
   - **Not in this task**
   - **For reference:** a few lines I can skip, with the files to change, the criteria, smaller cases and new known risks
3. If the card is too big for one small PR, or the card, spec, design and code disagree, say so first.

## Building a task

1. Create a branch from the latest main.
2. Write the tests first and see them fail for the right reason. Then write the simplest code that passes.
3. If the plan turns out to be wrong, stop and tell me. Do not work around it.
4. Run the checks below.
5. Reread the whole diff once against .claude/rules/python.md and fix what breaks a rule.
6. Stop. Do not commit, and do not tick the task.

## Checks

Run all four before saying work is finished:

- `uv run ruff check`
- `uv run ruff format --check`
- `uv run mypy`
- `uv run pytest`

## Safety

- Every tool call goes through `executor`. Anything unknown is denied.
- Never print, log or commit an API key.
- Tests never call a real model.
- Do not silence ruff or mypy without asking me.

## Git

- Never commit to main. Commit only when I ask.

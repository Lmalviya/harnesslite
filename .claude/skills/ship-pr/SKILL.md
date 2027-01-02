---
name: ship-pr
description: Commit, push, open a PR, merge it and clean up the branch
argument-hint: "[optional note about the change]"
disable-model-invocation: true
---

Ship the current changes. Note from me: $ARGUMENTS

## 1. Check

1. Run git status and read the full diff, including new files.
2. If there are no changes and no unmerged commits, stop and tell me.
3. If a file looks like a secret, scratch or unrelated file, stop and ask me.
4. Run ruff, mypy and pytest if the project has them. If not, say so and continue.

## 2. Create the PR

1. Run `git fetch origin`. If on `main`, pull latest (`git pull --ff-only`) and create a branch: `feat/`, `fix/`, `docs/`, or `chore/` plus a short name.
2. Add files by name. Never use `git add .` or `git add -A`.
3. Commit with a conventional message like `feat: add config loading`. Use separate commits for unrelated changes.
4. Push to origin (`git push -u origin HEAD`). Check if a PR already exists with `gh pr view`; if not, create one with `gh pr create` that explains what changed, why, and how it was tested. For a task from docs/plans, also list the "Must fix" problems found by /check-task and how each was fixed, and what was left for later. Write "none" if there were none, or "not checked" if /check-task did not run.
5. Wait 5 seconds for CI to register, then run `gh pr checks --watch`. If a check fails, stop and show me. If there are no checks configured, say so.

## 3. Ask me

Show the PR link, the files changed and the check results. If the task's card in docs/plans says High risk, remind me to run /security-review before I answer. Then ask: "Merge this PR?" Stop and wait for my answer.

## 4. Merge, only after I say yes

1. Run `gh pr merge --squash --delete-branch`.
2. Ensure you are on `main` (`git checkout main`) and pull the squashed commit (`git pull --ff-only`).
3. Run `git fetch --prune` and confirm that the local and remote feature branches are gone and `git status` is clean.

Never force push, skip checks or commit directly to main.

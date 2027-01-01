# harnesslite

A small, readable coding agent harness in Python. It must work on Windows, macOS and Linux.

## Where things are

- docs/specs: what we build and why
- docs/design/000-architecture.md: modules and import rules
- docs/plans: steps and progress

If code and these documents disagree, stop and tell me.

## Checks

Run all four before saying work is finished:

- `uv run ruff check`
- `uv run ruff format --check`
- `uv run mypy`
- `uv run pytest`

## Code style

- Write the simplest code that meets the spec. Add nothing for later steps.
- Prefer clear steps over clever one-liners. Use `if items:`, not `if [x for x in items]:`.
- One job per function. Return early instead of nesting.
- Use names that explain purpose. Comments explain why, not what.
- Add type hints everywhere. Avoid `Any` unless there is a reason.
- Catch specific exceptions. Never hide an error.
- Do not silence ruff or mypy without asking me.

## Safety

- Every tool call goes through `executor`. Anything unknown is denied.
- Never print, log or commit an API key.
- Tests never call a real model.

## Git

- Never commit to main. Commit only when I ask.

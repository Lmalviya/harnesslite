# harnesslite

## Code style

- Write the simplest code that meets the spec. No features, options or abstractions for later.
- Prefer clear steps over clever one-liners. Use `if items:`, not `if [x for x in items]:`.
- One job per function. Return early instead of nesting.
- Use names that explain purpose. Comments explain why, not what.
- Add type hints everywhere. Avoid `Any` unless there is a reason.
- Catch specific exceptions. Never hide an error.
- Do not silence ruff or mypy without asking me.
- Before finishing, reread the diff and simplify it.

---
paths:
  - "**/*.py"
---

# How we write Python

The goal: a new contributor understands any function after reading it once.

## Functions

- One function does one job. If you need "and" to describe it, split it.
- Keep functions under about 25 lines. Separate deciding, doing and formatting.
- Return early. Do not nest more than two levels deep.
- Prefer a plain function. Write a class only when it holds state or there is a second implementation.

Not acceptable, one function that checks, reads, limits and formats:

```python
async def run(self) -> ToolResult: ...  # 50 lines
```

Acceptable, each step has a name:

```python
async def run(self) -> ToolResult:
    path = self._existing_file()
    lines = self._read_lines(path)
    return ToolResult(self._format(lines))
```

## Expressions

- One idea per line. If a condition mixes `and` with `or`, give it a name.
- A comprehension has at most one `for` and one `if`. Do not put `x if y else z` inside one.
- No tricks that save lines but need explaining, such as unpacking tuples to fit more values on a line.

Not acceptable:

```python
return "".join(
    ascii(c)[1:-1] if (is_control(c) and c not in "\n\t") or bidi(c) in BIDI else c
    for c in text
)
```

Acceptable:

```python
def _show_char(char: str) -> str:
    is_control = unicodedata.category(char) == "Cc" and char not in "\n\t"
    reverses_text = unicodedata.bidirectional(char) in BIDI_CONTROLS
    if is_control or reverses_text:
        return ascii(char)[1:-1]
    return char


return "".join(_show_char(char) for char in text)
```

Other common cases:

| Not acceptable | Acceptable |
| --- | --- |
| `if [x for x in items]:` | `if items:` |
| `if len([x for x in items if x.ok]) > 0:` | `if any(x.ok for x in items):` |
| `Outcome(True, text, cut)` | `Outcome(finished=True, text=text, cut_off=cut)` |
| `data`, `tmp`, `res`, `handle()` | a name that says what it holds or does |

## Types and data

- Type hints everywhere. Use `Any` only for JSON from outside.
- Data passed between modules is a frozen dataclass in `types.py`. Pydantic stays inside `tools` and `config`.
- Everything in a tool result has a limit, including its notes.

## Errors

- Catch the narrowest exception, around the fewest lines.
- Never ignore an error silently. Messages say what went wrong and what to do next.
- Only `executor` may catch every exception, so that a bug in a tool does not end the run.
- A safety check allows only the forms it knows, and blocks every other form.

## Comments

- Explain why, or a fact the code cannot show. Do not repeat what the code says.
- One short docstring line for a module or class. Functions need one only if the name is not enough.

## Reuse

- Before writing a helper, search for an existing one.
- Do not add options, parameters or layers for a later task.

## Tests

- The name says the behavior: `test_hidden_file_is_blocked`.
- One behavior per test. Name the criterion in the docstring: `"""C43"""`.
- Test through public functions. Use real temporary folders, not mocks of the file system.
- Use a table (`pytest.mark.parametrize`) when only the input changes.

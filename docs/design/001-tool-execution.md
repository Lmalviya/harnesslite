# 001: Tool execution

- **Status:** Approved
- **Date:** 2027-01-01
- **Spec:** [001: Core agent](../specs/001-core-agent.md). "C39" below means its acceptance criterion 39.
- **Architecture:** [000](000-architecture.md)

## Problem and criteria covered

How one tool call goes from the model's raw request to a recorded result, without reading or changing anything it should not.

Covers C13–C54, C80 and C94. Running an approved command is in [002: Commands](002-commands.md).

## Approach

`executor` handles each call in this order: validate, check permission, preview, ask, run, record facts. The diagram is in [000](000-architecture.md#main-flow).

### Validation

- `executor` parses the raw JSON and looks up the tool. The tool then validates the arguments with its Pydantic model.
- Each tool has one arguments model, which produces both the schema sent to the model and the validation. Unknown arguments are rejected.
- Validation uses the arguments only, so its errors reveal nothing about files. It covers unknown tools, malformed JSON, line ranges, globs, regular expressions and the 10-minute command maximum.
- Schemas are flat: only strings and integers, with no nested objects, references or unions. Optional arguments appear as plain types, and an explicit `null` counts as omitted, because Pydantic would otherwise describe them as a union.
- A number sent as text, such as `"5"`, is accepted, because smaller models often do this.
- Errors name the argument and the problem in one line each, without Pydantic's own formatting.

### Paths

- `check` resolves links first, then decides on both the path as written and the path it leads to. Inside the project, only the components below the project directory are compared with the hidden rules (C46).
- Names are compared ignoring case and Unicode composition, and without the trailing dots and spaces Windows ignores. Paths using Windows alternate data streams or device names are denied.

### Hidden files

- The built-in list and `.harnessignore` are separate checks, and either one hides a path. A `!` line can only undo earlier lines of `.harnessignore` itself (C51).
- `.harnessignore` is read once, at startup, so a command that changes it cannot reveal files during the session. User edits need a restart. If it exists but cannot be read or parsed, harnesslite does not start.
- `.harnessignore` itself is protected: it can be read, but not created or changed (C52).

### Permissions

- `permissions` has its own list of tool names and how each is treated. A tool missing from the list is denied, so a new tool does nothing until someone decides its rule.
- **Permission comes before preview.** A preview reads the target file, so a denied path must never get that far (C39, C43).
- For `find_files`, `permissions` checks the part of the pattern before the first wildcard. The same accented name can be stored in two forms, so it also checks every path on disk that differs only in this, and denies the call if one is blocked. A folder that cannot be listed is an exception; see [Known risks](000-architecture.md#known-risks). Matches come only from the directory walker, so a later `..` cannot escape.
- For bash, `permissions` splits the command with `shlex`, treating shell operators as separators, and passes each word to `word_is_hidden`, which expands `~`. Some cases need more than `shlex`:
  - Lines that end in `\` are joined first, as bash does.
  - `$PWD`, `$(pwd)` and `$HOME` are replaced by the folder they stand for, and `$'...'` is read as an ordinary quote.
  - A word that contains `$(` or a backtick is split again, because bash also runs commands inside double quotes. So is a word with a line break, because two apostrophes in comments look like one quote around the lines between them.
  - If a quote is not closed, such as in `# don't`, the quote marks are dropped and the text is split at whitespace and operators, once with backslashes and once without.
- `permissions` follows each `cd` and passes the folder along, so a name is checked from the project folder and from that folder.
- `word_is_hidden` also checks the parts of a word around `=`, `@`, `:` and `,`, and the text after a one-letter option. A part with a space may be a sentence, so it counts only if the file exists. On Windows it reads `/c/a.txt` as `C:/a.txt`, as Git Bash does.
- **No user present:** `cli` decides this once, from whether both input and output are terminals. `permissions` then denies what would otherwise be asked, so `approve` is never called.

### Approval

- If a preview fails, for example because the edit text is not found, the model gets the error without a prompt (C18, C19).
- `executor` calls `approve` with the preview. The answer is only yes or no, for the whole edit (C34), and is never remembered (C36).
- Any denial made by a rule is also passed to `notify`, so the user sees it (C43).

### Reading and searching

- Find, search and list share one directory walker, which calls `check` on every entry. It counts hidden items, omits links that lead outside, and does not descend into linked folders, which avoids cycles.
- The walker also leaves out the skipped folders, unless the given path is one of them or inside one (C26, C27).
- `find_files` compares its pattern with each file's path from the project folder, one name at a time and case-sensitively. `**` stands for any number of folders, and a pattern without a slash is treated as if it started with `**/`.
- `search_text` tests its expression on each line separately, with Python's `re`. Its path can be a folder or a single file. Each file is checked again just before it is opened, and its matches are kept only if the whole file is text. Files that are not text, or cannot be read, are counted in a note without their names.
- Python only warns about expressions such as `[[:digit:]]`, then matches something else. `search_text` refuses them with advice.
- A long matching line shows its first 500 characters, even if the match comes later.
- Each tool stops at its limit from `Limits` and adds a line saying how to get the rest.
- A file that contains a NUL byte or is not valid UTF-8 is treated as binary. Text in older encodings is therefore refused.

### Changing files

- After approval, the tool checks the path again and compares the file with the bytes in the preview. Any difference, including creation or deletion, cancels the write (C42). A tiny window between this comparison and the write remains.
- An existing file is replaced atomically through a temporary file in the same folder, keeping its mode. On Windows, permissions set on that one file are lost; see [Known risks](000-architecture.md#known-risks). A new file is created in a mode that fails if it already exists. Missing parent folders are created.
- `write_file` does not replace a file that is read-only or is not text, and does not ask if the content would stay the same. New content uses the old file's most common line ending, or `\n` if both are equally common. If the changed lines have both kinds of line ending, the diff labels each one. Equal lines at the start and end of the file are left out before `difflib` compares the rest, because it gives a huge diff for a file with many repeated lines.
- Edits match with line endings normalized, then replace only the matched part. New text uses the file's most common line ending, and the rest stays byte for byte the same.

## Public interfaces

`ProjectPaths`, `Permissions`, `Tool`, `PreparedCall` and `Executor` are in [000](000-architecture.md#main-interfaces).

`Tool.validate` returns a `PreparedCall`. It keeps the Pydantic arguments inside `tools` and exposes only dataclasses: the `ToolRequest` that `permissions` needs, the `Preview` and the `ToolResult`. The arguments are never copied into a second type.

## Example: an approved edit

The model asks for `edit_file` on `src/app.py`, changing `DEBUG = True` to `DEBUG = False`.

1. `executor` parses the JSON and finds the tool. The arguments pass validation.
2. `permissions` checks the path: inside the project, not hidden. A user is present, so the decision is "ask".
3. The preview reads the file, finds the text exactly once, and returns the diff and the file's bytes.
4. `cli` shows the diff, and the user approves.
5. The tool checks the path again. The bytes still match, so it replaces the file.
6. `executor` records `src/app.py` as changed and returns the result to the model.

With `.env` as the path, step 2 denies the call. The file is never opened, the user is told, and the model receives "blocked by policy".

## Failure cases

| Case | Result for the model | Recorded as a fact |
| --- | --- | --- |
| Malformed JSON, unknown tool, invalid or unknown argument | Error naming the problem | No |
| Path outside the project, hidden or protected | Denial | Only for a write or edit |
| Bash command names a hidden file | Denial | Yes, by rule |
| No user present for a write, edit or command | Denial | Yes, by rule |
| Edit text missing or found more than once | Error saying which | No |
| User rejects | Denial | Yes, by user |
| File changed while the diff was shown | Told to read it again | No |
| Write fails, for example because the disk is full | Error; the original file is intact | No |
| Bug in a tool | Error; the run continues | Only what had already happened |

## Security

- Every rule is checked before a file is opened, and the path is checked again before writing.
- The walker checks each entry itself, because permission covers only the starting path.
- The bash check catches accidents, not determined attempts, as the spec accepts.
- Hard links to hidden files are not recognized; see [Known risks](000-architecture.md#known-risks).

## Tests

- **Paths and permissions:** tables of inputs and decisions, including every built-in entry, case variants, links and Windows spellings.
- **Schemas:** a test fails if any tool's schema contains a nested object, reference or union, or allows unknown arguments.
- **Tool list:** a test checks that `permissions` and `tools` name the same tools.
- **Order:** a denied call is run with a preview that fails the test if it is called.
- **File changes:** real temporary folders, with the file changed, created or deleted inside the scripted approval function.

## Rejected alternatives

| Alternative | Why not |
| --- | --- |
| Preview before permission | Reads files that should be denied |
| Permission checks inside each tool | One forgotten check would be a leak |
| Hand-written schemas beside the validation code | The two can drift apart |
| Copying validated arguments into a dataclass per tool | Every argument would be defined twice |
| Tools declare their own permission rule | A new tool could allow itself |

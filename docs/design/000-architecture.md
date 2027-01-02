# 000: Architecture

- **Status:** Approved
- **Date:** 2027-01-01
- **Spec:** [001: Core agent](../specs/001-core-agent.md). "C39" below means its acceptance criterion 39.

Choices marked **(assumed)** were not decided by the project owner and need review.

## Overview

harnesslite is one Python process running one asyncio event loop. `cli` builds the parts and connects them. `agent` loops between `provider` and `executor`. Every tool call goes through `executor`, which is the only code that runs a tool and the only code that records facts.

Two rules carry most of the safety:

- **One route to a tool.** No tool runs without validation, a permission decision and, if needed, the user's approval.
- **Facts come from `executor`, claims from the model.** They meet only when `report` prints them, in separate parts.

## Tech stack and dependencies

| Dependency | Reason |
| --- | --- |
| Python 3.11 or later | First version with `tomllib`, `asyncio.Runner` and `asyncio.timeout` |
| `httpx` | Async HTTP with control over timeouts, retries and error handling |
| `prompt_toolkit` | Prompts that can be withdrawn while waiting, on all platforms; line editing for chat |
| `pydantic` | One model per tool gives both its schema and its validation; also validates the config |
| `bracex` | Expands lists such as `{a,b}` in commands exactly as bash does, with a limit |
| `tree-sitter`, `tree-sitter-bash` | Read a command as bash does, with its quotes, comments and redirects |
| `pywin32` | Windows only: ends a command with all its children, through a job object |
| `psutil` | Windows only: resumes a process that was started suspended |

The standard library covers the rest: `argparse`, `tomllib`, `difflib`, `fnmatch`, `getopt`, `glob` and `re`.

Development only:

| Tool | Reason |
| --- | --- |
| `uv` | Installs Python and locked dependencies the same way locally and in CI |
| `ruff` | Linting and formatting in one fast tool |
| `mypy` | Checks that the data passed between modules matches |
| `pytest` | Test runner |
| `types-pywin32`, `types-psutil` | Types for `mypy`. `typings/` corrects one that is wrong. |

## Modules

The package is `harnesslite`. Imports below are project modules only; no others are allowed.

| Module | Job | May import |
| --- | --- | --- |
| `types` | Dataclasses passed between modules, including `Facts` and `Limits`. No behavior. | none |
| `config` | Merges flags, environment and user config file; validates | `types` |
| `paths` | Decides where a path really leads, and whether it is outside, hidden or protected. Checks the start directory. | none |
| `provider` | `Provider` interface, OpenAI-compatible implementation, fake for tests. Retries and error classification. | `types` |
| `report` | Renders facts and claims; makes control characters visible | `types` |
| `commands` | Reads a bash command into the names and searches in it. Decides nothing. | `paths` |
| `permissions` | Returns allow, deny or ask. Never prompts. Denies unknown tools. | `types`, `paths`, `commands` |
| `tools` (package) | The seven tools: argument models, previews, execution, output limits. Finds bash and manages processes. | `types`, `paths` |
| `executor` | Takes one tool call from validation to result, and records the facts | `types`, `permissions`, `tools` |
| `agent` | Conversation history, system prompt, turn counting | `types`, `provider`, `executor` |
| `cli` | Entry point, prompts, output, signals, exit codes. Connects the parts. | all |

Nothing imports `cli`.

These rules have three consequences:

- `agent` cannot import `tools`, so it gets the tool schemas from `executor.tool_specs()`.
- `executor` cannot import `paths`, so `cli` gives `ProjectPaths` to the permissions and tools objects when it builds them.
- `tools`, `executor` and `agent` cannot prompt or print. `cli` passes in functions for prompts, and asks `report` to render the facts that `executor` recorded.

### The `tools` package

| File | Content |
| --- | --- |
| `files.py` | `read_file`, `write_file`, `edit_file` |
| `search.py` | `find_files`, `search_text`, `list_directory` and their shared directory walker **(assumed)** |
| `bash.py` | The `bash` tool |
| `process.py` | Finding bash, starting processes, ending process trees |
| `base.py` | `Tool` and `PreparedCall`, shared by the files above **(assumed)** |

The import rules apply to the whole package: every file may import only `types`, `paths` and other files in `tools`. Other modules import from `tools` itself, not from its files **(assumed)**.

### Main interfaces

```python
# paths
def check_start_dir(cwd: Path, home: Path) -> str | None      # reason to refuse
class ProjectPaths:
    def check(self, raw: str) -> PathCheck                    # status, real path, whether it is protected
    def spellings(self, raw: str) -> Spellings                # paths on disk that differ only in accent form
    def word_is_hidden(self, pattern: str, folder: str) -> bool                    # for the bash check
    def search_reaches_hidden(self, targets: Sequence[str], folder: str) -> bool   # for a recursive grep

# commands
def read_command(command: str) -> CommandParts                # or UnreadableCommandError, TooManyNamesError

# provider
class Provider(Protocol):
    async def complete(self, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse

# permissions
class Permissions:                                            # built by cli with ProjectPaths and user_present
    def decide(self, request: ToolRequest) -> Decision

# config
def load(flags: Flags, env: Mapping[str, str], file: Path) -> Config   # Config.limits is a types.Limits

# tools
class Tool(Protocol):                                         # built by cli with ProjectPaths and Limits
    spec: ToolSpec
    def validate(self, args: dict) -> PreparedCall            # never touches the disk
class PreparedCall(Protocol):                                 # (assumed) keeps the Pydantic arguments inside tools
    request: ToolRequest
    def preview(self) -> Preview
    async def run(self, preview: Preview | None, keep_waiting: KeepWaiting) -> ToolResult

# executor
class Executor:
    def tool_specs(self) -> list[ToolSpec]
    def start_message(self) -> None                           # clears the facts
    facts: Facts
    async def execute(self, call: ToolCall) -> ToolResult

# report
def make_visible(text: str) -> str                            # shows control characters
def make_exact(text: str) -> str                              # also invisible ones, for approval
def render(facts: Facts, outcome: Outcome) -> str

# agent
class Agent:
    async def run(self, user_message: str) -> Outcome         # finished or turn limit

# functions cli passes to executor
approve: Callable[[Preview], Awaitable[bool]]
keep_waiting: KeepWaiting                                     # Callable[[str, float], Awaitable[bool]]
notify: Callable[[str], None]                                 # denials made by a rule
```

`keep_waiting` asks the time-limit question. `notify` tells the user about a denial made by a rule, which C43 requires for hidden files.

## Main data types

All are dataclasses in `types`, except `ProviderError`, which is an exception there, and `Config`, `PathCheck`, `Spellings` and `CommandParts`, which are dataclasses in their own modules. Pydantic models stay inside `tools` and `config`.

| Type | Content |
| --- | --- |
| `Message` | Role, text, and tool calls or the ID of the call it answers |
| `ToolCall` | ID, name and **raw** argument text, so `executor` can report malformed JSON to the model |
| `ToolRequest` | What `permissions` needs: tool name, and its target path or command |
| `Decision` | Allow, deny or ask, with a reason |
| `Preview` | Text to show (diff or command with time limit), plus the file's bytes at that moment, or "missing" |
| `ToolResult` | Text for the model, whether it is an error, and the exit code or "stopped" for a command |
| `Facts` | Files changed, commands with their outcomes, and denials with "by user" or "by rule" |
| `Outcome` | Finished or turn limit, and the model's final text |
| `ProviderError` | Kind (see Error handling) and a message with the key removed |
| `Limits` | The configurable limits and their defaults. The only definition of either. |

## Main flow

```mermaid
sequenceDiagram
    participant C as cli
    participant A as agent
    participant P as provider
    participant E as executor
    participant R as permissions
    participant T as tools
    C->>E: start_message()
    C->>A: run(message)
    loop until no tool calls or the turn limit
        A->>P: complete(history, tool specs)
        P-->>A: text and tool calls
        loop each call, in order
            A->>E: execute(call)
            E->>T: validate
            E->>R: decide
            alt deny
                E->>C: notify(reason)
            else allow
                E->>T: run
            else ask
                E->>T: preview
                E->>C: approve(preview)
                C-->>E: yes or no
                opt yes
                    E->>T: run
                end
            end
            E->>E: record facts
            E-->>A: result
        end
    end
    A-->>C: outcome
    C->>C: print report.render(facts, outcome)
```

Permission comes before preview, because a preview reads the target file.

## Key mechanisms

### Tool execution

Every call is validated from its arguments alone, checked against the path and hidden-file rules, previewed, approved if needed, and run. A file is written only if it still matches what the user saw. Details: [001: Tool execution](001-tool-execution.md).

### Commands and Ctrl+C

Commands run in bash as separate process trees that can be ended completely. At the time limit, the command and the question to the user wait side by side. Ctrl+C cancels only the work on the current message. Details: [002: Commands](002-commands.md).

### Output

- Everything printed goes through `cli`, which removes the API key and uses `report`'s function to show control characters visibly. That includes characters that reverse text direction.
- Facts come first, then claims. Every line of the claims has a prefix, so an imitation of the facts stays visibly inside the claims (C87).

### Configuration

- Environment variables: `HARNESSLITE_API_KEY`, `HARNESSLITE_API_URL`, `HARNESSLITE_MODEL`, `HARNESSLITE_MAX_TURNS`.
- Flags: `--api-url`, `--model`, `--max-turns`, and `-p PROMPT` for one-shot mode. Interactive mode without a terminal is a usage error.
- Config file: `%APPDATA%\harnesslite\config.toml` on Windows, otherwise `$XDG_CONFIG_HOME/harnesslite/config.toml`, falling back to `~/.config`. Unknown settings give a warning.
- Pydantic validates the file's limits directly into `types.Limits`, so nothing is copied. Numbers in the file must be real numbers, not text. They must also be positive, except that retries may be 0.
- Error messages name the setting and the problem but never show the value, in case a key was pasted into the wrong setting.

## Error handling

| Kind | Handled by | Result |
| --- | --- | --- |
| Tool error, denial, malformed or unknown call | `executor` | Becomes a `ToolResult`; the run continues |
| Rate limit, server error, timeout, dropped connection | `provider` | Retried with waits of 2, 8 and 32 seconds, up to 60 if more retries are configured; then raised |
| Key missing or rejected, unknown model, unreachable endpoint, no tool support, context too long | `provider` | Raised at once as a `ProviderError` with its kind; `cli` prints the message |
| Invalid setting, unsafe start directory, missing bash | `cli` | Message, exit before the first request |
| Bug in a tool | `executor` | Error result to the model; the run continues |

- The 5-minute timeout covers the whole request. `httpx` timeouts apply to each read, so `provider` adds an overall one.
- Providers report unknown models, missing tool support and context overflow differently. `provider` classifies them by status, error code and then message text. An unrecognized error is shown as received, without the key.
- Redirects are not followed, so the key is not sent to another address.

Exit codes in one-shot mode: 0 finished, 1 failure, 2 usage error, 3 turn limit, 130 interrupted.

## Platform differences

| Topic | macOS and Linux | Windows |
| --- | --- | --- |
| Finding bash | `/bin/bash`, then `PATH`. If missing, does not start. | Git for Windows registry entry, the folder of `git.exe`, then standard install folders. The folder must contain `git-bash.exe`, which Cygwin and MSYS2 lack. Never `bash` from `PATH`, which may be WSL. |
| Ending a process tree | New session per command; signal its process group | Job object through `pywin32`. The process starts suspended, joins the job, then `psutil` resumes it, so no child escapes. |
| Path aliases | Case and Unicode composition | Also trailing dots and spaces, short names, data streams and device names |

The Windows process method was tried with Git Bash on Python 3.11 and 3.13: ending the job also ended a background child. `psutil` is needed because Python discards the handle that `pywin32` would need to resume a process. Both packages are installed only on Windows.

## Testing strategy

- **Unit tests** for `paths`, `permissions`, `config` and `report`, mostly tables of inputs and expected results.
- **Tool tests** on real temporary folders and real bash processes, with short time limits.
- **Provider tests** using `httpx`'s mock transport and recorded error shapes from OpenAI, OpenRouter and Ollama. Waiting is replaced so that retries are instant.
- **End-to-end tests** through `cli` with the fake provider and scripted approval functions. The prompts themselves are tested with `prompt_toolkit`'s simulated input.
- **Ctrl+C tests** send a real interrupt to a harnesslite process, in its own console on Windows.
- **Import rule test** that parses the source and fails on any import not in the module table, including inside `tools`.
- **Static checks:** CI runs `ruff` and `mypy`, and installs everything with `uv` from the lock file.
- CI runs the tests on all three platforms. Each test names the criteria it covers. C82 and C93 are manual.

## Rejected alternatives

| Alternative | Why not |
| --- | --- |
| Separate limit types in `config` and `types` | The same fields defined twice and copied |
| Pydantic models passed between modules | Ties every module to the library |
| Threads instead of asyncio | Withdrawing prompts and cancelling requests would need hand-written code, and blocking reads on Windows respond slowly to Ctrl+C |
| `openai` SDK | Heavier, has its own retry behavior, and other servers can return shapes it does not expect |
| `input()` for prompts | Cannot be withdrawn cleanly |
| `pathspec` for `.harnessignore` | An earlier `!` rule could cancel a later one and reveal a hidden folder. `paths` has a small matcher instead, tested with results taken from git. Tried again on 2027-01-02: it still showed files that git ignores, and a rule with 10 wildcards took 7 seconds. |
| `wcmatch` for glob patterns | Works, but would replace only about 30 finished lines and add two packages. Reconsider it if patterns need more features. |
| `PurePath.full_match` for glob patterns | Needs Python 3.13, and a pattern with many wildcards did not finish in 15 seconds |
| `psutil` for ending process trees | With Git Bash on Windows, a child process kept running in all three trials. It is used only to resume a process. |
| `ctypes` for the job object | `pywin32` does the same with code that is easier to read |
| `shutil.which` for finding git and bash | On Windows it looks in the current folder first, so a project could supply its own program |
| `shlex` for commands | Drops the quotes and does not know comments, redirects or subshells. Two reviews found over ten ways past the check. |
| `bashlex` for commands | GPL license, and no release since 2023 |
| `rich` | A second UI dependency whose markup must be kept away from untrusted text |

## Known risks

- **Silent context truncation:** some local servers, including Ollama in some configurations, may shorten a long conversation instead of rejecting it. harnesslite cannot then show the context message. C81 covers only rejection, so the user documentation should mention this.
- **Hard links:** a hard link to a hidden file has no target to resolve, so it is not recognized as hidden.
- **Hidden names that the bash check misses:** it does not follow `git -C docs` or `env -C docs`, and does not read variables other than `$PWD` and `$HOME`. For `grep -R`, it does not look behind links inside the searched folder. Other programs that read whole folders, such as `rg --hidden`, `tar` or `git submodule foreach`, are not recognized. `git grep` is allowed, so it can show a hidden file that git tracks. Text written through a command is checked too, so a README that mentions `.env` is blocked.
- **Unusual commands that the bash check misses:** the check catches accidents, and three reviews showed that it cannot be complete. Each of these can show a hidden file if the user approves it:
  - **Quoted commands:** `trap`, `env -S`, `su -c`, `ash -c`, a command built with `$(...)` inside `bash -c`, `find -exec sh -c 'grep KEY "$1"'`, and a container image named like a shell
  - **Options:** `grep -m $((1))`, `grep -d rec`, options after `<<E`, `bash -O dotglob`, and `git grep` with shortened untracked options or with a path
  - **Syntax:** `time { ...; }`, a line break in a variable before the program, `b/./..` in a folder that does not exist yet, and `[[=e=]]`
  - **Programs:** any program other than `grep` that gets files from `find` or `xargs`, and a shell that an unknown program starts
- **File created after the bash check:** if a hidden file appears after a wildcard was looked up, but before the command runs, it is not noticed.
- **Accents in a folder that cannot be listed:** `find_files` can only look up names in it, fully composed first and then fully decomposed. It uses the first that exists, so it misses a second folder that differs only in accent form, and a name that mixes both forms. Every folder it does search is still checked.
- **Answers typed early:** a full `yes` and Enter typed before a prompt appears still answers it.
- **Huge files without line breaks:** `search_text` reads line by line, so it loads such a file into memory whole.
- **Partly written file:** if writing a new file fails and the part already written cannot be deleted either, that part stays and the facts do not list it.
- **Windows permissions of a replaced file:** permissions set on a single file are lost when it is replaced, and it gets those of its folder. A file that was stricter than its folder becomes more open.
- **Change just before a file is replaced:** a change made between the last comparison and the replacement is lost.
- **Crash while replacing a file:** the old file stays whole, but a temporary file named `.harnesslite-...` can stay beside it.
- **Hard links to a replaced file:** the other names keep the old content.
- **Byte order mark:** replacing a file drops the invisible mark at its start, unless the model writes it again. The prompt shows it as `\ufeff` on the removed line.
- **Owner of a replaced file on macOS and Linux:** the file can get the owner and group of the user who runs harnesslite, and it loses access lists and extended attributes. For example, a file replaced by root in a container can then belong to root.
- **Replacing or editing a very large file:** there is no size limit. The whole file is read and shown in the prompt, which can take a long time and much memory.
- **Long diff of a repetitive file:** two changes far apart in a file with many repeated lines can give a long diff. It is still complete.
- **Characters that stay invisible in the prompt:** Python counts a few as printable, such as the emoji style mark U+FE0F, so they are not shown as codes.
- **Codes typed as text:** in the prompt, an invisible character looks the same as its code written out, such as `\u200b`.
- **Child that leaves its group on macOS and Linux:** a program that deliberately starts its own session keeps running after its command ends.
- **Child of another user on macOS and Linux:** if a command starts a program as another user, for example with `sudo`, harnesslite may not be allowed to end it. It reports this only if bash itself is still running.
- **Git installed in an unusual way on Windows:** if Git is not recorded in the registry, not in a standard folder, and `git.exe` on `PATH` is only a small launcher, as with Scoop, Git Bash is not found and harnesslite does not start.

## Feature designs

| Design | Status |
| --- | --- |
| [001: Tool execution](001-tool-execution.md) | Approved |
| [002: Commands](002-commands.md) | Approved |

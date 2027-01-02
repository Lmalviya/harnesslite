# 002: Commands

- **Status:** Approved
- **Date:** 2027-01-01
- **Spec:** [001: Core agent](../specs/001-core-agent.md). "C59" below means its acceptance criterion 59.
- **Architecture:** [000](000-architecture.md)

## Problem and criteria covered

How an approved command runs, reaches its time limit, and stops with all its child processes, and how Ctrl+C stops any kind of work.

Covers C1–C3, C55–C65, C74 and C90. Validation, the hidden-file check and approval come first and are in [001: Tool execution](001-tool-execution.md).

## Approach

### Processes

- `tools/bash.py` holds the tool: arguments, preview, time limit and result. `tools/process.py` finds bash, starts processes and ends process trees. Only `process.py` contains platform-specific code.
- Each command is a new bash process with no input, and with output and errors combined. Only the first and last parts are kept in memory, half the limit each.
- `cli` builds the command environment without the API key. Any other variable with the same value is also removed.
- Stopping ends the whole process tree at once, without time to clean up. This is simple and the same on every system, but temporary files may stay behind. When a command ends normally, child processes it left behind are also ended, because v0.1 has no background commands.
- On Windows, the command reaches bash in an environment variable, which is removed before the command runs. Git Bash changes some quotes, backslashes and wildcards in arguments.
- asyncio's own wait also waits for the output to close, which a child left behind would block. So `process.py` listens for the exit of bash itself.
- How bash is found and how a tree is ended on each platform is in [Platform differences](000-architecture.md#platform-differences).

### Time limits

- The preview shows the command and the limit that will apply.
- At the time limit, `bash` waits for the process and for `keep_waiting` together. If the process finishes first, the question is cancelled and disappears (C62).
- "Keep waiting" starts the same limit again. "Stop" ends the process tree and returns the output so far, marked as partial.

### Ctrl+C

- `cli` uses one `asyncio.Runner` for the session and calls it once per user message. Ctrl+C cancels only that call.
- At a prompt, `prompt_toolkit` receives Ctrl+C as a key. `cli` turns it into the same cancellation. An interrupted approval counts as neither denied nor run.
- On cancellation, `bash` ends its process tree and `executor` records the command as stopped. Facts are held by `executor`, so they survive and the report can still be shown.
- `agent` gives every unanswered tool call an "interrupted" result. Otherwise the provider would reject the next message.
- File tools give control back to the event loop between files so that cancellation works. A second Ctrl+C breaks a single slow step, such as a bad regular expression.

## Public interfaces

`KeepWaiting` is in [000](000-architecture.md#main-interfaces). `tools` also offers this to `cli`:

```python
def find_bash() -> Path | None      # None means harnesslite must not start
BASH_MISSING: str                   # what to tell the user then
```

`process.py` is used only inside `tools`:

```python
class CommandProcess:
    async def start(
        bash: Path, command: str, cwd: Path, env: dict[str, str], output_limit: int
    ) -> CommandProcess
    async def wait(self) -> int     # exit code
    async def stop(self) -> None    # ends the whole tree
    output: CappedOutput            # first and last parts, and how much was cut
```

## Example: a command that reaches its limit

The model asks for `npm test` with no timeout.

1. The prompt shows the command and a 2-minute limit, and the user approves.
2. `process.py` starts bash in the project directory, with the API key removed from its environment.
3. After 2 minutes, `bash` calls `keep_waiting`. The command keeps running while the question is shown.
4. The user chooses to keep waiting, and another 2 minutes start.
5. At the next question, the tests finish before the user answers. The question disappears.
6. `executor` records the command with its exit code, and the model receives the full result.

If the user had chosen "stop" in step 4, npm and its child processes would have ended. The command would be recorded as stopped.

## Failure cases

| Case | Result |
| --- | --- |
| Bash not found | harnesslite does not start (C1, C3) |
| Command cannot be started | Error to the model; not recorded as run **(assumed)** |
| Non-zero exit code | Exit code and output to the model; the run continues |
| Output over the limit | Beginning and end kept, with what was cut and how to get it |
| Output is not valid UTF-8 | Invalid bytes are replaced with `?`, which takes one byte, so the limit still holds |
| The system refuses to end a command | After 1 second, an error says that it may still be running |
| Ctrl+C while the time-limit question is shown | Same as Ctrl+C while the command runs |
| harnesslite itself is killed | On Windows the job object ends the command. On macOS and Linux it may keep running **(assumed)**. |

## Security

- Commands run with the user's full permissions, as the spec accepts.
- Only the API key is removed from the environment. Other secrets stay visible to commands.
- Commands have no input, so they cannot read the user's answers to prompts. On Windows they also get their own hidden terminal, because programs there can open the terminal directly. A program that asks there waits until the command is stopped.
- `bash` is never taken from `PATH` on Windows, where it may be WSL.

## Tests

- Real bash processes with limits of about a second, on all three platforms.
- Process tree tests start a child that keeps writing to a file, stop the command, and check that the file no longer grows.
- The withdrawn question is tested with a `keep_waiting` that never answers.
- Windows commands with quotes, backslashes and wildcards must reach bash unchanged.
- Ctrl+C tests send a real interrupt to a harnesslite process, in its own console on Windows.

## Rejected alternatives

| Alternative | Why not |
| --- | --- |
| `taskkill /T` on Windows | Follows parent links, which can be broken when Git Bash starts programs |
| Pausing the command while asking | The spec says it keeps running (C59) |

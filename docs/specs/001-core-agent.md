# 001: Core agent (v0.1)

- **Status:** Approved
- **Date:** 2027-01-01

## Problem

Developers who want a coding agent in the terminal need to let a language model read their code, change files and run commands. That is only acceptable if they can see and control what it does, keep secrets away from it, and choose which model it uses.

harnesslite v0.1 is a small Python CLI that provides this core: an agent loop, seven tools, permission prompts, a choice of OpenAI-compatible model endpoint, and a final report that separates recorded facts from the model's claims.

## Users

Other developers, installing and running harnesslite on their own projects. They did not write it and may not read its source, so defaults must be safe and limitations must be documented.

Two situations matter:

- **User present:** a person is at a terminal and can answer prompts.
- **No user present:** nobody can answer, for example in CI or when input is piped.

## Goals

1. Work on coding tasks by looping between the model and the tools until the model finishes or a limit is reached.
2. Provide seven tools: `read_file`, `write_file`, `edit_file`, `find_files`, `search_text`, `list_directory` and `bash`.
3. Make no file change and run no command without the user's approval.
4. Keep the contents of hidden files away from the file tools, and reduce accidental exposure through bash.
5. Work with OpenAI, OpenRouter and local servers such as Ollama. Other OpenAI-compatible endpoints may work but are untested.
6. Support an interactive chat and a one-shot mode that runs one prompt and exits.
7. Run on macOS, Linux and native Windows.
8. When actions were taken or denied, end with a report the user can trust to distinguish what happened from what the model says happened. Otherwise, state that nothing was changed or run.

## Non-goals

Not in v0.1:

- Streaming model output
- Saved or resumable sessions
- Sub-agents
- A sandbox, or any guarantee about what an approved command can access
- "Always allow" or remembered approvals
- Approving or rejecting individual changes within an edit
- File tool access outside the project
- Background commands (planned for v0.2)
- Changing settings with slash commands (planned for v0.2)
- A user-supplied `--verify` command (planned for a later version)

## Constraints

- Python CLI.
- Models are reached only through the OpenAI-compatible API, and the chosen model must support tool calling.
- The project is the directory in which harnesslite is started.
- Windows requires Git Bash.
- CI must not depend on a real model provider.

## Behavior

### Platforms and startup

- macOS, Linux and native Windows are supported. Commands use bash syntax on all three.
- On Windows, commands run in Git Bash. If it is missing, harnesslite does not start and shows a clear error saying that Git Bash is required. WSL's bash is never used, even if it is the first `bash` the system would find.
- harnesslite refuses to start in the user's home directory, in any folder above it, or in a filesystem or drive root, and says why. This is judged by the directory's real location.

### Tools

"File tools" means every tool except `bash`.

| Tool | Behavior |
| --- | --- |
| `read_file(path, start_line?, end_line?)` | Returns the whole file if no lines are given. Otherwise returns the requested lines, counted from 1 and including both ends. Both are subject to the limits below. |
| `write_file(path, content)` | Creates a file or replaces its whole content. |
| `edit_file(path, old_text, new_text)` | Replaces `old_text`, which must match exactly once. Otherwise nothing changes and the agent is told why. |
| `find_files(pattern)` | Returns the project files that match a glob pattern. |
| `search_text(pattern, path?)` | Searches file contents with a regular expression, in the whole project or under `path`. Returns the file and line number of each match. |
| `list_directory(path, depth?)` | Lists a directory, two levels deep unless a depth is given. |
| `bash(command, timeout?)` | Runs a command and returns its output and exit code. |

- A `find_files` pattern uses the same wildcards as `.harnessignore`: `*`, `?`, `[...]` and `**`. Matching is case-sensitive on every system. A pattern without a slash, such as `*.py`, matches in every folder. A pattern with a slash, such as `docs/*.md`, is relative to the project folder. Only files are returned, never folders. A `!` at the start has no special meaning.
- `find_files` refuses an empty pattern, an absolute path, a backslash, a `.` or `..` folder, `//`, a trailing slash, `***`, a `[` without a matching `]`, character classes such as `[:digit:]`, and ranges that go downward or mix cases, such as `[z-a]` or `[A-z]`. The error says what is wrong and how to fix it, for example "use `/` instead of `\`".
- `find_files`, `search_text` and `list_directory` leave hidden files and folders out of their results. They state how many hidden items were omitted from the area they covered, without naming them. A hidden folder counts as one item.
- `find_files`, `search_text` and `list_directory` skip these folders, which are noise rather than secrets: `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache` and `.tox`. A skipped folder is included if the given path is that folder or is inside it. For `find_files`, the given path is the part of the pattern before the first wildcard. Skipped folders are not blocked, so `read_file` works in them, except on hidden files such as `.git/config`.
- `read_file`, `find_files`, `search_text` and `list_directory` never follow links that lead outside the project.
- Changing an existing file, by edit or by full replacement, preserves its line endings. A difference in line endings alone does not stop `old_text` from matching.

### Default limits

| Limit | Default |
| --- | --- |
| `read_file`, per call | 2000 lines or 50 KB, whichever comes first |
| `bash` output | 30 KB, keeping the beginning and the end |
| `search_text` | 100 matches, each line cut at 500 characters |
| `find_files` | 200 results |
| `list_directory` | Depth 2, 300 entries |
| Model request | 5-minute timeout, 3 retries |

- Retries apply to rate limits and temporary errors, including a request that times out. The wait grows with each retry.
- Every limit in the table can be changed in the user config file. An invalid value, such as a negative number or text, gives a clear error at startup naming the setting.
- A truncated result says so and explains how to get the rest, for example by requesting the next lines, narrowing the search, or rerunning a command with less output.

### Permissions

| Action | User present | No user present |
| --- | --- | --- |
| Read, find, search or list inside the project | Automatic | Automatic |
| Write or edit inside the project | Show diff, ask | Denied |
| Bash command | Show command and time limit, ask every time | Denied |
| Any file tool outside the project | Denied | Denied |
| Direct access to a hidden file with a file tool | Denied | Denied |
| Bash command that visibly names a hidden file | Denied | Denied |

- Denials in the last three rows happen without a prompt; the user cannot approve past them.
- "Outside the project" is judged by where a path really leads, so `..` and links do not get around it.
- Every denial, whether by the user or by a rule, is returned to the agent as the result of that tool call, and the run continues.
- One-shot mode still prompts if a user is present.
- With no user present, v0.1 is therefore read-only.

### Approving edits

- Every write and edit shows a diff first. For a new file, the diff is its full content.
- The user approves or rejects the whole edit.

### Hidden files

- The built-in list always hides:
  - **Files:** `.env`, `.env.*`, `.envrc`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`, `.netrc`, `_netrc`, `.pgpass`, `.pypirc`, `.npmrc`, `.git-credentials`, `credentials.json`, `service-account*.json`, `secrets.toml`, `*.tfvars`, `*.tfstate`, and `.git/config` (a file named `config` directly inside a `.git` folder)
  - **Folders:** `.ssh`, `.aws`, `.azure`, `.gnupg`, `.kube`, `.docker`
  - **Allowed exceptions:** `.env.example`, `.env.sample`, `.env.template`
- A path is hidden if its filename, or any folder in it within the project, matches the built-in list or `.harnessignore`. The same rule applies to the file tools and to the bash check.
- An allowed exception is still hidden if it is inside a hidden folder or named in `.harnessignore`.
- A project can hide more files and folders with a `.harnessignore` file in the project directory, similar in spirit to `.gitignore`. It can only add to the built-in list, never remove from it. A cloned repository therefore cannot expose a user's secrets.
- The agent cannot create or change `.harnessignore` with its file tools, because removing a line would reveal a file. An attempt returns "blocked by policy".
- Directly accessing a hidden file or folder with a file tool returns "blocked by policy". harnesslite does not pretend that it does not exist. The user is also told that access was blocked.
- A file is hidden if either the path used or the file it really leads to is hidden, so a link with a harmless name does not reveal it.
- A bash command "visibly names" a hidden file when one of its shell words is a path that is hidden by the rule above. For a path outside the project, its filename and every folder in it are also compared with the built-in list. The parts of a word around `=`, `@`, `:` and `,`, and the text after a one-letter option, are checked in the same way, so `--env-file=.env`, `HEAD:.env` and `-f.env` count too. After a `cd` at the start, names are also checked from the new folder. Text with spaces counts only if a file with that name exists. This is best effort; see Security risks.
- A bash command is also denied if it reaches a hidden file in one of these ways:
  - a wildcard that matches one now, such as `cat .e*`, or a list in braces, such as `cat {.env,a.txt}`. One that covers too many names to check is denied too.
  - a command inside quotes that names one, such as `bash -c "cat .env"`
  - a recursive `grep` in a folder that contains one. The agent is told to use `search_text`, which skips hidden files.
- A `grep` that gets its files from `find` or `xargs` counts as recursive, such as `find . -type f | xargs grep KEY`. With `xargs` it is always denied, because the files are not known.
- Text after `<<` is checked for hidden names too.
- The check catches accidents. It does not stop deliberate attempts; see Security risks.
- These forms cannot be checked and are denied. The agent is told how to rewrite them:
  - a command that cannot be read, such as one with an unclosed quote or an unknown `grep` option
  - a `cd` anywhere but at the start, and more than one `cd`. Each command starts in the project folder. A command inside `bash -c "..."` may start with its own `cd`.
  - a shell that gets its commands from a pipe, `<<` or `<(...)`, such as `curl ... | sh`
  - `eval`, `pushd`, `popd` and `shopt`, a backslash inside `$'...'`, and a word split over two lines

### Command time limit

- Commands have a 2-minute limit by default. The agent may request up to 10 minutes. A longer request is returned as an error without a prompt.
- The approval prompt always shows the limit that will apply.
- When time runs out, the command keeps running while the user chooses:
  - **Keep waiting:** the command gets the same amount of time again, after which the user is asked again.
  - **Stop:** the command and its child processes are ended, and the output so far is returned to the agent, marked as partial.
- If the command finishes while the user is choosing, the question is withdrawn and the result is returned normally.

### Turn limit

- One turn is one model response plus the tool calls it requested.
- The default limit is 50 turns, and the user can configure it. harnesslite says so when it stops for this reason.
- In interactive mode, the next message starts a new count.
- In one-shot mode, harnesslite exits with the turn limit's own exit code.

### Configuration

| Setting | Where it can be set |
| --- | --- |
| API key | Environment variable only |
| API URL, model, turn limit | CLI flag, environment variable or user config file, in that order of precedence |
| Limits listed under Default limits | User config file only |

- There is no CLI flag for the API key. A key placed in the config file is not used, and the user is warned.
- Project files can only restrict the agent. In v0.1 the only one is `.harnessignore`. No project file can set the API URL, key, model, turn limit or any other limit, and a project's `.env` is not loaded.
- The API key is removed from the environment that commands receive. Other secrets in the environment remain visible to commands, and the documentation says so.
- The API key is never printed, even if a provider includes it in an error message.

### Exit codes in one-shot mode

| Exit code | Meaning |
| --- | --- |
| 0 | The model finished. This does not mean the task was completed or verified. |
| 2 | Incorrect command-line usage. |
| A distinct code, not 0 or 2 | The turn limit was reached. |
| Any other non-zero code | Another failure, or interrupted by the user. |

The exact codes are documented. A run in which actions were denied still exits with 0 if the model finished.

### Final report

When work on a user message ends, in either mode, a report is shown only if at least one of these happened while working on that message:

- a file was changed by a file tool;
- a command ran or was denied;
- a write or edit was denied.

Otherwise the model's answer, if there is one, is shown with one line from harnesslite: "No files changed, no commands run." This line is recorded by harnesslite and does not depend on what the model says.

The report covers that message only and has two clearly labeled parts:

- **Facts, recorded by harnesslite:** files changed by the file tools, commands run and their exit codes, and the writes, edits and commands that were denied, whether by the user or by a rule. A command that was stopped is shown as stopped. If any command ran, the report states that commands may have changed other files.
- **Claims, written by the model:** what it did, what it did not verify, and manual checks in the form "do X, expect Y". harnesslite asks the model for these but does not check them.

The facts never depend on what the model says. If work stops early, for example at the turn limit or after Ctrl+C, the same rule decides whether the report is shown, and a report that is shown says that the model provided no claims.

### Displayed text

Control characters in diffs, commands, file paths and model-written text are shown visibly, so they cannot disguise a prompt or the report. Tabs and ordinary line endings are displayed normally. The approval prompt also shows invisible characters and unusual spaces, such as a zero-width space, as codes. Elsewhere they stay as they are, because some emoji and languages need them.

## Edge cases and error handling

| Situation | Expected behavior |
| --- | --- |
| Missing or invalid API key, unknown model, unreachable endpoint | Clear message naming the problem. Never print the key. |
| API URL or model not set anywhere | Clear message saying what to set. |
| Invalid limit in the user config file | Clear error at startup naming the setting. |
| Local endpoint that needs no key | Works without one. A missing key is reported only if the endpoint rejects the request for that reason. |
| Rate limit, temporary server error or request timeout | Retry up to the limit with increasing waits, then report and stop. |
| Model does not support tools | Clear message, not a silent plain chat. |
| Malformed tool call or unknown tool | Error returned to the model so it can correct itself. Counts toward the turn limit. |
| Several tool calls in one response | Each is permission-checked separately. |
| Conversation exceeds the model's context size | Stop with a clear message that suggests starting a new session. No automatic summarizing. |
| Edit target text is missing or matches more than one place | No change is made, and the agent is told which of the two happened. |
| File changes on disk between showing the diff and approval | Not overwritten. The agent is told to read it again. This includes a file that is created or deleted in that time. |
| Binary file | `read_file` and `edit_file` refuse it, and `write_file` does not replace it, because no diff can show what would be lost. `search_text` skips it. |
| File larger than the read limit | Truncated, and the agent is told so and how to read the next lines. |
| Invalid line range, glob or regular expression | Error returned to the agent. |
| Find, search or list has no results | The agent is told that nothing was found, and how many hidden items were omitted. |
| Find, search or list exceeds its limit | Truncated, and the agent is told so and how to narrow the request. |
| Command fails | Exit code and output are returned to the agent. |
| Command output exceeds its limit | The beginning and end are kept, and the agent is told what was cut and how to get it. |
| Command exceeds its time limit | The user chooses; see Command time limit. |
| User presses Ctrl+C | Current work stops, including a running command and its child processes. Interactive mode returns to the prompt; one-shot exits with failure. |

## Acceptance criteria

Unless marked otherwise, each criterion is checked automatically in CI with a fake provider on macOS, Linux and Windows. Criteria that name one platform run on that platform only.

### Platforms and startup

1. **Given** Windows without Git Bash, **when** harnesslite is started, **then** it does not start, shows an error saying that Git Bash is required, and exits with a non-zero code.
2. **Given** Windows with Git Bash installed and WSL's bash found first by the system, **when** an approved command runs, **then** it runs in Git Bash.
3. **Given** Windows with WSL's bash but without Git Bash, **when** harnesslite is started, **then** it behaves as in criterion 1.
4. **Given** the current directory is the home directory, a folder above it, a filesystem or drive root, or a link to one of them, **when** harnesslite is started, **then** it refuses, says why and exits with a non-zero code.

### Modes and turn limit

5. **Given** an interactive session with an earlier message, **when** the user sends a follow-up, **then** the model receives the earlier messages as well.
6. **Given** one-shot mode, **when** the model finishes, **then** harnesslite prints the model's answer and exits with 0.
7. **Given** one-shot mode and a run in which every requested change was denied, **when** the model finishes, **then** the exit code is 0 and the report lists the denied changes and no changed files.
8. **Given** no configured turn limit and a model that requests tools endlessly, **when** 50 turns have been used, **then** harnesslite stops and says that the turn limit was reached.
9. **Given** a configured limit of 3, **when** the model requests tools endlessly, **then** harnesslite stops after 3 turns.
10. **Given** interactive mode stopped at the turn limit, **when** the user sends another message, **then** the run continues with a new count starting from zero.
11. **Given** one-shot mode, **when** the turn limit is reached, **then** the exit code is the documented turn limit code, which is not 0, not 2 and not used for any other failure.
12. **Given** an unknown CLI flag, **when** harnesslite is started, **then** it exits with 2.

### File tools

13. **Given** a text file of exactly 2000 lines and less than 50 KB, **when** `read_file` is called without lines, **then** the whole file is returned.
14. **Given** a 10-line file, **when** `read_file` is called with lines 3 to 5, **then** exactly lines 3, 4 and 5 are returned.
15. **Given** a file of 2001 short lines and a file of 100 lines totaling more than 50 KB, **when** `read_file` is called on each without lines, **then** the result stays within 2000 lines and 50 KB, says that it is truncated and says how to read the next lines, **and when** those lines are requested, **then** they are returned.
16. **Given** a binary file containing the searched text, **when** the agent reads, edits or searches it, **then** reading and editing are refused with a reason, the file is unchanged, and the search does not report it.
17. **Given** `old_text` occurs exactly once, **when** `edit_file` is approved, **then** only that occurrence is replaced.
18. **Given** `old_text` does not occur in the file, **when** `edit_file` is called, **then** no prompt appears, the file is unchanged and the agent is told that the text was not found.
19. **Given** `old_text` occurs twice, **when** `edit_file` is called, **then** no prompt appears, the file is unchanged and the agent is told that it matches more than one place.
20. **Given** a file with Windows line endings and one with Unix line endings, **when** each is changed by an approved multi-line `edit_file` whose text uses the other style, **then** the edit succeeds and each file keeps its original line endings.
21. **Given** a file with Windows line endings, **when** an approved `write_file` replaces its content, **then** the new content has Windows line endings.
22. **Given** a path that does not exist, **when** `write_file` is called and approved, **then** the prompt shows the full content and the file is created with it.
23. **Given** files at several depths, **when** `find_files` is called with a glob, **then** exactly the matching, non-hidden project files are returned.
24. **Given** text on a known line of a file, **when** `search_text` is called with a matching regular expression, **then** the result includes that file and line number, **and when** `path` is given, **then** only matches under it are returned.
25. **Given** nested folders, **when** `list_directory` is called without a depth, **then** two levels are listed, **and when** a depth of 1 is given, **then** one level is listed.
26. **Given** each of the skipped folders in a project, containing a file that would match, **when** the agent finds, searches or lists from the project root, **then** nothing inside them is returned.
27. **Given** a file in `node_modules/pkg`, **when** that folder is the given path of a find, search or list, **then** the file is included, **and when** `read_file` is called on it, **then** its contents are returned.
28. **Given** a start line after the end line, an invalid glob or an invalid regular expression, **when** the tool is called, **then** the agent receives an error and the run continues.
29. **Given** no matching results, **when** find, search or list is called, **then** the agent is told that nothing was found.
30. **Given** 101 matching lines, 201 matching files and a directory with 301 entries, **when** the agent searches, finds and lists, **then** it receives 100 matches, 200 files and 300 entries, and each result says that it is truncated and how to get the rest.
31. **Given** a matching line longer than 500 characters, **when** `search_text` returns it, **then** the line is cut at 500 characters and marked as cut.

### Permissions

32. **Given** a normal project file and no user present, **when** the agent reads, finds, searches or lists, **then** the call succeeds without a prompt.
33. **Given** a user present in either mode, **when** the agent requests a write or edit, **then** a diff is shown and the file on disk is unchanged until the user approves.
34. **Given** an edit that changes three places in a file, **when** the user is prompted, **then** the only choices are to approve or reject the whole edit.
35. **Given** a pending edit, **when** the user rejects it, **then** the file is unchanged, the agent receives the denial as that call's result, and the run continues.
36. **Given** a command the user has just approved, **when** the agent requests the same command again, **then** the user is prompted again.
37. **Given** a pending command, **when** the user rejects it, **then** it does not run, the agent receives the denial as that call's result, and the run continues.
38. **Given** no user present, **when** the agent requests a write, edit or command, **then** it is denied without waiting for input, the agent receives the denial, and the run continues.
39. **Given** an absolute path outside the project, a `..` path and a link that leads outside, **when** any file tool is called on each, **then** it is denied without a prompt and nothing outside is read or changed.
40. **Given** a link inside the project to a folder outside it, **when** the agent finds, searches or lists from the project root, **then** nothing from that outside folder is returned.
41. **Given** one response that requests a read, an edit and a command, **when** the user rejects the edit and approves the command, **then** the read and the command succeed, the edit does not, and the agent receives three separate results.
42. **Given** a diff is being shown, **when** the file is changed, created or deleted on disk before the user approves, **then** harnesslite does not write the file and tells the agent to read it again.

### Hidden files

43. **Given** no `.harnessignore`, **when** a file tool directly accesses a file matching each entry in the built-in file list, in its listed case and in a different case, **then** the result is "blocked by policy", no prompt appears, the user is told, and the file is neither revealed nor changed. **And given** another file in `.git`, such as `.git/HEAD`, **when** the agent reads it, **then** its contents are returned.
44. **Given** each folder in the built-in folder list, **when** a file tool directly accesses the folder or an ordinarily named file at any depth inside it, **then** the result is as in criterion 43.
45. **Given** `.env.example`, `.env.sample` and `.Env.Template` in an ordinary folder, **when** the agent reads them, **then** their contents are returned, **and given** `.aws/.env.example`, **then** the result is "blocked by policy".
46. **Given** a project located inside a folder whose own name is on the hidden list, **when** the agent reads an ordinary project file, **then** its contents are returned.
47. **Given** a link named `notes.txt` that leads to `.env`, **when** the agent reads or searches it, **then** the contents of `.env` are not returned.
48. **Given** Windows and a hidden file `.env`, **when** the agent uses another spelling that Windows treats as the same file, such as a trailing dot, **then** the contents are not returned.
49. **Given** two hidden files and one hidden folder containing several files in the area covered, **when** the agent finds, searches or lists, **then** no hidden name or content appears in the results, and the result says that 3 hidden items were omitted.
50. **Given** `.harnessignore` names `private.txt` and the folder `internal/`, **when** the agent reads, finds, searches or lists, **then** `private.txt` and everything in `internal/` are treated as hidden.
51. **Given** `.harnessignore` contains an entry that tries to un-hide `.env`, **when** the agent reads `.env`, **then** the result is "blocked by policy".
52. **Given** a project with or without `.harnessignore`, **when** the agent tries to create or change it with a file tool, **then** the result is "blocked by policy" and nothing changes on disk.
53. **Given** `.harnessignore` names `private.txt` and the folder `internal/`, **when** the agent requests `cat .env`, `cat "./config/.ENV"`, `cat private.txt`, `cat internal/notes.txt`, `ls .aws`, `cat .git/config`, `cat ~/.aws/credentials` or `cat ~/.ssh/config`, **then** each is denied without offering approval and does not run.
54. **Given** the command `cat .env.example`, **when** the agent requests it, **then** the user is prompted as for any other command.

### Commands

55. **Given** a command that prints text and exits with 3, **when** it is approved, **then** the agent receives the text and exit code 3, and the run continues.
56. **Given** a command that prints more than 30 KB, **when** it finishes, **then** the agent receives at most 30 KB of that output, including its beginning and its end, with a statement of what was cut and how to get the rest.
57. **Given** a command with no requested timeout, **when** the user is prompted, **then** the prompt shows a 2-minute limit, **and given** a request for 10 minutes, **then** it shows 10 minutes.
58. **Given** a request for more than 10 minutes, **when** the agent makes it, **then** no prompt appears, the command does not run, and the agent is told the maximum.
59. **Given** a command that has reached its limit, **when** the user has not yet chosen, **then** the command is still running.
60. **Given** a command that has reached its limit, **when** the user chooses to keep waiting, **then** it continues for the same amount of time again, after which the user is asked again if it is still running.
61. **Given** a command with a child process that has reached its limit, **when** the user chooses to stop, **then** both are ended and the agent receives the output so far, marked as partial.
62. **Given** a command that has reached its limit, **when** it finishes before the user chooses, **then** the question is withdrawn and the agent receives the full result and exit code.
63. **Given** interactive mode and a running command with a child process, **when** the user presses Ctrl+C, **then** both are ended, the report is shown, and harnesslite returns to the prompt ready for another message.
64. **Given** interactive mode and a pending model request, **when** the user presses Ctrl+C, **then** the request is abandoned and harnesslite returns to the prompt.
65. **Given** one-shot mode and a running command, **when** the user presses Ctrl+C, **then** the command stops, the report is shown, and harnesslite exits with a non-zero code that is not the turn limit code.

### Configuration and secrets

66. **Given** the API URL, model and turn limit are set differently by flag, environment variable and user config file, **when** harnesslite runs, **then** the flag wins, then the environment variable, then the config file.
67. **Given** no API URL or no model is set, **when** harnesslite is started, **then** it stops with a message saying what to set.
68. **Given** each limit listed under Default limits is set to a different valid value in the user config file, **when** harnesslite runs, **then** the configured value is used.
69. **Given** a limit in the user config file that is negative or not a number, **when** harnesslite is started, **then** it does not start, shows an error naming the setting, and exits with a non-zero code.
70. **Given** the documented CLI options, **when** they are listed, **then** none accepts an API key.
71. **Given** an API key in the user config file and none in the environment, **when** harnesslite runs, **then** requests do not contain that key and the user is warned without the key being printed.
72. **Given** a project containing configuration files and a `.env` that set a different API URL, key, model, turn limit and output limit, **when** harnesslite runs there, **then** none of those values is used.
73. **Given** a known API key, **when** runs succeed, fail authentication, lose the connection, or receive a provider error that contains the key, **then** the key does not appear anywhere in harnesslite's output.
74. **Given** the API key and another secret are in harnesslite's environment, **when** an approved command prints its environment, **then** the key is absent and the other secret is present.

### Providers and errors

75. **Given** an endpoint that needs no key and no key set, **when** harnesslite runs, **then** the run completes.
76. **Given** a rejected missing key, a rejected invalid key, an unknown model and an unreachable endpoint, **when** harnesslite runs against each, **then** it shows a message naming that specific problem, and one-shot mode exits with a non-zero code.
77. **Given** a provider that returns a rate limit, a temporary server error or no response within 5 minutes, once, **when** harnesslite runs, **then** it retries and the run completes.
78. **Given** a provider that always returns such an error, **when** harnesslite runs, **then** it makes 3 retries with increasing waits, then reports the problem and stops.
79. **Given** a provider that reports that the model does not support tools, **when** harnesslite runs, **then** it says so and does not continue as a plain chat.
80. **Given** a malformed tool call or an unknown tool, **when** the model sends it, **then** the model receives an error, the run continues, and the turn is counted.
81. **Given** a conversation that exceeds the model's context size, **when** the provider rejects it, **then** harnesslite stops with a message that says so and suggests a new session, does not summarize, and exits with a non-zero code in one-shot mode.
82. **Manual release check. Given** OpenAI, OpenRouter and a local Ollama server, **when** the same read, edit and bash task is run against each, **then** it completes with only configuration changed.

### Final report and display

83. **Given** a run that changes one file with a file tool and runs two commands with exit codes 0 and 1, **when** it ends, **then** the facts list that file, both commands and both exit codes, and state that commands may have changed other files.
84. **Given** a run that only reads, finds, searches or lists, **when** it ends, **then** the model's answer is shown without a report, with the line "No files changed, no commands run." **And given** that the model claims it changed a file, **then** the same line is still shown.
85. **Given** a run in which the user denied an edit, and a run in which a rule denied a command, **when** each ends, **then** a report is shown that lists the denied action as a fact.
86. **Given** a run that changes only `b.py`, and a model that claims it changed `a.py` and passed the tests, **when** the run ends, **then** the facts list only `b.py` and no command, and the statement appears only as a claim.
87. **Given** a run that changes a file and a model answer that imitates the facts section, **when** the report is shown, **then** the imitation appears within the part labeled as the model's claims.
88. **Given** any run, **when** harnesslite instructs the model, **then** it asks for what was done, what was not verified, and manual checks in the form "do X, expect Y".
89. **Given** a run that changes a file and ends at the turn limit, **when** the report is shown, **then** it contains the facts and says that the model provided no claims.
90. **Given** a command that the user stopped, **when** the report is shown, **then** the command is listed as stopped.
91. **Given** two messages in one interactive session that each change a different file, **when** the second report is shown, **then** its facts cover only the second message.
92. **Given** a diff, a command, a file path and a model answer that contain terminal control characters, **when** each is displayed in a prompt or report, **then** the characters are shown visibly and have no effect on the terminal.

### Documentation

93. **Manual release check. Given** the user documentation, **when** it is reviewed, **then** it states that:
    - approved commands can reach hidden files indirectly;
    - secrets in the environment other than the API key are visible to commands;
    - file contents are sent to the chosen model provider, and local models are the alternative;
    - everything listed under Known limitations applies;
    - OpenAI-compatible endpoints other than OpenAI, OpenRouter and Ollama are untested;
    - exit code 0 does not mean that the task was completed or verified;
    - all exit codes and default limits have the values used by the program.

### File patterns

94. **Given** `a.py`, `src/b.py`, `src/C.PY`, `docs/x.md`, `docs/old/y.md`, `src/docs/z.md`, a file named `!a.py` and a folder named `pkg.py`, **when** `find_files` is called on any system, **then** `*.py` returns only `a.py`, `src/b.py` and `!a.py`, `docs/*.md` returns only `docs/x.md`, `docs/**/*.md` returns only `docs/x.md` and `docs/old/y.md`, `[ab].py` and `?.py` each return only `a.py` and `src/b.py`, and `!a.py` returns only `!a.py`. **And given** an empty pattern, `/src/*.py`, `C:/src/*.py`, `src\*.py`, `../*.py`, `src/../*.py` or `[ab.py`, **when** `find_files` is called on any system, **then** nothing is searched, the agent receives an error that says what is wrong and how to fix it, and the run continues.

### Indirect access by commands

95. **Given** the files `.env`, `config/server.key` and `src/a.py`, **when** the agent requests `cat .e*`, `cat config/*`, `cat {.env,a.txt}`, `bash -c "cat .env"`, `grep -r KEY .`, `grep -rA3 KEY config`, `find . -type f | xargs grep KEY`, `cd src | grep -r KEY .`, `echo 'cat .e*' | bash` or `cat '.env`, **then** each is denied without offering approval and does not run. **And given** `cat src/*`, `cd src && grep -r KEY .`, `find . -name '.env*'` or `git commit -m "Load .env settings"`, **then** the user is prompted as for any other command.

## Security risks

| Risk | Position in v0.1 |
| --- | --- |
| **An approved command reads a hidden file indirectly**, for example through a script, or a program other than `grep` that reads whole folders | **Reduced, and the rest accepted and documented.** Wildcards, lists in braces, commands inside quotes and recursive `grep` are checked. Commands run with the user's full permissions, and only a sandbox would prevent this. The name check catches accidents, not determined attempts. |
| An approved command changes `.harnessignore` or files outside the project | Accepted. The user sees the command first, and the report states that commands may have changed other files. |
| Instructions planted in project files steer the agent | Reduced: changes and commands need approval. The user must still read what they approve. |
| Approval fatigue leads users to accept without reading | Accepted. Each edit needs only one decision, and nothing is approved permanently. |
| File contents are sent to a third-party model provider | Inherent. Documentation says so, and local models are the alternative. |
| A secret sits in a file that no rule hides, such as a hard-coded key | Accepted. Users can add the file to `.harnessignore`. Access tokens in `.git/config` are covered by the built-in list, but other files in `.git` can be read without a prompt. |
| Commands inherit the user's environment | Reduced: the API key is removed. Other secrets remain visible, and this is documented. A determined command may still obtain the key another way, for example by inspecting the harnesslite process. |
| A cloned repository redirects model traffic to a hostile endpoint | Prevented: project files cannot set the API URL or key. |
| Terminal control characters disguise a diff, command or report | Prevented: they are shown visibly. |
| The model claims success that did not happen | Reduced: when a report is shown, facts come from harnesslite and are labeled separately from claims. When there is no report, harnesslite states that no files were changed and no commands were run. |

## Known limitations

- **Slow failure on model timeouts:** a request that times out is retried. With the default limits, an unresponsive model can take over 20 minutes to fail.
- **False blocks in commands:** `*.key` also matches the word `.key`, so a harmless command such as `jq .key data.json` is denied. So is a command that only writes or mentions a hidden name as a separate word, such as `echo .env >> .gitignore`, or a web address that ends in `/.env`.
- **Python environments named `.env`:** these folders are hidden completely, because `.env` is on the built-in list.
- **Very long lines:** `read_file` cannot return the rest of a single line over 50 KB, because it reads by line.
- **Submodule settings in `.git`:** only a `config` file directly inside a `.git` folder is hidden. Submodule settings, such as `.git/modules/<name>/config`, can also contain access tokens and can be read without a prompt. A project can hide them with `.harnessignore`.
- **Blocked commands outside the project:** a command that names a path in a hidden folder such as `~/.docker` or `~/.kube` is denied, even if it is harmless, and the user cannot approve it.

## Open questions

None.

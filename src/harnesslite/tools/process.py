"""Finds bash, starts commands and ends them with all their children.

The only file with code for one system, apart from the path rules in `paths`.
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Self

from harnesslite.tools.base import ToolError

END_SECONDS = 1  # how long ending a command, or its last output, may take


class CappedOutput:
    """Keeps the beginning and the end of the output, half the limit each."""

    def __init__(self, limit: int) -> None:
        self._head_size = limit // 2
        self._tail_size = limit - self._head_size
        self._head = b""
        self._tail = b""
        self.cut = 0  # bytes left out between them

    def add(self, chunk: bytes) -> None:
        room = self._head_size - len(self._head)
        self._head += chunk[:room]
        tail = self._tail + chunk[room:]
        extra = max(0, len(tail) - self._tail_size)
        self._tail = tail[extra:]
        self.cut += extra

    def text(self) -> str:
        if not self.cut:
            return _decode(self._head + self._tail)
        note = f"\n[{self.cut} bytes cut]\n"
        return _decode(self._head) + note + _decode(self._tail)


def _decode(output: bytes) -> str:
    # "?" takes one byte, so replacing bad bytes cannot exceed the limit.
    return output.decode("utf-8", errors="replace").replace("\ufffd", "?")


class _Events(asyncio.SubprocessProtocol):
    """Collects output, and tells the end of bash from the end of the output.

    asyncio's own wait() needs both, so a child left behind would block it.
    """

    def __init__(self, output: CappedOutput) -> None:
        self.output = output
        self.exited = asyncio.Event()
        self.closed = asyncio.Event()

    def pipe_data_received(self, fd: int, data: bytes) -> None:
        self.output.add(data)

    def process_exited(self) -> None:
        self.exited.set()

    def connection_lost(self, exc: Exception | None) -> None:
        self.closed.set()


if sys.platform == "win32":
    import winreg

    import psutil
    import win32api
    import win32con
    import win32job

    BASH_MISSING = (
        "Git Bash is required. Install Git for Windows from https://git-scm.com, "
        "then start harnesslite again."
    )
    COMMAND_VARIABLE = "HARNESSLITE_COMMAND"
    # Paused, so that bash cannot start a child before it joins the job.
    CREATE_SUSPENDED = 0x4
    # With its own hidden terminal, so that no program in the command can read
    # what the user types for harnesslite.
    CREATION_FLAGS = CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW
    # Ending a process, and adding it to a job.
    JOB_ACCESS = win32con.PROCESS_TERMINATE | win32con.PROCESS_SET_QUOTA

    def find_bash() -> Path | None:
        """Find Git Bash. Never takes bash from PATH, where it may be WSL's."""
        for folder in _git_folders():
            # Not usr/bin/bash.exe, which does not add tools such as ls to PATH.
            bash = folder / "bin" / "bash.exe"
            # Cygwin and MSYS2 also have git and bash, but not git-bash.exe.
            if _is_file(folder / "git-bash.exe") and _is_file(bash):
                return bash
        return None

    def _git_folders() -> Iterator[Path]:
        """Folders where Git may be installed, the most reliable first."""
        yield from _recorded_git_folders()
        for git in _on_path("git.exe"):
            # git.exe is in cmd, bin or mingw64/bin.
            yield git.parent.parent
            yield git.parent.parent.parent
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            if variable in os.environ:
                yield Path(os.environ[variable], "Git")
        if "LOCALAPPDATA" in os.environ:
            yield Path(os.environ["LOCALAPPDATA"], "Programs", "Git")

    def _recorded_git_folders() -> Iterator[Path]:
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\GitForWindows") as key:
                    folder, _ = winreg.QueryValueEx(key, "InstallPath")
            except OSError:
                continue  # not recorded here, so the other places are tried
            yield Path(folder)

    def _bash_call(command: str, env: dict[str, str]) -> tuple[str, dict[str, str]]:
        """Return the text for `bash -c`, and the environment it needs.

        Git Bash changes some quotes, backslashes and wildcards in arguments, but
        not in variables. The variable is removed before the command runs.
        """
        script = f'eval "unset {COMMAND_VARIABLE}; ${COMMAND_VARIABLE}"'
        return script, {**env, COMMAND_VARIABLE: command}

    class _ProcessTree:
        """A Windows job. It also ends its processes if harnesslite is killed."""

        def __init__(self) -> None:
            self._job = win32job.CreateJobObject(None, "")
            kind = win32job.JobObjectExtendedLimitInformation
            limits = win32job.QueryInformationJobObject(self._job, kind)
            flag = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            limits["BasicLimitInformation"]["LimitFlags"] |= flag
            win32job.SetInformationJobObject(self._job, kind, limits)

        def add(self, pid: int) -> None:
            process = win32api.OpenProcess(JOB_ACCESS, False, pid)
            win32job.AssignProcessToJobObject(self._job, process)
            psutil.Process(pid).resume()

        def end(self) -> None:
            win32job.TerminateJobObject(self._job, 1)

else:
    import signal

    BASH_MISSING = "bash is required. Install it, then start harnesslite again."
    BIN_BASH = Path("/bin/bash")
    CREATION_FLAGS = 0

    def find_bash() -> Path | None:
        if _is_file(BIN_BASH):
            return BIN_BASH
        return next(_on_path("bash"), None)

    def _bash_call(command: str, env: dict[str, str]) -> tuple[str, dict[str, str]]:
        return command, env

    class _ProcessTree:
        """A process group. Bash leads it, because it starts its own session."""

        def add(self, pid: int) -> None:
            self._group = pid

        def end(self) -> None:
            try:
                os.killpg(self._group, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                # Usually nothing is left to end: macOS reports ended processes as
                # a missing permission. stop() notices if bash is still running.
                return


def _is_file(path: Path) -> bool:
    # Unlike Path.is_file, returns False for a folder that cannot be opened.
    return os.path.isfile(path)


def _on_path(name: str) -> Iterator[Path]:
    """Find a program on PATH.

    Unlike shutil.which, skips the current folder and relative ones. Otherwise a
    project could supply its own program.
    """
    for entry in os.get_exec_path():
        program = Path(entry, name)
        if program.is_absolute() and _is_file(program) and os.access(program, os.X_OK):
            yield program


async def _start_bash(
    bash: Path, command: str, cwd: Path, env: dict[str, str], events: _Events
) -> asyncio.SubprocessTransport:
    """Start bash. On Windows it stays paused until it joins a process tree."""
    script, bash_env = _bash_call(command, env)
    transport, _ = await asyncio.get_running_loop().subprocess_exec(
        lambda: events,
        *(str(bash), "-c", script),
        cwd=cwd,
        env=bash_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # Windows ignores it
        creationflags=CREATION_FLAGS,
    )
    return transport


class CommandProcess:
    """A running command."""

    def __init__(
        self,
        transport: asyncio.SubprocessTransport,
        events: _Events,
        tree: _ProcessTree,
    ) -> None:
        self._transport = transport
        self._events = events
        self._tree = tree
        self._tree_ended = False
        self.output = events.output

    @classmethod
    async def start(
        cls, bash: Path, command: str, cwd: Path, env: dict[str, str], output_limit: int
    ) -> Self:
        events = _Events(CappedOutput(output_limit))
        tree = _ProcessTree()
        try:
            transport = await _start_bash(bash, command, cwd, env, events)
        except (OSError, ValueError) as error:  # ValueError: a null character
            raise ToolError(
                f"The command could not be started in {cwd}: {error}"
            ) from None
        try:
            tree.add(transport.get_pid())
        except BaseException:
            transport.close()  # also ends bash, which may still be paused
            raise
        return cls(transport, events, tree)

    async def wait(self) -> int:
        """Wait for bash to end, end what it left behind, and return its exit code."""
        await self._events.exited.wait()
        self._end_tree()
        await self._read_last_output()
        code = self._transport.get_returncode()
        assert code is not None  # bash has exited
        return code

    async def stop(self) -> None:
        """End the command and all its children at once."""
        self._end_tree()
        try:
            await asyncio.wait_for(self._events.exited.wait(), END_SECONDS)
        except TimeoutError:
            raise ToolError(
                "The command could not be stopped and may still be running."
            ) from None
        await self.wait()

    def _end_tree(self) -> None:
        # Not again after bash has exited: its process number may be reused.
        if self._tree_ended:
            return
        self._tree_ended = self._events.exited.is_set()
        self._tree.end()

    async def _read_last_output(self) -> None:
        try:
            await asyncio.wait_for(self._events.closed.wait(), END_SECONDS)
        except TimeoutError:
            # A child that left the group still holds the output open.
            self._transport.close()

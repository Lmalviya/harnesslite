import asyncio
import os
import subprocess
import sys
import time
import tracemalloc
from contextlib import nullcontext
from pathlib import Path

import pytest
from helpers import folder_mode

from harnesslite.tools import ToolError, find_bash
from harnesslite.tools.process import CappedOutput, CommandProcess

if sys.platform == "win32":
    import psutil
    import pywintypes
    import win32job

KEEP_WRITING = "while true; do echo x >> out; sleep 0.05; done"

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
not_on_windows = pytest.mark.skipif(sys.platform == "win32", reason="not on Windows")


async def start(command: str, cwd: Path, limit: int = 1000) -> CommandProcess:
    bash = find_bash()
    assert bash
    return await CommandProcess.start(bash, command, cwd, dict(os.environ), limit)


def finish(command: str, cwd: Path, limit: int = 1000) -> tuple[int, str]:
    """Run a command to its end, and return its exit code and output."""

    async def run() -> tuple[int, str]:
        process = await start(command, cwd, limit)
        code = await asyncio.wait_for(process.wait(), 10)
        return code, process.output.text()

    return asyncio.run(run())


async def wait_for_file(file: Path) -> None:
    async with asyncio.timeout(10):
        while not file.exists():
            await asyncio.sleep(0.02)


def assert_not_growing(file: Path) -> None:
    size = file.stat().st_size
    assert size > 0
    time.sleep(0.5)
    assert file.stat().st_size == size


def add_program(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o755)
    return path


def add_git(folder: Path) -> Path:
    """Simulate Git for Windows, and return its bash."""
    add_program(folder / "git-bash.exe")
    return add_program(folder / "bin" / "bash.exe")


def run_in_new_process(
    code: str, cwd: Path, input_text: str = "", flags: int = 0
) -> str:
    """Run code that uses the functions above, and return what it prints."""
    setup = f"""
import asyncio, os, sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).parent)!r})
from test_process import KEEP_WRITING, finish, start, wait_for_file
"""
    result = subprocess.run(
        [sys.executable, "-c", setup + code],
        cwd=cwd,
        input=input_text,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        timeout=20,
        creationflags=flags,
    )
    return result.stdout


# Ending a command


def test_stop_ends_the_command_and_its_child(tmp_path: Path) -> None:
    """C61"""

    async def run() -> str:
        process = await start(f"echo begun; ({KEEP_WRITING}) & sleep 60", tmp_path)
        await wait_for_file(tmp_path / "out")
        await asyncio.wait_for(process.stop(), 10)
        return process.output.text()

    assert asyncio.run(run()) == "begun\n"
    assert_not_growing(tmp_path / "out")


@pytest.mark.parametrize("redirect", ["", "> /dev/null 2>&1"])
def test_child_left_behind_is_ended(redirect: str, tmp_path: Path) -> None:
    command = (
        f"({KEEP_WRITING}) {redirect} & until [ -s out ]; do sleep 0.05; done; exit 7"
    )
    assert finish(command, tmp_path) == (7, "")
    assert_not_growing(tmp_path / "out")


def test_stop_after_the_end_does_nothing(tmp_path: Path) -> None:
    async def run() -> int:
        process = await start("exit 3", tmp_path)
        await process.wait()
        await process.stop()
        return await process.wait()

    assert asyncio.run(run()) == 3


@not_on_windows
def test_child_in_its_own_session_does_not_block_the_end(tmp_path: Path) -> None:
    child = "import os, time; os.setsid(); open('ready', 'w'); time.sleep(15)"
    command = f'"{sys.executable}" -c "{child}" & until [ -e ready ]; do :; done'
    assert finish(command, tmp_path) == (0, "")


@on_windows
def test_command_ends_when_harnesslite_is_killed(tmp_path: Path) -> None:
    code = """
async def main():
    process = await start(KEEP_WRITING, Path.cwd())  # kept, or it would end
    await wait_for_file(Path("out"))
    os._exit(0)

asyncio.run(main())
"""
    run_in_new_process(code, tmp_path)
    time.sleep(0.3)  # Windows ends the command just after harnesslite
    assert_not_growing(tmp_path / "out")


@not_on_windows
def test_refused_stop_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Happens when the command runs as another user, as with sudo."""

    def refuse(group: int, signal: int) -> None:
        raise PermissionError

    async def run() -> None:
        process = await start("sleep 20", tmp_path)
        with monkeypatch.context() as patch:
            patch.setattr("os.killpg", refuse)
            with pytest.raises(ToolError, match="may still be running"):
                await asyncio.wait_for(process.stop(), 5)
        await process.stop()

    asyncio.run(run())


@on_windows
def test_command_waits_until_it_joins_its_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform == "win32":
        join = win32job.AssignProcessToJobObject

        def join_late(job: pywintypes.HANDLEType, process: int) -> None:
            time.sleep(0.5)
            assert not (tmp_path / "out").exists()
            join(job, process)

        monkeypatch.setattr(win32job, "AssignProcessToJobObject", join_late)
    assert finish("echo x > out", tmp_path) == (0, "")
    assert (tmp_path / "out").exists()


@on_windows
def test_command_that_cannot_join_its_group_is_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(job: object, process: int) -> None:
        raise OSError("refused")

    async def run() -> None:
        with pytest.raises(OSError, match="refused"):
            await start("sleep 20", tmp_path)
        async with asyncio.timeout(5):
            while sys.platform == "win32" and psutil.Process().children():
                await asyncio.sleep(0.02)

    monkeypatch.setattr("win32job.AssignProcessToJobObject", refuse)
    asyncio.run(run())


# Running a command


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ('x="1";echo "$x"', "1\n"),
        (r"printf '%s\n' \\x 'c\d' \"q\"", '\\x\nc\\d\n"q"\n'),
        ("echo '*' *.zz", "* *.zz\n"),
        ("echo\t*.txt", "a.txt\n"),
        ("echo one\necho 'é 👋'", "one\né 👋\n"),
        ("echo ${HARNESSLITE_COMMAND-unset}", "unset\n"),
    ],
)
def test_command_reaches_bash_unchanged(
    command: str, expected: str, tmp_path: Path
) -> None:
    (tmp_path / "a.txt").write_text("")
    assert finish(command, tmp_path) == (0, expected)


def test_command_has_no_input(tmp_path: Path) -> None:
    # A new process, because pytest already runs the tests without input.
    code = "print(finish('cat; echo done', Path.cwd()))"
    printed = run_in_new_process(code, tmp_path, input_text="yes")
    assert printed.strip() == r"(0, 'done\n')"


@on_windows
def test_command_cannot_reach_the_terminal(tmp_path: Path) -> None:
    """A program could otherwise read the user's answers to prompts."""
    code = """
import win32console
change = "import win32console; win32console.SetConsoleTitle('changed')"
win32console.SetConsoleTitle("original")
print(finish(f'"{Path(sys.executable).as_posix()}" -c "{change}"', Path.cwd()))
print(win32console.GetConsoleTitle())
"""
    # Its own terminal, because CI may have none. This one stays hidden.
    flags = 0x08000000  # CREATE_NO_WINDOW
    printed = run_in_new_process(code, tmp_path, flags=flags)
    assert printed.split("\n")[:2] == ["(0, '')", "original"]


def test_errors_are_part_of_the_output(tmp_path: Path) -> None:
    assert finish("echo one; echo two >&2", tmp_path) == (0, "one\ntwo\n")


@pytest.mark.parametrize("command", ["echo hi", "echo \0"])
def test_command_that_cannot_start(command: str, tmp_path: Path) -> None:
    folder = tmp_path if "\0" in command else tmp_path / "gone"
    with pytest.raises(ToolError, match="could not be started"):
        finish(command, folder)


# Limiting the output


def test_long_output_keeps_its_beginning_and_end(tmp_path: Path) -> None:
    """C56"""
    command = "printf start; head -c 1000000 /dev/zero | tr '\\0' x; printf end"
    _, text = finish(command, tmp_path, limit=20)
    assert text == "startxxxxx\n[999988 bytes cut]\nxxxxxxxend"


def test_output_at_the_limit_is_whole(tmp_path: Path) -> None:
    # The middle of the limit falls inside the second character.
    assert finish("printf 'aéb'", tmp_path, limit=4) == (0, "aéb")


def test_invalid_and_split_characters_are_replaced(tmp_path: Path) -> None:
    assert finish(r"printf 'a\xffb'", tmp_path) == (0, "a?b")
    _, text = finish("printf 'aé---éb'", tmp_path, limit=4)
    assert text == "a?\n[5 bytes cut]\n?b"


def test_long_output_uses_little_memory() -> None:
    output = CappedOutput(30 * 1024)
    tracemalloc.start()
    for _ in range(1000):
        output.add(bytes(60_000))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 1_000_000


# Finding bash


@pytest.fixture
def no_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Simulate Windows with WSL's bash and no Git, in an empty project."""
    if sys.platform != "win32":
        pytest.skip("Windows only")

    def no_key(*args: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr("winreg.OpenKey", no_key)
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    wsl = add_program(tmp_path / "System32" / "bash.exe")
    monkeypatch.setenv("PATH", str(wsl.parent))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    return tmp_path


def record_git(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate the registry entry that Git for Windows makes."""

    def open_key(root: int, name: str) -> nullcontext[None]:
        assert name == r"SOFTWARE\GitForWindows"
        return nullcontext()

    def query_value(key: None, name: str) -> tuple[str, int]:
        assert name == "InstallPath"
        return str(folder), 1

    monkeypatch.setattr("winreg.OpenKey", open_key)
    monkeypatch.setattr("winreg.QueryValueEx", query_value)


def test_wsl_bash_is_never_used(no_git: Path) -> None:
    """C3"""
    assert find_bash() is None


def test_recorded_git_is_used_before_wsl(
    no_git: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C2"""
    bash = add_git(no_git / "My Git")
    record_git(no_git / "My Git", monkeypatch)
    assert find_bash() == bash


@pytest.mark.parametrize("git_folder", ["cmd", "mingw64/bin"])
def test_git_on_path_is_used_if_the_recorded_folder_is_gone(
    git_folder: str, no_git: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_git(no_git / "gone", monkeypatch)
    bash = add_git(no_git / "Portable")
    git = add_program(no_git / "Portable" / git_folder / "git.exe")
    monkeypatch.setenv("PATH", f"{no_git / 'System32'}{os.pathsep}{git.parent}")
    assert find_bash() == bash


@pytest.mark.parametrize(
    "folder", ["ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA/Programs"]
)
def test_standard_folders_are_searched(folder: str, no_git: Path) -> None:
    bash = add_git(no_git / folder / "Git")
    assert find_bash() == bash


def test_git_in_the_project_is_ignored(
    no_git: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_program(no_git / "project" / "git.exe")
    add_git(no_git / "project")
    add_git(no_git)
    monkeypatch.setenv("PATH", f".{os.pathsep}bin")
    assert find_bash() is None


def test_cygwin_bash_is_not_git_bash(
    no_git: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1"""
    add_program(no_git / "cygwin64" / "bin" / "bash.exe")
    git = add_program(no_git / "cygwin64" / "bin" / "git.exe")
    monkeypatch.setenv("PATH", str(git.parent))
    assert find_bash() is None


@not_on_windows
def test_folder_that_cannot_be_opened_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harnesslite.tools.process.BIN_BASH", tmp_path / "none")
    locked = tmp_path / "locked"
    locked.mkdir()
    bash = add_program(tmp_path / "tools" / "bash")
    monkeypatch.setenv("PATH", f"{locked}{os.pathsep}{bash.parent}")
    with folder_mode(locked, 0):
        assert find_bash() == bash


@not_on_windows
def test_bash_from_path_is_used_without_bin_bash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harnesslite.tools.process.BIN_BASH", tmp_path / "none")
    monkeypatch.chdir(tmp_path)
    add_program(tmp_path / "bash")
    monkeypatch.setenv("PATH", ".")
    assert find_bash() is None  # a project must not supply its own bash
    bash = add_program(tmp_path / "tools" / "bash")
    monkeypatch.setenv("PATH", str(bash.parent))
    assert find_bash() == bash

import asyncio
import os
import sys
from pathlib import Path
from typing import TextIO

import pytest
from helpers import SKIPPED_FOLDERS, add_file, call_tool, folder_mode, link, link_folder

from harnesslite.paths import PathCheck, ProjectPaths
from harnesslite.tools import build_tools
from harnesslite.types import Limits

NOTHING = "[Nothing was found.]"
NOT_TEXT = "[Files skipped because they are not UTF-8 text: 1]"
UNREADABLE = "[Files that could not be read: 1]"


def search_text(root: Path, pattern: str, **args: object) -> list[str]:
    result, notices = call_tool(root, "search_text", {"pattern": pattern, **args})
    assert not result.is_error, result.text
    assert notices == []
    return result.text.split("\n")


def search_error(root: Path, pattern: str, **args: object) -> str:
    result, _ = call_tool(root, "search_text", {"pattern": pattern, **args})
    assert result.is_error
    return result.text


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({}, ["a.py:2: say hello", "src/b.py:1: hello"]),
        ({"path": "src"}, ["src/b.py:1: hello"]),
        ({"path": "a.py"}, ["a.py:2: say hello"]),
    ],
)
def test_matches_under_the_path(
    tmp_path: Path, args: dict[str, str], expected: list[str]
) -> None:
    """C24, C32"""
    (tmp_path / "src").mkdir()
    (tmp_path / "a.py").write_text("first\nsay hello\n")
    (tmp_path / "src" / "b.py").write_text("hello\nHello\n")
    assert search_text(tmp_path, r"hel+o\b", **args) == expected


def test_no_match(tmp_path: Path) -> None:
    """C29"""
    add_file(tmp_path / "a.txt")
    assert search_text(tmp_path, "absent") == [NOTHING]


@pytest.mark.parametrize("count", [100, 101])
def test_match_limit_covers_all_files(tmp_path: Path, count: int) -> None:
    """C30"""
    (tmp_path / "a.txt").write_text("text\n" * 60)
    (tmp_path / "b.txt").write_text("text\n" * (count - 60))
    lines = search_text(tmp_path, "text")
    assert lines[99] == "b.txt:40: text"
    notes = lines[100:]
    if count == 100:
        assert notes == []
    else:
        assert len(notes) == 1
        assert "only the first 100 matches" in notes[0]
        assert "narrower" in notes[0]


def test_long_line_is_cut(tmp_path: Path) -> None:
    """C31"""
    (tmp_path / "a.txt").write_text("x" * 500 + "\n" + "x" * 501)
    assert search_text(tmp_path, "x$") == [
        "a.txt:1: " + "x" * 500,
        "a.txt:2: " + "x" * 500 + " [Line cut at 500 characters]",
    ]


@pytest.mark.parametrize("name", SKIPPED_FOLDERS)
def test_skipped_folder(tmp_path: Path, name: str) -> None:
    """C26, C27"""
    add_file(tmp_path / name / "pkg" / "a.txt")
    assert search_text(tmp_path, "text") == [NOTHING]
    inside = f"{name}/pkg"
    assert search_text(tmp_path, "text", path=inside) == [f"{inside}/a.txt:1: text"]


def test_outside_paths_are_denied(tmp_path: Path) -> None:
    """C39"""
    root = tmp_path / "project"
    root.mkdir()
    add_file(tmp_path / "other" / "a.txt")
    link_folder(root / "out", tmp_path / "other")
    for path in ("out", "../other", str(tmp_path / "other" / "a.txt")):
        assert "outside the project" in search_error(root, "text", path=path), path


def test_outside_folder_link_is_not_searched(tmp_path: Path) -> None:
    """C40"""
    root = tmp_path / "project"
    root.mkdir()
    add_file(tmp_path / "other" / "a.txt")
    link_folder(root / "out", tmp_path / "other")
    assert search_text(root, "text") == [NOTHING]


def test_link_to_a_hidden_file_is_not_searched(tmp_path: Path) -> None:
    """C47"""
    add_file(tmp_path / ".env")
    link(tmp_path / "notes.txt", tmp_path / ".env")
    assert search_text(tmp_path, "text") == [NOTHING, "[Hidden items omitted: 2]"]
    assert "blocked by policy" in search_error(tmp_path, "text", path="notes.txt")


def test_hidden_items_are_counted_but_not_named(tmp_path: Path) -> None:
    """C49"""
    add_file(tmp_path / ".env")
    add_file(tmp_path / "server.key")
    add_file(tmp_path / ".aws" / "a.txt")
    add_file(tmp_path / ".aws" / "b.txt")
    assert search_text(tmp_path, "text") == [NOTHING, "[Hidden items omitted: 3]"]


def test_ignored_items_are_hidden(tmp_path: Path) -> None:
    """C50"""
    (tmp_path / ".harnessignore").write_text("private.txt\ninternal/\n")
    add_file(tmp_path / "private.txt")
    add_file(tmp_path / "internal" / "a.txt")
    assert search_text(tmp_path, "text") == [NOTHING, "[Hidden items omitted: 2]"]
    for path in ("private.txt", "internal"):
        assert "blocked by policy" in search_error(tmp_path, "text", path=path)


def test_file_that_moves_outside_before_it_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    add_file(root / "gen" / "a.txt")
    add_file(tmp_path / "other" / "a.txt")
    check = ProjectPaths.check

    def replace_after_check(paths: ProjectPaths, raw: str) -> PathCheck:
        result = check(paths, raw)
        if Path(raw) == Path("gen/a.txt") and not (root / "old").exists():
            (root / "gen").rename(root / "old")
            link_folder(root / "gen", tmp_path / "other")
        return result

    monkeypatch.setattr(ProjectPaths, "check", replace_after_check)
    assert search_text(root, "text") == [NOTHING, UNREADABLE]


@pytest.mark.parametrize("bad", [b"\0", b"\xff"])
def test_file_that_is_not_text_is_skipped(tmp_path: Path, bad: bytes) -> None:
    """C16"""
    (tmp_path / "a.bin").write_bytes(b"text\n" * 5000 + bad)
    add_file(tmp_path / "b.txt")
    assert search_text(tmp_path, "text") == ["b.txt:1: text", NOT_TEXT]


def test_line_endings_and_byte_order_mark(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"\xef\xbb\xbfone\r\na\rb\r\ntwo\r\n")
    assert search_text(tmp_path, "^(one|two)$") == ["a.txt:1: one", "a.txt:3: two"]


def test_file_that_cannot_be_read_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_file(tmp_path / "a.txt")
    add_file(tmp_path / "locked.txt")
    path_open = Path.open

    def guarded(path: Path, encoding: str, newline: str) -> TextIO:
        if path.name == "locked.txt":
            raise PermissionError(13, "Permission denied")
        return path_open(path, encoding=encoding, newline=newline)

    monkeypatch.setattr(Path, "open", guarded)
    assert search_text(tmp_path, "text") == ["a.txt:1: text", UNREADABLE]


def test_file_in_a_folder_that_cannot_be_entered_is_counted(tmp_path: Path) -> None:
    add_file(tmp_path / "listed" / "a.txt")
    with folder_mode(tmp_path / "listed", 0o644):
        assert search_text(tmp_path, "text") == [NOTHING, UNREADABLE]


def test_start_folder_that_cannot_be_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "locked").mkdir()

    def refuse(path: Path) -> list[str]:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "listdir", refuse)
    error = search_error(tmp_path, "text", path="locked")
    assert "locked cannot be read: Permission denied" in error


def test_missing_path(tmp_path: Path) -> None:
    assert "absent does not exist" in search_error(tmp_path, "text", path="absent")


def test_named_pipe_is_not_opened(tmp_path: Path) -> None:
    # mypy understands this check, unlike a skipif mark.
    if sys.platform == "win32":
        pytest.skip("Windows has no named pipes in folders")
    os.mkfifo(tmp_path / "pipe")
    assert search_text(tmp_path, "text") == [NOTHING]
    error = search_error(tmp_path, "text", path="pipe")
    assert "pipe is not a file or a folder" in error


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("(", "unterminated"),
        ("a{99999999999999}", "too large"),
        ("[[:digit:]]", r"\d"),
        ("(?a)(?u)x", "incompatible"),
        ("[a--b]", "backslash"),
    ],
)
def test_bad_expression(tmp_path: Path, pattern: str, expected: str) -> None:
    """C28"""
    error = search_error(tmp_path, pattern)
    assert error.startswith("Error: pattern: ")
    assert expected in error


def cancel_at_first_pause(root: Path, args: dict[str, str]) -> None:
    async def cancel_early() -> None:
        tools = build_tools(ProjectPaths(root), Limits())
        tool = next(tool for tool in tools if tool.spec.name == "search_text")
        task = asyncio.ensure_future(tool.validate(args).run(None))
        await asyncio.sleep(0)
        task.cancel()
        await task

    asyncio.run(cancel_early())


def test_search_can_be_cancelled_between_files(tmp_path: Path) -> None:
    for number in range(20):
        add_file(tmp_path / f"{number}.txt")
    with pytest.raises(asyncio.CancelledError):
        cancel_at_first_pause(tmp_path, {"pattern": "absent"})


def test_slow_search_of_one_file_can_be_cancelled(tmp_path: Path) -> None:
    # Each line takes milliseconds, because the expression tries every grouping.
    (tmp_path / "a.txt").write_text(("a" * 16 + "b\n") * 1000)
    with pytest.raises(asyncio.CancelledError):
        cancel_at_first_pause(tmp_path, {"pattern": "(a+)+$", "path": "a.txt"})

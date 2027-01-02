import asyncio
import os
from pathlib import Path

import pytest
from helpers import link_folder

from harnesslite.paths import PathCheck, ProjectPaths
from harnesslite.permissions import Permissions
from harnesslite.tools import ToolError
from harnesslite.tools.search import SKIPPED_FOLDERS, ListDirectory, Walker
from harnesslite.types import Limits, ToolRequest


def list_directory(root: Path, path: str = ".", depth: int | None = None) -> list[str]:
    tool = ListDirectory(ProjectPaths(root), Limits())
    result = asyncio.run(tool.validate({"path": path, "depth": depth}).run())
    return result.text.splitlines()


def add_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("text")


def test_depth(tmp_path: Path) -> None:
    """C25"""
    add_file(tmp_path / "a" / "b" / "c.txt")
    add_file(tmp_path / "z.txt")
    assert list_directory(tmp_path) == ["a/", "z.txt", "a/b/"]
    assert list_directory(tmp_path, depth=1) == ["a/", "z.txt"]
    assert list_directory(tmp_path, depth=3) == ["a/", "z.txt", "a/b/", "a/b/c.txt"]


@pytest.mark.parametrize("path", ["a", "a/", "./a", "b/../a"])
def test_listed_paths_can_be_used_in_the_next_call(tmp_path: Path, path: str) -> None:
    add_file(tmp_path / "a" / "x.txt")
    (tmp_path / "b").mkdir()
    (line,) = list_directory(tmp_path, path)
    assert (tmp_path / line).resolve() == (tmp_path / "a" / "x.txt").resolve()


@pytest.mark.parametrize("name", sorted(SKIPPED_FOLDERS))
def test_skipped_folder(tmp_path: Path, name: str) -> None:
    """C26, C27"""
    add_file(tmp_path / name / "pkg" / "a.txt")
    add_file(tmp_path / "b.txt")
    assert list_directory(tmp_path, depth=3) == ["b.txt"]
    assert list_directory(tmp_path, name) == [f"{name}/pkg/", f"{name}/pkg/a.txt"]
    assert list_directory(tmp_path, f"{name}/pkg") == [f"{name}/pkg/a.txt"]


def test_file_named_like_a_skipped_folder_is_listed(tmp_path: Path) -> None:
    add_file(tmp_path / "venv")
    assert list_directory(tmp_path) == ["venv"]


def test_empty_folder(tmp_path: Path) -> None:
    """C29"""
    assert list_directory(tmp_path) == ["[Nothing was found.]"]


@pytest.mark.parametrize("count", [300, 301])
def test_entry_limit(tmp_path: Path, count: int) -> None:
    """C30"""
    for number in range(count):
        (tmp_path / f"{number:03}.txt").touch()
    lines = list_directory(tmp_path)
    assert lines[:300] == [f"{number:03}.txt" for number in range(300)]
    notes = lines[300:]
    if count == 300:
        assert notes == []
    else:
        assert len(notes) == 1
        assert "Truncated" in notes[0]
        assert "list a subfolder" in notes[0]


def test_hidden_items_are_counted_but_not_named(tmp_path: Path) -> None:
    """C49"""
    add_file(tmp_path / ".env")
    add_file(tmp_path / "src" / "server.key")
    add_file(tmp_path / ".aws" / "credentials")
    add_file(tmp_path / ".aws" / "config")
    assert list_directory(tmp_path) == ["src/", "[Hidden items omitted: 3]"]


def test_ignored_items_are_counted_but_not_named(tmp_path: Path) -> None:
    """C49, C50"""
    (tmp_path / ".harnessignore").write_text("private.txt\ninternal/")
    add_file(tmp_path / "private.txt")
    add_file(tmp_path / "internal" / "a.txt")
    add_file(tmp_path / "src" / "private.txt")
    assert list_directory(tmp_path) == [
        ".harnessignore",
        "src/",
        "[Hidden items omitted: 3]",
    ]


def test_only_hidden_items(tmp_path: Path) -> None:
    """C29, C49"""
    add_file(tmp_path / ".env")
    assert list_directory(tmp_path) == [
        "[Nothing was found.]",
        "[Hidden items omitted: 1]",
    ]


def test_folder_links(tmp_path: Path) -> None:
    """C40"""
    root = tmp_path / "project"
    add_file(root / "src" / "a.txt")
    add_file(root / ".aws" / "config")
    add_file(tmp_path / "other" / "private.txt")
    link_folder(root / "out", tmp_path / "other")
    link_folder(root / "cloud", root / ".aws")
    link_folder(root / "src" / "loop", root)
    assert list_directory(root, depth=9) == [
        "src/",
        "src/a.txt",
        "src/loop/",
        "[Hidden items omitted: 2]",
    ]
    assert "src/loop/src/" in list_directory(root, "src/loop", depth=1)


def test_subfolder_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_file(tmp_path / "locked" / "a.txt")
    add_file(tmp_path / "open" / "b.txt")
    listdir = os.listdir

    def guarded(path: Path) -> list[str]:
        if Path(path).name == "locked":
            raise PermissionError(13, "Permission denied")
        return listdir(path)

    monkeypatch.setattr(os, "listdir", guarded)
    assert list_directory(tmp_path) == [
        "locked/",
        "open/",
        "open/b.txt",
        "[locked/ could not be opened.]",
    ]
    with pytest.raises(ToolError, match="locked cannot be read: Permission denied"):
        list_directory(tmp_path, "locked")


def test_paths_that_lead_outside_are_denied(tmp_path: Path) -> None:
    """C39"""
    root = tmp_path / "project"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    link_folder(root / "out", other)
    permissions = Permissions(ProjectPaths(root))
    for path in ("out", "..", str(other)):
        decision = permissions.decide(ToolRequest("list_directory", path))
        assert decision.kind == "deny", path


def test_folder_replaced_by_an_outside_link_is_not_opened(tmp_path: Path) -> None:
    root = tmp_path / "project"
    (root / "gen").mkdir(parents=True)
    add_file(tmp_path / "other" / "private.txt")
    walker = Walker(ProjectPaths(root))

    async def replace_while_walking() -> list[Path]:
        seen = []
        async for entry in walker.walk(Path("."), 2):
            seen.append(entry.path)
            (root / "gen").rmdir()
            link_folder(root / "gen", tmp_path / "other")
        return seen

    assert asyncio.run(replace_while_walking()) == [Path("gen")]
    assert walker.unreadable == [Path("gen")]


def test_listing_hidden_files_can_be_cancelled(tmp_path: Path) -> None:
    for number in range(20):
        (tmp_path / f"{number}.key").touch()

    async def cancel_early() -> None:
        tool = ListDirectory(ProjectPaths(tmp_path), Limits())
        task = asyncio.ensure_future(tool.validate({"path": "."}).run())
        await asyncio.sleep(0)
        task.cancel()
        await task

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cancel_early())


def test_line_break_in_a_name_cannot_imitate_a_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Windows does not allow such names, so the folder's content is made up.
    monkeypatch.setattr(os, "listdir", lambda path: ["a\n[Truncated]"])
    assert list_directory(tmp_path) == ["'a\\n[Truncated]'"]


def test_line_break_in_an_unreadable_folder_is_escaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def listdir(path: Path) -> list[str]:
        if Path(path) == tmp_path.resolve():
            return ["a\n[Truncated]"]
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "listdir", listdir)
    monkeypatch.setattr(os.path, "isdir", lambda path: True)
    monkeypatch.setattr(ProjectPaths, "check", lambda self, raw: _ok(tmp_path, raw))
    assert list_directory(tmp_path) == [
        "'a\\n[Truncated]/'",
        "['a\\n[Truncated]/' could not be opened.]",
    ]


def _ok(root: Path, raw: str) -> PathCheck:
    return PathCheck("ok", root.resolve() / raw)


@pytest.mark.parametrize(
    ("path", "depth", "expected"),
    [
        ("missing", 1, "does not exist"),
        ("a.txt", 1, "not a folder"),
        (".", 0, "depth: "),
    ],
)
def test_errors(tmp_path: Path, path: str, depth: int, expected: str) -> None:
    add_file(tmp_path / "a.txt")
    with pytest.raises(ToolError, match=expected):
        list_directory(tmp_path, path, depth)

import asyncio
import json
import os
import unicodedata
from pathlib import Path
from typing import Literal

import pytest
from helpers import add_file, link_folder

from harnesslite.executor import Executor
from harnesslite.paths import ProjectPaths
from harnesslite.permissions import Permissions
from harnesslite.tools import build_tools
from harnesslite.tools.search import SKIPPED_FOLDERS
from harnesslite.types import Limits, ToolCall, ToolResult

NOTHING = "[Nothing was found.]"


def call_find_files(root: Path, pattern: str) -> tuple[ToolResult, list[str]]:
    """Run the tool as the model would, and return what the user is told too."""
    paths = ProjectPaths(root)
    notices: list[str] = []
    tools = build_tools(paths, Limits())
    executor = Executor(tools, Permissions(paths), notices.append)
    call = ToolCall("1", "find_files", json.dumps({"pattern": pattern}))
    return asyncio.run(executor.execute(call)), notices


def find_files(root: Path, pattern: str) -> list[str]:
    result, notices = call_find_files(root, pattern)
    assert not result.is_error, result.text
    assert notices == []
    return result.text.splitlines()


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("*.py", ["!a.py", "a.py", "src/b.py"]),
        ("docs/*.md", ["docs/x.md"]),
        ("docs/**/*.md", ["docs/x.md", "docs/old/y.md"]),
        ("[ab].py", ["a.py", "src/b.py"]),
        ("?.py", ["a.py", "src/b.py"]),
        ("!a.py", ["!a.py"]),
        ("src/b.py", ["src/b.py"]),
        ("*/*.md", ["docs/x.md"]),
        ("docs/**", ["docs/x.md", "docs/old/y.md"]),
        ("src", [NOTHING]),
        ("src/missing.py", [NOTHING]),
    ],
)
def test_patterns(tmp_path: Path, pattern: str, expected: list[str]) -> None:
    """C23, C29, C32, C94"""
    for name in ("a.py", "src/b.py", "src/C.PY", "docs/x.md", "docs/old/y.md"):
        add_file(tmp_path / name)
    add_file(tmp_path / "src" / "docs" / "z.md")
    add_file(tmp_path / "!a.py")
    (tmp_path / "pkg.py").mkdir()
    assert find_files(tmp_path, pattern) == expected


@pytest.mark.parametrize(
    ("pattern", "advice"),
    [
        ("", 'Use "**"'),
        ("  ", 'Use "**"'),
        ("/src/*.py", "from the project folder"),
        ("C:/src/*.py", "from the project folder"),
        ("C:\\src\\*.py", "from the project folder"),
        ("src\\*.py", 'Use "/"'),
        ("../*.py", "from the project folder"),
        ("src/../*.py", "from the project folder"),
        ("./*.py", "from the project folder"),
        ("[ab.py", 'write "[[]"'),
        ("src/", 'Add "*"'),
        ("***", 'Use "*" or "**"'),
    ],
)
def test_bad_pattern_is_refused_before_searching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pattern: str, advice: str
) -> None:
    """C28, C94"""

    def fail(path: Path) -> list[str]:
        raise AssertionError("a folder was opened")

    monkeypatch.setattr(os, "listdir", fail)
    result, notices = call_find_files(tmp_path, pattern)
    assert result.is_error
    assert result.text.startswith("Error: pattern: ")
    assert advice in result.text
    assert notices == []


@pytest.mark.parametrize(
    "pattern", [".aws/*", ".AWS/**/*.txt", "config/.env", "internal/*", "out/*.txt"]
)
def test_hidden_or_outside_start_is_denied(tmp_path: Path, pattern: str) -> None:
    """C39, C43, C44, C50"""
    root = tmp_path / "project"
    add_file(root / ".aws" / "a.txt")
    add_file(root / "config" / ".env")
    add_file(root / "internal" / "a.txt")
    (root / ".harnessignore").write_text("internal/")
    add_file(tmp_path / "other" / "a.txt")
    link_folder(root / "out", tmp_path / "other")
    result, notices = call_find_files(root, pattern)
    assert result.is_error
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1


@pytest.mark.parametrize("pattern", ["SRC/*.py", "SRC/a.py", "src/SUB/*.py", "src./*"])
def test_start_folder_must_be_spelled_exactly(tmp_path: Path, pattern: str) -> None:
    """C94"""
    add_file(tmp_path / "src" / "a.py")
    add_file(tmp_path / "src" / "sub" / "b.py")
    assert find_files(tmp_path, pattern) == [NOTHING]


@pytest.mark.parametrize("pattern_form", ["NFC", "NFD"])
@pytest.mark.parametrize("disk_form", ["NFC", "NFD"])
def test_accents_match_in_either_unicode_form(
    tmp_path: Path,
    pattern_form: Literal["NFC", "NFD"],
    disk_form: Literal["NFC", "NFD"],
) -> None:
    name = unicodedata.normalize(disk_form, "caf\u00e9")
    add_file(tmp_path / name / f"{name}.txt")
    pattern = unicodedata.normalize(pattern_form, "caf\u00e9/caf\u00e9.*")
    # macOS may store another form than the one written.
    (line,) = find_files(tmp_path, pattern)
    assert unicodedata.normalize("NFC", line) == "caf\u00e9/caf\u00e9.txt"


def test_literal_bracket(tmp_path: Path) -> None:
    add_file(tmp_path / "app" / "[id]" / "page.tsx")
    assert find_files(tmp_path, "app/[[]id]/*.tsx") == ["app/[id]/page.tsx"]


def test_caret_inside_brackets(tmp_path: Path) -> None:
    add_file(tmp_path / "x^.txt")
    add_file(tmp_path / "x!.txt")
    assert find_files(tmp_path, "x[[^].txt") == ["x^.txt"]


def test_link_that_leads_nowhere_is_not_a_file(tmp_path: Path) -> None:
    """C23"""
    add_file(tmp_path / "a.py")
    (tmp_path / "gone").mkdir()
    link_folder(tmp_path / "dangling.py", tmp_path / "gone")
    (tmp_path / "gone").rmdir()
    assert find_files(tmp_path, "*.py") == ["a.py"]


@pytest.mark.parametrize("name", sorted(SKIPPED_FOLDERS))
def test_skipped_folder(tmp_path: Path, name: str) -> None:
    """C26, C27"""
    add_file(tmp_path / name / "pkg" / "a.txt")
    add_file(tmp_path / "b.txt")
    inside = [f"{name}/pkg/a.txt"]
    assert find_files(tmp_path, "*.txt") == ["b.txt"]
    assert find_files(tmp_path, f"{name}/**/*.txt") == inside
    assert find_files(tmp_path, f"{name}/pkg/*.txt") == inside
    assert find_files(tmp_path, f"{name}/pkg/a.txt") == inside


def test_folder_links(tmp_path: Path) -> None:
    """C40"""
    root = tmp_path / "project"
    add_file(root / "src" / "a.txt")
    add_file(tmp_path / "other" / "private.txt")
    link_folder(root / "out", tmp_path / "other")
    link_folder(root / "src" / "loop", root)
    assert find_files(root, "*.txt") == ["src/a.txt"]
    assert find_files(root, "src/loop/src/*.txt") == ["src/loop/src/a.txt"]


@pytest.mark.parametrize("pattern", ["missing/*", "a.txt/*", "a.txt/b/*"])
def test_start_that_is_not_a_folder(tmp_path: Path, pattern: str) -> None:
    """C29"""
    add_file(tmp_path / "a.txt")
    assert find_files(tmp_path, pattern) == [NOTHING]


def test_folders_that_cannot_be_opened(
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
    assert find_files(tmp_path, "*.txt") == [
        "open/b.txt",
        "[locked/ could not be opened.]",
    ]
    result, _ = call_find_files(tmp_path, "locked/*.txt")
    assert result.is_error
    assert "locked cannot be read: Permission denied" in result.text


@pytest.mark.parametrize(
    ("count", "last_note"),
    [
        (10, "[d9/ could not be opened.]"),
        (12, "[Other folders that could not be opened: 2]"),
    ],
)
def test_notes_about_unreadable_folders_are_limited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int, last_note: str
) -> None:
    add_file(tmp_path / "a.py")
    for number in range(count):
        (tmp_path / f"d{number:x}").mkdir()
    listdir = os.listdir

    def guarded(path: Path) -> list[str]:
        if Path(path).parent == tmp_path.resolve():
            raise PermissionError(13, "Permission denied")
        return listdir(path)

    monkeypatch.setattr(os, "listdir", guarded)
    lines = find_files(tmp_path, "*.py")
    named = [f"[d{number}/ could not be opened.]" for number in range(10)]
    assert lines[:11] == ["a.py", *named]
    assert len(lines) == min(count, 11) + 1
    assert lines[-1] == last_note


@pytest.mark.parametrize("count", [200, 201])
def test_result_limit(tmp_path: Path, count: int) -> None:
    """C30"""
    for number in range(count):
        (tmp_path / f"{number:03}.txt").touch()
    lines = find_files(tmp_path, "*.txt")
    assert lines[:200] == [f"{number:03}.txt" for number in range(200)]
    notes = lines[200:]
    if count == 200:
        assert notes == []
    else:
        assert len(notes) == 1
        assert "Truncated" in notes[0]
        assert "narrower pattern" in notes[0]


def test_hidden_items_are_counted_but_not_named(tmp_path: Path) -> None:
    """C49, C50"""
    (tmp_path / ".harnessignore").write_text("private.txt\ninternal/")
    add_file(tmp_path / ".env")
    add_file(tmp_path / "private.txt")
    add_file(tmp_path / "internal" / "a.txt")
    add_file(tmp_path / "internal" / "b.txt")
    add_file(tmp_path / "src" / "c.txt")
    omitted = "[Hidden items omitted: 3]"
    assert find_files(tmp_path, "*.txt") == ["src/c.txt", omitted]
    assert find_files(tmp_path, ".env") == [NOTHING, omitted]


def test_only_the_covered_area_is_searched(tmp_path: Path) -> None:
    """C49"""
    add_file(tmp_path / ".env")
    add_file(tmp_path / "docs" / "a.md")
    add_file(tmp_path / "docs" / "old" / "server.key")
    assert find_files(tmp_path, "docs/*.md") == ["docs/a.md"]


def test_search_without_matches_can_be_cancelled(tmp_path: Path) -> None:
    for number in range(20):
        (tmp_path / f"{number}.txt").touch()

    async def cancel_early() -> None:
        tools = build_tools(ProjectPaths(tmp_path), Limits())
        tool = next(tool for tool in tools if tool.spec.name == "find_files")
        task = asyncio.ensure_future(tool.validate({"pattern": "*.py"}).run())
        await asyncio.sleep(0)
        task.cancel()
        await task

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cancel_early())

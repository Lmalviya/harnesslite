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
COMPOSED = "caf\u00e9"  # the accent is part of the letter
DECOMPOSED = "cafe\u0301"  # the accent is a character of its own


def call_find_files(root: Path, pattern: str) -> tuple[ToolResult, list[str]]:
    """Run the tool as the model would, and return what the user is told too."""
    paths = ProjectPaths(root)
    notices: list[str] = []
    tools = build_tools(paths, Limits())
    executor = Executor(tools, Permissions(paths), notices.append)
    call = ToolCall("1", "find_files", json.dumps({"pattern": pattern}))
    return asyncio.run(executor.execute(call)), notices


def refuse_listing(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Make folders with these names refuse to be listed."""
    listdir = os.listdir

    def guarded(path: Path) -> list[str]:
        if Path(path).name in names:
            raise PermissionError(13, "Permission denied")
        return listdir(path)

    monkeypatch.setattr(os, "listdir", guarded)


def skip_if_accents_collide(folder: Path) -> None:
    (folder / COMPOSED).mkdir()
    is_same_name = (folder / DECOMPOSED).exists()
    (folder / COMPOSED).rmdir()
    if is_same_name:
        pytest.skip("this file system treats both forms as one name")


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
        ("src//*.py", 'Use a single "/"'),
        ("[[:digit:]].txt", 'such as "[0-9]"'),
        ("[A-z].py", 'such as "[A-Za-z]"'),
        ("[z-a].py", 'such as "[A-Za-z]"'),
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


def test_folders_that_differ_only_in_accent_form_are_all_searched(
    tmp_path: Path,
) -> None:
    """C23"""
    skip_if_accents_collide(tmp_path)
    add_file(tmp_path / COMPOSED / "a.txt")
    add_file(tmp_path / DECOMPOSED / "b.txt")
    expected = [f"{DECOMPOSED}/b.txt", f"{COMPOSED}/a.txt"]
    assert find_files(tmp_path, f"{COMPOSED}/*.txt") == expected
    assert find_files(tmp_path, f"{DECOMPOSED}/*.txt") == expected


def test_result_limit_covers_all_start_folders(tmp_path: Path) -> None:
    """C30"""
    skip_if_accents_collide(tmp_path)
    for number in range(101):
        add_file(tmp_path / COMPOSED / f"{number}.txt")
        add_file(tmp_path / DECOMPOSED / f"{number}.txt")
    lines = find_files(tmp_path, f"{COMPOSED}/*.txt")
    assert len(lines) == 201
    assert "Truncated" in lines[200]


def test_hidden_items_in_all_start_folders_are_counted(tmp_path: Path) -> None:
    """C49"""
    skip_if_accents_collide(tmp_path)
    add_file(tmp_path / COMPOSED / ".env")
    add_file(tmp_path / DECOMPOSED / ".env")
    lines = find_files(tmp_path, f"{COMPOSED}/*")
    assert lines == [NOTHING, "[Hidden items omitted: 2]"]


@pytest.mark.parametrize("target", ["../other", ".aws"])
@pytest.mark.parametrize("rest", ["*", "sub/*", "sub/a.txt"])
@pytest.mark.parametrize("link", [COMPOSED, DECOMPOSED])
def test_blocked_link_in_another_accent_form_is_denied(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    rest: str,
    link: str,
) -> None:
    """C39, C43"""
    root = tmp_path / "project"
    root.mkdir()
    blocked = (root / target).resolve()
    add_file(blocked / "sub" / "a.txt")
    link_folder(root / link, blocked)
    listdir = os.listdir

    def guarded(path: Path) -> list[str]:
        # Not an OSError, because the code would take that for a locked folder.
        assert not Path(path).is_relative_to(blocked), "a blocked folder was listed"
        return listdir(path)

    monkeypatch.setattr(os, "listdir", guarded)
    written = DECOMPOSED if link == COMPOSED else COMPOSED
    result, notices = call_find_files(root, f"{written}/{rest}")
    assert result.is_error
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1


def test_one_blocked_spelling_denies_the_call(tmp_path: Path) -> None:
    """C39"""
    root = tmp_path / "project"
    root.mkdir()
    skip_if_accents_collide(root)
    add_file(root / COMPOSED / "a.txt")
    add_file(tmp_path / "other" / "b.txt")
    link_folder(root / DECOMPOSED, tmp_path / "other")
    result, notices = call_find_files(root, f"{COMPOSED}/*.txt")
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1
    assert find_files(root, "caf?/*.txt") == [f"{COMPOSED}/a.txt"]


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
    refuse_listing(monkeypatch, "locked")
    assert find_files(tmp_path, "*.txt") == [
        "open/b.txt",
        "[locked/ could not be opened.]",
    ]
    result, _ = call_find_files(tmp_path, "locked/*.txt")
    assert result.is_error
    assert "locked cannot be read: Permission denied" in result.text


@pytest.mark.parametrize("name", ["sub", COMPOSED, DECOMPOSED])
def test_folder_inside_one_that_cannot_be_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """C23"""
    add_file(tmp_path / "locked" / name / "a.txt")
    refuse_listing(monkeypatch, "locked")
    (line,) = find_files(tmp_path, f"locked/{name}/*.txt")
    composed = unicodedata.normalize("NFC", f"locked/{name}/a.txt")
    assert unicodedata.normalize("NFC", line) == composed
    assert find_files(tmp_path, "locked/missing/*.txt") == [NOTHING]


def test_blocked_link_inside_a_folder_that_cannot_be_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C39"""
    root = tmp_path / "project"
    (root / "locked").mkdir(parents=True)
    add_file(tmp_path / "other" / "a.txt")
    link_folder(root / "locked" / DECOMPOSED, tmp_path / "other")
    refuse_listing(monkeypatch, "locked")
    result, notices = call_find_files(root, f"locked/{COMPOSED}/*.txt")
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1


def test_error_names_the_folder_that_cannot_be_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_file(tmp_path / "locked" / "sub" / "a.txt")
    refuse_listing(monkeypatch, "locked", "sub")
    result, _ = call_find_files(tmp_path, "locked/sub/*.txt")
    assert result.is_error
    assert "locked/sub cannot be read: Permission denied" in result.text


def test_error_names_the_folder_that_cannot_be_entered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lstat = Path.lstat

    def guarded(path: Path) -> os.stat_result:
        if path.name == "sub":
            raise PermissionError(13, "Permission denied")
        return lstat(path)

    add_file(tmp_path / "locked" / "sub" / "a.txt")
    refuse_listing(monkeypatch, "locked")
    monkeypatch.setattr(Path, "lstat", guarded)
    result, notices = call_find_files(tmp_path, "locked/sub/*.txt")
    assert result.is_error
    assert "locked cannot be read" in result.text
    assert notices == []


def test_one_unreadable_spelling_fails_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skip_if_accents_collide(tmp_path)
    add_file(tmp_path / COMPOSED / "a.txt")
    add_file(tmp_path / DECOMPOSED / "b.txt")
    refuse_listing(monkeypatch, COMPOSED)
    result, _ = call_find_files(tmp_path, f"{DECOMPOSED}/*.txt")
    assert result.is_error
    assert f"{COMPOSED} cannot be read" in result.text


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

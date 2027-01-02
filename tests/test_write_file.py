import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import (
    HIDDEN_FILES,
    HIDDEN_FOLDERS,
    add_file,
    call_tool,
    folder_mode,
    link_folder,
    no_prompt,
)

from harnesslite.types import Preview, ToolResult

if sys.platform != "win32":
    import resource


def write(
    root: Path,
    path: str,
    content: str = "new",
    answer: Callable[[Preview], bool] = lambda preview: True,
) -> ToolResult:
    args: dict[str, object] = {"path": path, "content": content}
    return call_tool(root, "write_file", args, answer)[0]


def assert_blocked(root: Path, path: str) -> None:
    before = sorted(root.rglob("*"))
    args: dict[str, object] = {"path": path, "content": "new"}
    result, notices = call_tool(root, "write_file", args, no_prompt)
    assert result.is_error
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1
    assert sorted(root.rglob("*")) == before


def test_creates_missing_folders(tmp_path: Path) -> None:
    """C22"""
    result = write(tmp_path, "src/new/a.txt", "é\r\nb\n")
    assert result == ToolResult("Created src/new/a.txt.")
    content = (tmp_path / "src/new/a.txt").read_bytes()
    assert content == "é\r\nb\n".encode()


@pytest.mark.parametrize("name", HIDDEN_FILES)
def test_hidden_file_is_blocked(tmp_path: Path, name: str) -> None:
    """C43"""
    assert_blocked(tmp_path, name)
    assert_blocked(tmp_path, name.upper())


@pytest.mark.parametrize("name", HIDDEN_FOLDERS)
def test_file_in_a_hidden_folder_is_blocked(tmp_path: Path, name: str) -> None:
    """C44"""
    assert_blocked(tmp_path, name)
    assert_blocked(tmp_path, f"{name}/sub/a.txt")


def test_outside_is_blocked(tmp_path: Path) -> None:
    """C39"""
    root, other = tmp_path / "project", tmp_path / "other"
    root.mkdir()
    other.mkdir()
    link_folder(root / "out", other)
    for path in (str(other / "a.txt"), "../other/a.txt", "out/a.txt"):
        assert_blocked(root, path)
    assert not list(other.iterdir())


@pytest.mark.parametrize("path", [".harnessignore", ".HARNESSIGNORE"])
def test_ignore_file_is_not_changed(tmp_path: Path, path: str) -> None:
    """C52"""
    (tmp_path / ".harnessignore").write_text("private.txt")
    assert_blocked(tmp_path, path)
    assert (tmp_path / ".harnessignore").read_text() == "private.txt"


@pytest.mark.parametrize("path", [".harnessignore", ".harnessignore/a.txt"])
def test_ignore_file_is_not_created(tmp_path: Path, path: str) -> None:
    """C52"""
    assert_blocked(tmp_path, path)


@pytest.mark.parametrize("path", ["a.txt", "src"])
def test_existing_path_is_refused_without_a_prompt(tmp_path: Path, path: str) -> None:
    add_file(tmp_path / "a.txt")
    (tmp_path / "src").mkdir()
    result = write(tmp_path, path, answer=no_prompt)
    assert result.is_error
    assert f"{path} already exists" in result.text
    assert (tmp_path / "a.txt").read_text() == "text"


def test_file_created_during_the_prompt_is_kept(tmp_path: Path) -> None:
    """C42"""

    def create_then_approve(preview: Preview) -> bool:
        (tmp_path / "a.txt").write_text("mine")
        return True

    result = write(tmp_path, "a.txt", answer=create_then_approve)
    assert result.is_error
    assert "Read it" in result.text
    assert (tmp_path / "a.txt").read_text() == "mine"


@pytest.mark.parametrize("target", ["other", "project/.aws", "project/docs"])
def test_folder_that_becomes_a_link_during_the_prompt(
    tmp_path: Path, target: str
) -> None:
    """C39, C44"""
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (tmp_path / target).mkdir()

    def link_then_approve(preview: Preview) -> bool:
        (root / "src").rmdir()
        link_folder(root / "src", tmp_path / target)
        return True

    result = write(root, "src/a.txt", answer=link_then_approve)
    assert result.is_error
    assert "The path changed" in result.text
    assert not list((tmp_path / target).iterdir())


def test_preview_says_where_a_link_leads(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    link_folder(tmp_path / "alias", tmp_path / "real")
    previews: list[Preview] = []

    def approve(preview: Preview) -> bool:
        previews.append(preview)
        return True

    write(tmp_path, "alias/a.txt", answer=approve)
    assert (tmp_path / "real/a.txt").exists()
    assert "'alias/a.txt' leads to 'real/a.txt'" in previews[0].text


def test_ordinary_path_has_no_note_about_links(tmp_path: Path) -> None:
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    write(tmp_path, str(Path("src/a.txt")), answer=reject)
    assert "leads to" not in previews[0].text


@pytest.mark.parametrize("path", ["new/", f"new{os.sep}", "new/.", "new/sub/..", ""])
def test_path_that_names_a_folder_is_refused(tmp_path: Path, path: str) -> None:
    result = write(tmp_path, path, answer=no_prompt)
    assert result.is_error
    assert "path: must end with a file name" in result.text
    assert not list(tmp_path.iterdir())


def test_parent_that_is_a_file(tmp_path: Path) -> None:
    add_file(tmp_path / "a.txt")
    result = write(tmp_path, "a.txt/b.txt")
    assert result.is_error
    assert "a.txt/b.txt cannot be created: " in result.text
    assert (tmp_path / "a.txt").read_text() == "text"


@pytest.mark.parametrize("path", ["locked/a.txt", "locked/new/a.txt"])
def test_locked_folder(tmp_path: Path, path: str) -> None:
    (tmp_path / "locked").mkdir()
    with folder_mode(tmp_path / "locked", 0o555):
        result = write(tmp_path, path)
    assert result.is_error
    assert f"{path} cannot be created: Permission denied" in result.text


def test_partly_written_file_is_removed(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("Windows has no file size limit")
    else:
        limits = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (10, limits[1]))
        try:
            result = write(tmp_path, "a.txt", "x" * 100)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        assert result.is_error
        assert "a.txt cannot be written: " in result.text
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("path", "content", "argument"),
    [("\ud83d.txt", "new", "path"), ("a.txt", "\ud83d", "content")],
)
def test_broken_unicode_is_refused(
    tmp_path: Path, path: str, content: str, argument: str
) -> None:
    result = write(tmp_path, path, content, no_prompt)
    assert result.is_error
    assert f"{argument}: " in result.text
    assert "broken Unicode" in result.text
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("content", "shown"),
    [
        ("one\ntwo\n", "+one\n+two\n"),
        ("one\n\ntwo", "+one\n+\n+two"),
        ("", "The new file is empty.\n"),
    ],
)
def test_preview_shows_the_whole_content(
    tmp_path: Path, content: str, shown: str
) -> None:
    """C22"""
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    write(tmp_path, "a.txt", content, reject)
    assert "'a.txt'" in previews[0].text
    assert previews[0].text.endswith(shown)

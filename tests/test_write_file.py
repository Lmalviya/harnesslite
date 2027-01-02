import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from helpers import (
    HIDDEN_FILES,
    HIDDEN_FOLDERS,
    add_file,
    call_tool,
    folder_mode,
    link,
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


@contextmanager
def file_size_limit(size: int) -> Iterator[None]:
    """Make writing fail partway, as on a full disk."""
    if sys.platform == "win32":
        pytest.skip("Windows has no file size limit")
    else:
        limits = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, limits[1]))
        try:
            yield
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, limits)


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


def test_folder_is_refused_without_a_prompt(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    result = write(tmp_path, "src", answer=no_prompt)
    assert result == ToolResult("Error: src is not a file.", is_error=True)


def test_replaces_a_file_after_approval(tmp_path: Path) -> None:
    """C33"""
    file = tmp_path / "a.txt"
    file.write_bytes(b"one\ntwo\n")

    def check_then_approve(preview: Preview) -> bool:
        assert preview.text.endswith(" one\n-two\n+three\n")
        assert file.read_bytes() == b"one\ntwo\n"
        return True

    result = write(tmp_path, "a.txt", "one\nthree\n", check_then_approve)
    assert result == ToolResult("Replaced a.txt.")
    assert file.read_bytes() == b"one\nthree\n"
    assert list(tmp_path.iterdir()) == [file]


def test_rejected_replacement_changes_nothing(tmp_path: Path) -> None:
    """C35"""
    add_file(tmp_path / "a.txt")
    result = write(tmp_path, "a.txt", answer=lambda preview: False)
    assert "The user rejected this" in result.text
    assert (tmp_path / "a.txt").read_text() == "text"


@pytest.mark.parametrize(
    ("before", "content", "after"),
    [
        (b"a\r\nb\r\n", "c\nd\r\n", b"c\r\nd\r\n"),
        (b"a\nb\n", "c\r\nd\n", b"c\nd\n"),
        (b"a\r\nb\r\nc\n", "d\n", b"d\r\n"),
        (b"a\r\nb\n", "c\r\n", b"c\n"),
        (b"a", "c\r\nd\n", b"c\r\nd\n"),
    ],
    ids=["windows", "unix", "mostly windows", "tie", "no line breaks"],
)
def test_line_endings_are_kept(
    tmp_path: Path, before: bytes, content: str, after: bytes
) -> None:
    """C21"""
    (tmp_path / "a.txt").write_bytes(before)
    write(tmp_path, "a.txt", content)
    assert (tmp_path / "a.txt").read_bytes() == after


def test_file_changed_during_the_prompt_is_kept(tmp_path: Path) -> None:
    """C42"""
    add_file(tmp_path / "a.txt")

    def change_then_approve(preview: Preview) -> bool:
        (tmp_path / "a.txt").write_text("mine")
        return True

    result = write(tmp_path, "a.txt", answer=change_then_approve)
    assert result.is_error
    assert "Read it again" in result.text
    assert (tmp_path / "a.txt").read_text() == "mine"


def test_file_deleted_during_the_prompt_stays_deleted(tmp_path: Path) -> None:
    """C42"""
    add_file(tmp_path / "a.txt")

    def delete_then_approve(preview: Preview) -> bool:
        (tmp_path / "a.txt").unlink()
        return True

    result = write(tmp_path, "a.txt", answer=delete_then_approve)
    assert result.is_error
    assert "Read it again" in result.text
    assert not list(tmp_path.iterdir())


def test_same_content_is_refused_without_a_prompt(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\r\n")
    result = write(tmp_path, "a.txt", "one\n", no_prompt)
    assert result.is_error
    assert "a.txt already has this content" in result.text


@pytest.mark.parametrize("before", [b"a\0b", b"caf\xe9"], ids=["binary", "latin-1"])
def test_file_that_is_not_text_is_refused_without_a_prompt(
    tmp_path: Path, before: bytes
) -> None:
    (tmp_path / "a.txt").write_bytes(before)
    result = write(tmp_path, "a.txt", answer=no_prompt)
    assert result.is_error
    assert "a.txt is not a UTF-8 text file" in result.text
    assert (tmp_path / "a.txt").read_bytes() == before


def test_read_only_file_is_refused_without_a_prompt(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    add_file(file)
    file.chmod(0o444)
    if os.access(file, os.W_OK):
        pytest.skip("root may write every file")
    result = write(tmp_path, "a.txt", answer=no_prompt)
    file.chmod(0o644)  # Windows cannot delete a read-only file
    assert result.is_error
    assert "a.txt is read-only" in result.text
    assert file.read_text() == "text"


def test_missing_last_line_break_is_shown(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one")
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    write(tmp_path, "a.txt", "two", reject)
    shown = "-one [no line break at end]\n+two [no line break at end]\n"
    assert previews[0].text.endswith(shown)


@pytest.mark.parametrize(
    ("before", "content", "notes"),
    [
        (b"a\r\nb\n", "a\nc\n", "Line endings also change.\n"),
        (b"\xef\xbb\xbfa\n", "a\n", "The invisible byte order mark also changes.\n"),
        (b"a\n", "\ufeffa\n", "The invisible byte order mark also changes.\n"),
        (b"a\r\nb\r\n", "a\nc\n", ""),
    ],
    ids=["mixed line endings", "mark removed", "mark added", "nothing invisible"],
)
def test_preview_mentions_invisible_changes(
    tmp_path: Path, before: bytes, content: str, notes: str
) -> None:
    """C33"""
    (tmp_path / "a.txt").write_bytes(before)
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    write(tmp_path, "a.txt", content, reject)
    assert previews[0].text.startswith(f"{notes}--- 'a.txt'\n")


def test_link_stays_when_its_target_is_replaced(tmp_path: Path) -> None:
    add_file(tmp_path / "real.txt")
    link(tmp_path / "alias.txt", tmp_path / "real.txt")
    write(tmp_path, "alias.txt")
    assert (tmp_path / "alias.txt").is_symlink()
    assert (tmp_path / "real.txt").read_text() == "new"


def test_script_stays_executable(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("Windows files have no executable mode")
    add_file(tmp_path / "run.sh")
    (tmp_path / "run.sh").chmod(0o754)
    write(tmp_path, "run.sh")
    assert (tmp_path / "run.sh").stat().st_mode & 0o777 == 0o754


def test_full_disk_keeps_the_old_file(tmp_path: Path) -> None:
    add_file(tmp_path / "a.txt")
    with file_size_limit(10):
        result = write(tmp_path, "a.txt", "x" * 100)
    assert result.is_error
    assert "a.txt cannot be replaced: " in result.text
    assert (tmp_path / "a.txt").read_text() == "text"
    assert list(tmp_path.iterdir()) == [tmp_path / "a.txt"]


def test_file_in_use_is_kept(tmp_path: Path) -> None:
    if sys.platform != "win32":
        pytest.skip("only Windows refuses to replace an open file")
    add_file(tmp_path / "a.txt")
    with (tmp_path / "a.txt").open("rb"):
        result = write(tmp_path, "a.txt")
    assert result.is_error
    assert "a.txt cannot be replaced: " in result.text
    assert (tmp_path / "a.txt").read_text() == "text"
    assert list(tmp_path.iterdir()) == [tmp_path / "a.txt"]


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
    with file_size_limit(10):
        result = write(tmp_path, "a.txt", "x" * 100)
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

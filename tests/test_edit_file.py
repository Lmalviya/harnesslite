import os
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import (
    HIDDEN_FILES,
    HIDDEN_FOLDERS,
    add_file,
    call_tool,
    link,
    link_folder,
    no_prompt,
)

from harnesslite.types import Preview, ToolResult


def edit(
    root: Path,
    old_text: str,
    new_text: str,
    answer: Callable[[Preview], bool] = lambda preview: True,
    path: str = "a.txt",
) -> ToolResult:
    args: dict[str, object] = {
        "path": path,
        "old_text": old_text,
        "new_text": new_text,
    }
    return call_tool(root, "edit_file", args, answer)[0]


def preview_text(root: Path, old_text: str, new_text: str, path: str = "a.txt") -> str:
    """Return what the user sees, and reject the edit."""
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    edit(root, old_text, new_text, reject, path)
    return previews[0].text


def assert_blocked(root: Path, path: str) -> None:
    args: dict[str, object] = {"path": path, "old_text": "text", "new_text": "new"}
    result, notices = call_tool(root, "edit_file", args, no_prompt)
    assert result.is_error
    assert result.text.startswith("blocked by policy")
    assert len(notices) == 1


def test_only_the_matched_text_is_replaced(tmp_path: Path) -> None:
    """C17, C33"""
    file = tmp_path / "a.txt"
    file.write_bytes(b"\xef\xbb\xbfone\r\ntwo = 1\nthree")

    def check_then_approve(preview: Preview) -> bool:
        assert preview.text.startswith("--- 'a.txt'\n+++ 'a.txt'\n")
        assert "-two = 1\n+two = 2\n" in preview.text
        assert file.read_bytes() == b"\xef\xbb\xbfone\r\ntwo = 1\nthree"
        return True

    result = edit(tmp_path, "two = 1", "two = 2", check_then_approve)
    assert result == ToolResult("Edited a.txt.")
    assert file.read_bytes() == b"\xef\xbb\xbfone\r\ntwo = 2\nthree"


@pytest.mark.parametrize(
    ("before", "old_text"),
    [(b"one\n", "two"), (b"one\n", "One"), (b"a.c\n", "a.*"), (b"a\r\n", "a\r")],
    ids=["missing", "other case", "not a pattern", "half a line ending"],
)
def test_text_that_is_not_found(tmp_path: Path, before: bytes, old_text: str) -> None:
    """C18"""
    (tmp_path / "a.txt").write_bytes(before)
    result = edit(tmp_path, old_text, "new", no_prompt)
    assert result.is_error
    assert "old_text was not found in a.txt" in result.text
    assert (tmp_path / "a.txt").read_bytes() == before


@pytest.mark.parametrize(
    ("before", "old_text"),
    [(b"one\none\n", "one"), (b"aaa", "aa"), (b"a\r\nb\na\n", "a\n")],
    ids=["twice", "overlapping", "different line endings"],
)
def test_text_found_more_than_once(
    tmp_path: Path, before: bytes, old_text: str
) -> None:
    """C19"""
    (tmp_path / "a.txt").write_bytes(before)
    result = edit(tmp_path, old_text, "new", no_prompt)
    assert result.is_error
    assert "old_text matches more than one place in a.txt" in result.text
    assert (tmp_path / "a.txt").read_bytes() == before


@pytest.mark.parametrize(
    ("before", "old_text", "new_text", "after"),
    [
        (b"a\r\nb\r\nc\r\n", "a\nb\n", "x\ny\n", b"x\r\ny\r\nc\r\n"),
        (b"a\nb\nc\n", "a\r\nb\r\n", "x\r\ny\r\n", b"x\ny\nc\n"),
        (b"a\r\nb\r\nc\n", "c", "x\ny", b"a\r\nb\r\nx\r\ny\n"),
        (b"a\r\nb\r\n", "\nb", "\nc", b"a\r\nc\r\n"),
    ],
    ids=["windows", "unix", "mixed", "starts with a line break"],
)
def test_line_endings_are_kept(
    tmp_path: Path, before: bytes, old_text: str, new_text: str, after: bytes
) -> None:
    """C20"""
    (tmp_path / "a.txt").write_bytes(before)
    edit(tmp_path, old_text, new_text)
    assert (tmp_path / "a.txt").read_bytes() == after


def test_empty_new_text_deletes_the_old_text(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\ntwo\n")
    edit(tmp_path, "one\n", "")
    assert (tmp_path / "a.txt").read_bytes() == b"two\n"


@pytest.mark.parametrize("approved", [True, False])
def test_edit_in_three_places_is_one_question(tmp_path: Path, approved: bool) -> None:
    """C34, C35"""
    before, after = "a\n1\nb\n2\nc\n", "x\n1\ny\n2\nz\n"
    (tmp_path / "a.txt").write_bytes(before.encode())
    previews: list[Preview] = []

    def answer(preview: Preview) -> bool:
        previews.append(preview)
        return approved

    result = edit(tmp_path, before, after, answer)
    assert len(previews) == 1
    assert ("The user rejected this" in result.text) != approved
    expected = after if approved else before
    assert (tmp_path / "a.txt").read_bytes() == expected.encode()


@pytest.mark.parametrize(
    ("old_text", "new_text", "message"),
    [
        ("", "new", "old_text: "),
        ("text", "text", "new_text: must differ"),
        ("a\n", "a\r\n", "new_text: must differ"),
        ("\ud83d", "new", "old_text: "),
        ("text", "\ud83d", "new_text: "),
    ],
    ids=["empty", "same", "only line endings", "broken old text", "broken new text"],
)
def test_bad_text_is_refused(
    tmp_path: Path, old_text: str, new_text: str, message: str
) -> None:
    add_file(tmp_path / "a.txt")
    result = edit(tmp_path, old_text, new_text, no_prompt)
    assert result.is_error
    assert message in result.text


def test_broken_path_is_refused(tmp_path: Path) -> None:
    result = edit(tmp_path, "text", "new", no_prompt, "\ud83d.txt")
    assert "path: " in result.text
    assert "broken Unicode" in result.text


def test_missing_file_is_not_created(tmp_path: Path) -> None:
    result = edit(tmp_path, "text", "new", no_prompt)
    assert result.is_error
    assert "a.txt does not exist" in result.text
    assert not list(tmp_path.iterdir())


def test_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    result = edit(tmp_path, "text", "new", no_prompt, "src")
    assert result == ToolResult("Error: src is not a file.", is_error=True)


@pytest.mark.parametrize("before", [b"text\0", b"text \xe9"], ids=["binary", "latin-1"])
def test_file_that_is_not_text_is_refused(tmp_path: Path, before: bytes) -> None:
    """C16"""
    (tmp_path / "a.txt").write_bytes(before)
    result = edit(tmp_path, "text", "new", no_prompt)
    assert result.is_error
    assert "a.txt is not a UTF-8 text file" in result.text
    assert (tmp_path / "a.txt").read_bytes() == before


def test_read_only_file_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    add_file(file)
    file.chmod(0o444)
    if os.access(file, os.W_OK):
        pytest.skip("root may write every file")
    result = edit(tmp_path, "text", "new", no_prompt)
    file.chmod(0o644)  # Windows cannot delete a read-only file
    assert "a.txt is read-only" in result.text
    assert file.read_text() == "text"


@pytest.mark.parametrize("name", HIDDEN_FILES)
def test_hidden_file_is_blocked(tmp_path: Path, name: str) -> None:
    """C43"""
    add_file(tmp_path / name)
    assert_blocked(tmp_path, name)
    assert_blocked(tmp_path, name.upper())
    assert (tmp_path / name).read_text() == "text"


@pytest.mark.parametrize("name", HIDDEN_FOLDERS)
def test_file_in_a_hidden_folder_is_blocked(tmp_path: Path, name: str) -> None:
    """C44"""
    file = tmp_path / name / "sub/a.txt"
    add_file(file)
    assert_blocked(tmp_path, name)
    assert_blocked(tmp_path, f"{name}/sub/a.txt")
    assert file.read_text() == "text"


def test_outside_is_blocked(tmp_path: Path) -> None:
    """C39"""
    root, other = tmp_path / "project", tmp_path / "other"
    root.mkdir()
    add_file(other / "a.txt")
    link_folder(root / "out", other)
    for path in (str(other / "a.txt"), "../other/a.txt", "out/a.txt"):
        assert_blocked(root, path)
    assert (other / "a.txt").read_text() == "text"


def test_ignore_file_is_not_changed(tmp_path: Path) -> None:
    """C52"""
    (tmp_path / ".harnessignore").write_text("text")
    assert_blocked(tmp_path, ".harnessignore")
    assert (tmp_path / ".harnessignore").read_text() == "text"


def test_file_changed_during_the_prompt_is_kept(tmp_path: Path) -> None:
    """C42"""
    add_file(tmp_path / "a.txt")

    def change_then_approve(preview: Preview) -> bool:
        (tmp_path / "a.txt").write_text("my text")
        return True

    result = edit(tmp_path, "text", "new", change_then_approve)
    assert "Read it again" in result.text
    assert (tmp_path / "a.txt").read_text() == "my text"


def test_file_deleted_during_the_prompt_stays_deleted(tmp_path: Path) -> None:
    """C42"""
    add_file(tmp_path / "a.txt")

    def delete_then_approve(preview: Preview) -> bool:
        (tmp_path / "a.txt").unlink()
        return True

    result = edit(tmp_path, "text", "new", delete_then_approve)
    assert "Read it again" in result.text
    assert not list(tmp_path.iterdir())


def test_folder_that_becomes_a_link_during_the_prompt(tmp_path: Path) -> None:
    """C39"""
    root, other = tmp_path / "project", tmp_path / "other"
    add_file(root / "src/a.txt")
    add_file(other / "a.txt")

    def link_then_approve(preview: Preview) -> bool:
        (root / "src").rename(root / "moved")
        link_folder(root / "src", other)
        return True

    result = edit(root, "text", "new", link_then_approve, "src/a.txt")
    assert "The path changed" in result.text
    assert (other / "a.txt").read_text() == "text"


def test_link_is_named_in_the_preview(tmp_path: Path) -> None:
    add_file(tmp_path / "real/a.txt")
    link_folder(tmp_path / "alias", tmp_path / "real")
    text = preview_text(tmp_path, "text", "new", "alias/a.txt")
    assert text.startswith("'alias/a.txt' leads to 'real/a.txt'\n")


def test_link_stays_when_its_target_is_edited(tmp_path: Path) -> None:
    add_file(tmp_path / "real.txt")
    link(tmp_path / "alias.txt", tmp_path / "real.txt")
    edit(tmp_path, "text", "new", path="alias.txt")
    assert (tmp_path / "alias.txt").is_symlink()
    assert (tmp_path / "real.txt").read_text() == "new"

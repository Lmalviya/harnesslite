"""The diff that the user approves, which write_file and edit_file share."""

from pathlib import Path

import pytest
from helpers import call_tool

from harnesslite.report import make_exact
from harnesslite.types import Preview

ROWS = "0,0,0\n" * 150


def shown_diff(root: Path, tool: str, before: str, old: str, new: str) -> list[str]:
    """Return the lines the user sees when a tool replaces old with new."""
    (root / "a.txt").write_bytes(before.encode())
    previews: list[Preview] = []

    def reject(preview: Preview) -> bool:
        previews.append(preview)
        return False

    args: dict[str, object] = {"path": "a.txt", "old_text": old, "new_text": new}
    if tool == "write_file":
        args = {"path": "a.txt", "content": before.replace(old, new)}
    call_tool(root, tool, args, reject)
    return make_exact(previews[0].text).splitlines()


@pytest.mark.parametrize("tool", ["edit_file", "write_file"])
@pytest.mark.parametrize(
    ("before", "old", "new"),
    [
        ("a\r\nb\nc\n", "\nb", ""),
        ("a\nb\r\nc\n", "\r\nb", ""),
        ("a\r\nb\nc\r\nd\ne\n", "c", "x"),
        ("a\rX\nb\n", "X", ""),
        ("\ufeffa\n", "\ufeffa", "a"),
        ("token\n", "token", "to\u200bken"),
        ("a b\n", "a b", "a\u00a0b"),
        (ROWS + "1,0,0\n" + ROWS, "1,0,0", "2,0,0"),
    ],
    ids=[
        "windows ending lost",
        "windows ending gained",
        "mixed endings",
        "stray carriage return",
        "byte order mark",
        "zero-width space",
        "non-breaking space",
        "repeated lines",
    ],
)
def test_diff_is_short_and_shows_every_change(
    tmp_path: Path, tool: str, before: str, old: str, new: str
) -> None:
    """C33"""
    changes = shown_diff(tmp_path, tool, before, old, new)[2:]
    removed = {line[1:] for line in changes if line.startswith("-")}
    added = {line[1:] for line in changes if line.startswith("+")}
    assert removed
    assert all(line.isascii() for line in changes)  # no raw invisible character
    assert not removed & added
    assert len(changes) < 12


def test_changed_line_endings_are_labeled(tmp_path: Path) -> None:
    """C33"""
    assert shown_diff(tmp_path, "edit_file", "a\r\nb\nc\n", "\nb", "")[3:] == [
        "-a [Windows line ending]",
        "-b [Unix line ending]",
        "+a [Unix line ending]",
        " c",
    ]


def test_stray_carriage_return_that_joins_a_line_break_is_labeled(
    tmp_path: Path,
) -> None:
    """C33"""
    assert shown_diff(tmp_path, "edit_file", "a\rX\nb\n", "X", "")[3:] == [
        "-a\\rX [Unix line ending]",
        "+a [Windows line ending]",
        " b",
    ]


@pytest.mark.parametrize("before", ["a\r\nb\r\n", "a\r\nb\nc\n"])
def test_unchanged_line_endings_have_no_label(tmp_path: Path, before: str) -> None:
    lines = shown_diff(tmp_path, "edit_file", before, "b", "x")
    assert "-b" in lines
    assert "+x" in lines


@pytest.mark.parametrize(
    ("old", "new", "position"),
    [
        ("10\n", "", "@@ -1,4 +1,3 @@"),
        ("15\n", "x\n", "@@ -3,7 +3,7 @@"),
        ("15\n", "15\nx\n", "@@ -4,6 +4,7 @@"),
        ("19\n", "19\nx\n", "@@ -8,3 +8,4 @@"),
    ],
    ids=["first line deleted", "middle changed", "line added", "added at the end"],
)
def test_line_numbers_match_the_file(
    tmp_path: Path, old: str, new: str, position: str
) -> None:
    before = "".join(f"{number}\n" for number in range(10, 20))
    assert shown_diff(tmp_path, "edit_file", before, old, new)[2] == position

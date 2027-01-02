import asyncio
from pathlib import Path

import pytest
from helpers import add_file, call_tool, folder_mode

from harnesslite.paths import ProjectPaths
from harnesslite.permissions import TOOL_RULES, Permissions
from harnesslite.tools import ToolError, build_tools
from harnesslite.tools.files import ReadFile
from harnesslite.types import Limits, ToolRequest


def read(root: Path, **args: object) -> str:
    tool = ReadFile(ProjectPaths(root), Limits())
    return asyncio.run(tool.validate({"path": "a.txt", **args}).run(None)).text


def test_permissions_and_tools_name_the_same_tools(tmp_path: Path) -> None:
    tools = build_tools(ProjectPaths(tmp_path), Limits())
    assert {tool.spec.name for tool in tools} == TOOL_RULES.keys()


@pytest.mark.parametrize(
    ("tool", "path", "kind"),
    [
        ("read_file", "a.txt", "allow"),
        ("read_file", ".env", "deny"),
        ("read_file", "../a.txt", "deny"),
        ("list_directory", ".", "allow"),
        ("list_directory", ".aws", "deny"),
        ("list_directory", "..", "deny"),
        ("find_files", ".", "allow"),
        ("find_files", ".aws", "deny"),
        ("search_text", ".", "allow"),
        ("search_text", ".env", "deny"),
        ("search_text", "..", "deny"),
        ("write_file", "a.txt", "ask"),
        ("write_file", ".env", "deny"),
        ("write_file", "../a.txt", "deny"),
        ("edit_file", "a.txt", "ask"),
        ("edit_file", ".env", "deny"),
        ("edit_file", "../a.txt", "deny"),
        ("read_file", ".harnessignore", "allow"),
        ("write_file", ".harnessignore", "deny"),
        ("edit_file", ".harnessignore", "deny"),
        ("no_such_tool", "a.txt", "deny"),
    ],
)
def test_permissions(tmp_path: Path, tool: str, path: str, kind: str) -> None:
    permissions = Permissions(ProjectPaths(tmp_path), user_present=True)
    assert permissions.decide(ToolRequest(tool, path)).kind == kind


@pytest.mark.parametrize(
    ("tool", "kind"),
    [("read_file", "allow"), ("write_file", "deny"), ("edit_file", "deny")],
)
def test_permissions_without_a_user(tmp_path: Path, tool: str, kind: str) -> None:
    """C32, C38"""
    permissions = Permissions(ProjectPaths(tmp_path), user_present=False)
    assert permissions.decide(ToolRequest(tool, "a.txt")).kind == kind


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("read_file", {}),
        ("list_directory", {}),
        ("search_text", {"pattern": "text"}),
    ],
)
def test_path_in_a_locked_folder(
    tmp_path: Path, tool: str, args: dict[str, object]
) -> None:
    add_file(tmp_path / "locked" / "a.txt")
    with folder_mode(tmp_path / "locked", 0o000):
        result, _ = call_tool(tmp_path, tool, {"path": "locked/a.txt", **args})
    assert result.is_error
    assert "locked/a.txt cannot be read: Permission denied" in result.text


def test_schemas_are_flat(tmp_path: Path) -> None:
    for tool in build_tools(ProjectPaths(tmp_path), Limits()):
        schema = tool.spec.parameters
        assert schema["additionalProperties"] is False
        assert "$defs" not in schema
        for argument in schema["properties"].values():
            assert argument["type"] in ("string", "integer")
            assert argument.get("default", 0) is not None


def test_exactly_the_line_limit_is_returned_whole(tmp_path: Path) -> None:
    """C13"""
    text = "line\n" * 2000
    (tmp_path / "a.txt").write_bytes(text.encode())
    assert read(tmp_path) == text


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_line_range(tmp_path: Path, ending: str) -> None:
    """C14"""
    lines = [f"{n}{ending}" for n in range(1, 11)]
    (tmp_path / "a.txt").write_bytes("".join(lines).encode())
    assert read(tmp_path, start_line=3, end_line=5) == "".join(lines[2:5])
    assert read(tmp_path, start_line="9", end_line=None) == "".join(lines[8:])
    assert read(tmp_path, start_line=10, end_line=99) == lines[9]


@pytest.mark.parametrize(
    ("lines", "shown"), [(["short\n"] * 2001, 2000), (["é" * 499 + "\n"] * 100, 51)]
)
def test_truncated_file(tmp_path: Path, lines: list[str], shown: int) -> None:
    """C15"""
    (tmp_path / "a.txt").write_bytes("".join(lines).encode())
    text, note = read(tmp_path).split("\n[Truncated: ")
    assert text == "".join(lines[:shown])
    assert f"start_line={shown + 1}." in note
    rest = read(tmp_path, start_line=shown + 1)
    assert rest == "".join(lines[shown:])


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({"start_line": 5, "end_line": 4}, "start_line: must not be after"),
        ({"start_line": 0}, "start_line: "),
        ({"end_line": "x"}, "end_line: "),
        ({"path": None}, "path: Field required"),
        ({"encoding": "x"}, "encoding: Extra"),
        ({"start_line": 99}, "only 1 lines"),
        ({"path": "missing.txt"}, "does not exist"),
        ({"path": "."}, "not a file"),
        ({"path": "zero.bin"}, "binary"),
        ({"path": "latin.txt"}, "not a UTF-8"),
        ({"path": "long.txt"}, "Line 1 is longer"),
    ],
)
def test_errors(tmp_path: Path, args: dict[str, object], expected: str) -> None:
    """C16, C28"""
    (tmp_path / "a.txt").write_text("text")
    (tmp_path / "zero.bin").write_bytes(b"a\0b")
    (tmp_path / "latin.txt").write_bytes(b"\xe9t\xe9")
    (tmp_path / "long.txt").write_text("x" * 51_201)
    with pytest.raises(ToolError, match=expected):
        read(tmp_path, **args)


def test_empty_file(tmp_path: Path) -> None:
    (tmp_path / "a.txt").touch()
    assert read(tmp_path) == "[The file is empty.]"


def test_truncated_range_keeps_its_end(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x\n" * 3000)
    assert "start_line=2001 and end_line=2100." in read(tmp_path, end_line=2100)


def test_long_line_can_be_skipped(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\n" + b"x" * 120_000 + b"\nthree\n")
    assert read(tmp_path).startswith("one\n\n[Truncated: this is lines 1 to 1 of 3.")
    with pytest.raises(ToolError, match="start_line=3"):
        read(tmp_path, start_line=2)
    assert read(tmp_path, start_line=3) == "three\n"


def test_line_of_exactly_the_size_limit_is_returned(tmp_path: Path) -> None:
    text = "x" * 51_199 + "\n"
    (tmp_path / "a.txt").write_bytes(text.encode())
    assert read(tmp_path) == text


def test_line_one_byte_over_the_size_limit_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x" * 51_200 + b"\n")
    with pytest.raises(ToolError, match=r"limit of 51200 bytes and cannot be read\.$"):
        read(tmp_path)


def test_hint_to_skip_a_long_line_keeps_the_end(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x" * 60_000 + b"\nb\nc\n")
    with pytest.raises(ToolError, match=r"start_line=2 and end_line=2\.$"):
        read(tmp_path, end_line=2)


@pytest.mark.parametrize(
    ("content", "expected"), [(b"ok\n\0", "binary"), (b"ok\n\xc3", "not a UTF-8")]
)
def test_bad_content_after_the_wanted_lines_is_refused(
    tmp_path: Path, content: bytes, expected: str
) -> None:
    (tmp_path / "a.txt").write_bytes(content)
    with pytest.raises(ToolError, match=expected):
        read(tmp_path, end_line=1)


def test_character_split_between_pieces(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes("é".encode() * 60_000 + b"\nend")
    assert read(tmp_path, start_line=2) == "end"

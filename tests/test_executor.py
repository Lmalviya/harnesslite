import asyncio
import json
from pathlib import Path

import pytest

from harnesslite.executor import Executor
from harnesslite.paths import ProjectPaths
from harnesslite.permissions import Permissions
from harnesslite.tools import PreparedCall, build_tools
from harnesslite.types import (
    Decision,
    Facts,
    Limits,
    Preview,
    ToolCall,
    ToolRequest,
    ToolResult,
    ToolSpec,
)


class StubTool:
    """Passes validation and records whether it ran."""

    def __init__(self, path: str = "a.txt", bug: bool = False) -> None:
        self.spec = ToolSpec("read_file", "", {})
        self.request = ToolRequest("read_file", path)
        self.bug = bug
        self.previewed = False
        self.ran = False

    def validate(self, args: object) -> PreparedCall:
        return self

    def preview(self) -> Preview:
        self.previewed = True
        return Preview("what will change")

    async def run(self, preview: Preview | None) -> ToolResult:
        self.ran = True
        if self.bug:
            raise KeyError("internal detail")
        return ToolResult("done")


class AlwaysAsk(Permissions):
    def decide(self, request: ToolRequest) -> Decision:
        return Decision("ask")


def execute(
    tool: StubTool,
    permissions: Permissions,
    name: str = "read_file",
    arguments: str = "{}",
    answer: bool | None = None,
) -> tuple[ToolResult, list[str]]:
    async def approve(preview: Preview) -> bool:
        assert preview == Preview("what will change")
        assert not tool.ran
        if answer is None:
            pytest.fail("the user must not be asked")
        return answer

    notices: list[str] = []
    executor = Executor([tool], permissions, notices.append, approve)
    result = asyncio.run(executor.execute(ToolCall("1", name, arguments)))
    return result, notices


@pytest.fixture
def permissions(tmp_path: Path) -> Permissions:
    return Permissions(ProjectPaths(tmp_path), user_present=True)


def test_allowed_call_runs(permissions: Permissions) -> None:
    assert execute(StubTool(), permissions) == (ToolResult("done"), [])


def test_denied_call_never_runs(permissions: Permissions) -> None:
    tool = StubTool("\x1b[2J/.env")
    result, notices = execute(tool, permissions)
    assert not tool.previewed
    assert not tool.ran
    assert result == ToolResult("blocked by policy", is_error=True)
    assert len(notices) == 1
    assert "\\x1b[2J" in notices[0]
    assert "\x1b" not in notices[0]


def test_approved_call_runs(tmp_path: Path) -> None:
    """C33"""
    always_ask = AlwaysAsk(ProjectPaths(tmp_path), user_present=True)
    result, _ = execute(StubTool(), always_ask, answer=True)
    assert result == ToolResult("done")


def test_rejected_call_does_not_run(tmp_path: Path) -> None:
    """C35"""
    tool = StubTool()
    always_ask = AlwaysAsk(ProjectPaths(tmp_path), user_present=True)
    result, _ = execute(tool, always_ask, answer=False)
    assert not tool.ran
    assert result.is_error
    assert "The user rejected this" in result.text


def test_file_changed_twice_is_recorded_once(tmp_path: Path) -> None:
    async def approve(preview: Preview) -> bool:
        return True

    paths = ProjectPaths(tmp_path)
    permissions = Permissions(paths, user_present=True)
    tools = build_tools(paths, Limits())
    executor = Executor(tools, permissions, pytest.fail, approve)
    for content in ("one", "two"):
        arguments = json.dumps({"path": "a.txt", "content": content})
        asyncio.run(executor.execute(ToolCall("1", "write_file", arguments)))
    assert (tmp_path / "a.txt").read_text() == "two"
    assert executor.facts == Facts(files_changed=("a.txt",))


def test_tool_without_a_preview_never_runs(tmp_path: Path) -> None:
    class NoPreview(StubTool):
        def preview(self) -> Preview:
            return PreparedCall.preview(self)

    tool = NoPreview()
    always_ask = AlwaysAsk(ProjectPaths(tmp_path), user_present=True)
    result, _ = execute(tool, always_ask)
    assert not tool.ran
    assert result.is_error


@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("read_file", "{broken", "not valid JSON"),
        ("no_such_tool", "{}", "Available tools: read_file"),
    ],
)
def test_bad_call(
    permissions: Permissions, name: str, arguments: str, expected: str
) -> None:
    """C80"""
    tool = StubTool()
    result, _ = execute(tool, permissions, name, arguments)
    assert result.is_error
    assert expected in result.text
    assert not tool.ran


def test_bug_in_a_tool_becomes_a_result(permissions: Permissions) -> None:
    result, _ = execute(StubTool(bug=True), permissions)
    assert result == ToolResult("Error: the tool failed (KeyError).", is_error=True)

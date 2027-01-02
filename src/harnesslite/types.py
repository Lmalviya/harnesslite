"""Data passed between modules. No behavior."""

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # as the model wrote it, possibly not valid JSON


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None  # the call that a "tool" message answers


@dataclass(frozen=True)
class ModelResponse:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    cut_off: bool = False  # the model reached its output limit


@dataclass(frozen=True)
class ToolRequest:
    """What permissions needs to know about a call."""

    tool: str
    target: str  # a path, or the command for bash


@dataclass(frozen=True)
class Decision:
    kind: Literal["allow", "deny", "ask"]
    reason: str = ""


@dataclass(frozen=True)
class Preview:
    """What the user sees before approving a call."""

    text: str
    before: bytes | None = None  # the file at that moment, None if it was missing


@dataclass(frozen=True)
class ToolResult:
    text: str
    is_error: bool = False


@dataclass(frozen=True)
class Denial:
    """A change that was not allowed."""

    tool: str
    target: str  # a path, or the command for bash
    by: Literal["user", "rule"]
    reason: str = ""  # only for a rule


@dataclass(frozen=True)
class Facts:
    """What really happened, as recorded by executor."""

    files_changed: tuple[str, ...] = ()
    denials: tuple[Denial, ...] = ()


@dataclass(frozen=True)
class Outcome:
    finished: bool  # False if the turn limit was reached
    text: str = ""  # at the turn limit, the last text the model wrote
    cut_off: bool = False


@dataclass(frozen=True)
class Limits:
    read_lines: int = 2000
    read_bytes: int = 50 * 1024
    list_depth: int = 2
    list_entries: int = 300
    find_results: int = 200
    search_matches: int = 100
    search_line_chars: int = 500
    command_bytes: int = 30 * 1024
    command_max_seconds: int = 600


class ProviderError(Exception):
    """A model request failed. The message is safe to show to the user."""

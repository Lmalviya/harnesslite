"""Tools that work on a single file."""

import asyncio
import codecs
import difflib
import io
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Annotated, BinaryIO

from pydantic import AfterValidator, Field

from harnesslite.paths import ProjectPaths
from harnesslite.tools.base import (
    PATH_CHANGED,
    Arguments,
    OptionalCount,
    PreparedCall,
    ToolError,
    existing_path,
    real_path,
)
from harnesslite.types import Limits, Preview, ToolRequest, ToolResult, ToolSpec

PIECES_PER_PAUSE = 10_000


class ReadFileArguments(Arguments):
    path: str = Field(description="File path, relative to the project folder")
    start_line: int = Field(1, ge=1, description="First line to read, from 1")
    end_line: OptionalCount = Field(
        description="Last line to read, included. Omit to read to the end"
    )


class ReadFile:
    def __init__(self, paths: ProjectPaths, limits: Limits) -> None:
        self._paths = paths
        self._limits = limits
        self.spec = ToolSpec(
            "read_file",
            "Read a text file in the project, or some of its lines.",
            ReadFileArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = ReadFileArguments.parse(args)
        if arguments.end_line and arguments.start_line > arguments.end_line:
            raise ToolError("start_line: must not be after end_line")
        request = ToolRequest(self.spec.name, arguments.path)
        return _PreparedRead(request, arguments, self._paths, self._limits)


@dataclass
class _PreparedRead(PreparedCall):
    request: ToolRequest
    arguments: ReadFileArguments
    paths: ProjectPaths
    limits: Limits

    async def run(self) -> ToolResult:
        name = self.arguments.path
        try:
            with self._real_path().open("rb") as file:
                return await self._read(file)
        except UnicodeDecodeError:
            raise ToolError(f"{name} is not a UTF-8 text file.") from None
        except OSError as error:
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None

    def _real_path(self) -> Path:
        name = self.arguments.path
        path = existing_path(self.paths, name)
        if not path.is_file():
            raise ToolError(f"{name} is not a file.")
        return path

    async def _read(self, file: BinaryIO) -> ToolResult:
        lines, total = await self._select_lines(file)
        return ToolResult(self._format(lines, total))

    async def _select_lines(self, file: BinaryIO) -> tuple[list[bytes], int]:
        """Return the wanted lines within the limits, and how many the file has."""
        start, end_line = self.arguments.start_line, self.arguments.end_line
        max_lines, max_bytes = self.limits.read_lines, self.limits.read_bytes
        selected: list[bytes] = []
        size = 0
        total = 0  # lines seen so far
        line_ended = True
        # Goes through the whole file, but keeps only the selected lines in memory.
        async for piece in self._checked_pieces(file):
            total += line_ended
            line_ended = piece.endswith(b"\n")
            wanted = start <= total <= (end_line or total)
            if wanted and len(selected) < max_lines and size <= max_bytes:
                size += len(piece)
                if size <= max_bytes:
                    selected.append(piece)
        return selected, total

    async def _checked_pieces(self, file: BinaryIO) -> AsyncIterator[bytes]:
        """Yield the file line by line. Refuse it if it is not UTF-8 text."""
        decoder = codecs.getincrementaldecoder("utf-8")()
        # A line within the size limit is always one piece. A longer one is split.
        pieces = iter(partial(file.readline, self.limits.read_bytes + 1), b"")
        for number, piece in enumerate(pieces, 1):
            if number % PIECES_PER_PAUSE == 0:
                await asyncio.sleep(0)  # lets Ctrl+C stop a long read
            decoder.decode(piece)
            if b"\0" in piece:
                raise ToolError(f"{self.arguments.path} is a binary file.")
            yield piece
        decoder.decode(b"", final=True)

    def _format(self, lines: list[bytes], total: int) -> str:
        start, end_line = self.arguments.start_line, self.arguments.end_line
        if total == 0:
            return "[The file is empty.]"
        if start > total:
            raise ToolError(f"start_line: the file has only {total} lines")
        end = min(end_line or total, total)
        end_argument = f" and end_line={end}" if end_line else ""
        if not lines:
            raise ToolError(self._too_long_message(end, end_argument))

        text = b"".join(lines).decode()
        last = start + len(lines) - 1
        if last < end:
            text += (
                f"\n[Truncated: this is lines {start} to {last} of {total}. "
                f"To read on, call read_file with start_line={last + 1}{end_argument}.]"
            )
        return text

    def _too_long_message(self, end: int, end_argument: str) -> str:
        start = self.arguments.start_line
        message = (
            f"Line {start} is longer than the limit of {self.limits.read_bytes} bytes "
            "and cannot be read."
        )
        if start < end:
            message += (
                " To skip it, call read_file with "
                f"start_line={start + 1}{end_argument}."
            )
        return message


def _check_unicode(text: str) -> str:
    try:
        text.encode()
    except UnicodeEncodeError:  # JSON can hold half of a two-part character
        raise ValueError("contains a broken Unicode character") from None
    return text


UnicodeText = Annotated[str, AfterValidator(_check_unicode)]


class WriteFileArguments(Arguments):
    path: UnicodeText = Field(description="File path, relative to the project folder")
    content: UnicodeText = Field(description="The full content of the file")


class WriteFile:
    def __init__(self, paths: ProjectPaths) -> None:
        self._paths = paths
        self.spec = ToolSpec(
            "write_file",
            "Create a text file in the project, with any missing folders. "
            "The user must approve it. An existing file cannot be replaced.",
            WriteFileArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = WriteFileArguments.parse(args)
        # pathlib drops such an ending, which would create a file named like the folder.
        if os.path.basename(arguments.path) in ("", ".", ".."):
            raise ToolError("path: must end with a file name")
        request = ToolRequest(self.spec.name, arguments.path)
        return _PreparedWrite(request, arguments.content, self._paths)


@dataclass
class _PreparedWrite(PreparedCall):
    request: ToolRequest
    content: str
    paths: ProjectPaths
    previewed_path: Path | None = field(default=None, init=False)

    def preview(self) -> Preview:
        name = self.request.path
        path = real_path(self.paths, name)
        if os.path.lexists(path):
            raise ToolError(f"{name} already exists, and cannot be replaced.")
        self.previewed_path = path
        return Preview(self._link_note(path) + _new_file_diff(name, self.content))

    def _link_note(self, path: Path) -> str:
        """Say where the file will really be, if the path does not show it."""
        name = self.request.path
        real_name = path.relative_to(self.paths.check(".").real)
        if Path(name) == real_name:
            return ""
        return f"{name!r} leads to {real_name.as_posix()!r}\n"

    async def run(self) -> ToolResult:
        name = self.request.path
        path = real_path(self.paths, name)
        if path != self.previewed_path:
            raise ToolError(PATH_CHANGED)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ToolError(f"{name} cannot be created: {error.strerror}") from None
        _write_new_file(path, name, self.content.encode())
        return ToolResult(f"Created {name}.")


def _new_file_diff(name: str, content: str) -> str:
    # repr shows a line break in the name, which could imitate part of the prompt.
    shown_name = repr(name)
    if not content:
        return f"{shown_name}\nThe new file is empty.\n"
    # Unlike splitlines(), splits only at "\n". Nothing is added to the last line,
    # because a "\r" at its end would then look like an ordinary line ending.
    lines = list(io.StringIO(content))
    return "".join(difflib.unified_diff([], lines, "(new file)", shown_name))


def _open_new(path: Path, name: str) -> BinaryIO:
    try:
        return path.open("xb")
    except FileExistsError:
        raise ToolError(
            f"{name} was created while the user was deciding, so it was not "
            "written. Read it before you continue."
        ) from None
    except OSError as error:
        raise ToolError(f"{name} cannot be created: {error.strerror}") from None


def _write_new_file(path: Path, name: str, content: bytes) -> None:
    file = _open_new(path, name)
    try:
        with file:
            file.write(content)
    except OSError as error:
        path.unlink(missing_ok=True)  # do not leave half a file
        raise ToolError(f"{name} cannot be written: {error.strerror}") from None

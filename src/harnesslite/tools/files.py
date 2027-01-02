"""Tools that work on a single file."""

import asyncio
import codecs
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import BinaryIO

from pydantic import Field

from harnesslite.paths import ProjectPaths
from harnesslite.tools.base import (
    Arguments,
    OptionalCount,
    PreparedCall,
    ToolError,
    existing_path,
)
from harnesslite.types import Limits, ToolRequest, ToolResult, ToolSpec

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
class _PreparedRead:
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

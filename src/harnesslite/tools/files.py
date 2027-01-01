"""Tools that work on a single file."""

import asyncio
import codecs
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Annotated, BinaryIO

from pydantic import Field, WithJsonSchema

from harnesslite.paths import ProjectPaths
from harnesslite.tools.base import Arguments, PreparedCall, ToolError
from harnesslite.types import Limits, ToolRequest, ToolResult, ToolSpec

PIECES_PER_PAUSE = 10_000


class ReadFileArguments(Arguments):
    path: str = Field(description="File path, relative to the project folder")
    start_line: int = Field(1, ge=1, description="First line to read, from 1")
    # The explicit schema avoids a union of integer and null, and the factory keeps
    # a null default out of it.
    end_line: Annotated[
        int | None,
        Field(default_factory=lambda: None, ge=1),
        WithJsonSchema(
            {
                "type": "integer",
                "minimum": 1,
                "description": "Last line to read, included. Omit to read to the end",
            }
        ),
    ]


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
        check = self.paths.check(name)
        if check.status != "ok":
            raise ToolError("The path changed after it was checked.")
        if not check.real.exists():
            raise ToolError(f"{name} does not exist.")
        if not check.real.is_file():
            raise ToolError(f"{name} is not a file.")
        return check.real

    async def _read(self, file: BinaryIO) -> ToolResult:
        """Check the whole file, but keep only the lines to return in memory."""
        start, end_line = self.arguments.start_line, self.arguments.end_line
        max_lines, max_bytes = self.limits.read_lines, self.limits.read_bytes
        decoder = codecs.getincrementaldecoder("utf-8")()
        selected: list[bytes] = []
        size = 0
        total = 0  # lines seen so far
        line_ended = True
        # A line within the size limit is always one piece. A longer one is split.
        pieces = iter(partial(file.readline, max_bytes + 1), b"")
        for number, piece in enumerate(pieces, 1):
            if number % PIECES_PER_PAUSE == 0:
                await asyncio.sleep(0)  # lets Ctrl+C stop a long read
            decoder.decode(piece)
            if b"\0" in piece:
                raise ToolError(f"{self.arguments.path} is a binary file.")
            total += line_ended
            line_ended = piece.endswith(b"\n")
            wanted = start <= total <= (end_line or total)
            if wanted and len(selected) < max_lines and size <= max_bytes:
                size += len(piece)
                if size <= max_bytes:
                    selected.append(piece)
        decoder.decode(b"", final=True)

        if total == 0:
            return ToolResult("[The file is empty.]")
        if start > total:
            raise ToolError(f"start_line: the file has only {total} lines")
        end = min(end_line or total, total)
        end_argument = f" and end_line={end}" if end_line else ""
        if not selected:
            message = (
                f"Line {start} is longer than the limit of {max_bytes} bytes "
                "and cannot be read."
            )
            if start < end:
                message += (
                    " To skip it, call read_file with "
                    f"start_line={start + 1}{end_argument}."
                )
            raise ToolError(message)

        text = b"".join(selected).decode()
        last = start + len(selected) - 1
        if last < end:
            text += (
                f"\n[Truncated: this is lines {start} to {last} of {total}. "
                f"To read on, call read_file with start_line={last + 1}{end_argument}.]"
            )
        return ToolResult(text)

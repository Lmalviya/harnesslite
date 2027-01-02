"""Tools that work on a single file."""

import asyncio
import codecs
import difflib
import io
import os
import re
import shutil
import stat
import tempfile
from abc import abstractmethod
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from functools import partial
from itertools import takewhile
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
CONTEXT_LINES = 3  # shown around a change, as difflib does by default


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

    async def run(self, preview: Preview | None) -> ToolResult:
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
            "Create a text file in the project, with any missing folders, or replace "
            "the whole content of an existing one. The user must approve it.",
            WriteFileArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = WriteFileArguments.parse(args)
        # pathlib drops such an ending, which would create a file named like the folder.
        if os.path.basename(arguments.path) in ("", ".", ".."):
            raise ToolError("path: must end with a file name")
        request = ToolRequest(self.spec.name, arguments.path)
        return _PreparedWrite(request, self._paths, arguments.content)


class EditFileArguments(Arguments):
    path: UnicodeText = Field(description="File path, relative to the project folder")
    old_text: UnicodeText = Field(
        min_length=1,
        description="The exact text to replace. It must occur only once in the file",
    )
    new_text: UnicodeText = Field(
        description="The text to put in its place. Empty to delete the old text"
    )


class EditFile:
    def __init__(self, paths: ProjectPaths) -> None:
        self._paths = paths
        self.spec = ToolSpec(
            "edit_file",
            "Replace one exact piece of text in an existing text file in the project. "
            "The user must approve it.",
            EditFileArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = EditFileArguments.parse(args)
        if _unix_text(arguments.old_text) == _unix_text(arguments.new_text):
            raise ToolError(
                "new_text: must differ from old_text in more than line endings"
            )
        request = ToolRequest(self.spec.name, arguments.path)
        return _PreparedEdit(request, self._paths, arguments)


@dataclass
class _PreparedChange(PreparedCall):
    """What writing and editing share: the checks before and after approval."""

    request: ToolRequest
    paths: ProjectPaths
    previewed_path: Path | None = field(default=None, init=False)

    @abstractmethod
    def _diff(self, before: bytes | None) -> str:
        """Show the change, or raise an error if it is not possible."""

    @abstractmethod
    def _apply(self, path: Path, before: bytes | None) -> ToolResult:
        """Make the approved change."""

    def preview(self) -> Preview:
        name = self.request.target
        path = real_path(self.paths, name)
        before = _current_content(path, name)
        self.previewed_path = path
        return Preview(self._link_note(path) + self._diff(before), before)

    def _link_note(self, path: Path) -> str:
        """Say where the file will really be, if the path does not show it."""
        name = self.request.target
        real_name = path.relative_to(self.paths.check(".").real)
        if Path(name) == real_name:
            return ""
        return f"{name!r} leads to {real_name.as_posix()!r}\n"

    async def run(self, preview: Preview | None) -> ToolResult:
        name = self.request.target
        path = real_path(self.paths, name)
        if preview is None or path != self.previewed_path:
            raise ToolError(PATH_CHANGED)
        if _current_content(path, name) != preview.before:
            raise _changed_meanwhile(name)
        return self._apply(path, preview.before)


@dataclass
class _PreparedWrite(_PreparedChange):
    content: str

    def _diff(self, before: bytes | None) -> str:
        name = self.request.target
        if before is None:
            return _new_file_diff(name, self.content)
        old_text = _decode_text(before, name)
        new_text = _match_line_endings(self.content, before)
        if new_text == old_text:
            raise ToolError(f"{name} already has this content, so nothing was done.")
        return _replacement_diff(name, old_text, new_text)

    def _apply(self, path: Path, before: bytes | None) -> ToolResult:
        name = self.request.target
        if before is None:
            _create_file(path, name, self.content.encode())
            return ToolResult(f"Created {name}.")
        new_text = _match_line_endings(self.content, before)
        _replace_file(path, name, new_text.encode())
        return ToolResult(f"Replaced {name}.")


@dataclass
class _PreparedEdit(_PreparedChange):
    arguments: EditFileArguments
    new_text: str = field(default="", init=False)  # the whole file, set by preview

    def _diff(self, before: bytes | None) -> str:
        name = self.request.target
        if before is None:
            raise ToolError(f"{name} does not exist. To create it, use write_file.")
        text = _decode_text(before, name)
        start, end = _find_once(self.arguments.old_text, text, name)
        new_part = _match_line_endings(self.arguments.new_text, before)
        self.new_text = text[:start] + new_part + text[end:]
        return _replacement_diff(name, text, self.new_text)

    def _apply(self, path: Path, before: bytes | None) -> ToolResult:
        name = self.request.target
        _replace_file(path, name, self.new_text.encode())
        return ToolResult(f"Edited {name}.")


def _find_once(old_text: str, text: str, name: str) -> tuple[int, int]:
    """Return where the only match starts and ends."""
    pattern = _any_line_ending(old_text)
    match = pattern.search(text)
    if match is None:
        raise ToolError(
            f"old_text was not found in {name}. "
            "Read the file again and copy the text exactly."
        )
    # From the next character, so that overlapping matches count too.
    if pattern.search(text, match.start() + 1):
        raise ToolError(
            f"old_text matches more than one place in {name}. "
            "Include more of the lines around it."
        )
    return match.span()


def _any_line_ending(text: str) -> re.Pattern[str]:
    """Match this exact text with Windows or Unix line endings."""
    lines = [re.escape(line) for line in _unix_text(text).split("\n")]
    # The lookarounds keep a match from starting or ending inside a "\r\n".
    line_ending = r"(?:\r\n|(?<!\r)\n)"
    return re.compile(line_ending.join(lines) + r"(?!(?<=\r)\n)")


def _current_content(path: Path, name: str) -> bytes | None:
    """Read a file that may be changed. None means that it does not exist."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise ToolError(f"{name} is not a file.")
        # Replacing needs only the folder's permission on macOS and Linux.
        if not os.access(path, os.W_OK):
            raise ToolError(f"{name} is read-only, so it cannot be changed.")
        return path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise ToolError(f"{name} cannot be read: {error.strerror}") from None


def _changed_meanwhile(name: str) -> ToolError:
    return ToolError(
        f"{name} was changed, created or deleted while the user was deciding, "
        "so nothing was written. Read it again before you continue."
    )


def _decode_text(content: bytes, name: str) -> str:
    try:
        text = content.decode()
    except UnicodeDecodeError:
        text = None
    if text is None or "\0" in text:
        raise ToolError(f"{name} is not a UTF-8 text file, so it cannot be changed.")
    return text


def _match_line_endings(text: str, before: bytes) -> str:
    """Use the most common line ending of the file that is changed."""
    if b"\n" not in before:
        return text
    unix_text = _unix_text(text)
    windows_endings, unix_endings = _count_line_endings(before)
    if windows_endings > unix_endings:
        return unix_text.replace("\n", "\r\n")
    return unix_text


def _unix_text(text: str) -> str:
    return text.replace("\r\n", "\n")


def _count_line_endings(content: bytes) -> tuple[int, int]:
    """Return how many Windows and how many Unix line endings there are."""
    windows_endings = content.count(b"\r\n")
    return windows_endings, content.count(b"\n") - windows_endings


def _new_file_diff(name: str, content: str) -> str:
    # repr shows a line break in the name, which could imitate part of the prompt.
    shown_name = repr(name)
    if not content:
        return f"{shown_name}\nThe new file is empty.\n"
    # Nothing is added to the last line, because a "\r" at its end would then look
    # like an ordinary line ending.
    lines = _split_lines(content)
    return "".join(difflib.unified_diff([], lines, "(new file)", shown_name))


def _replacement_diff(name: str, before: str, after: str) -> str:
    old_lines, new_lines = _split_lines(before), _split_lines(after)
    # difflib gives a huge diff if many lines are the same, so it gets only the part
    # that differs.
    start, end = _equal_lines_around(old_lines, new_lines)
    old_part = old_lines[start : len(old_lines) - end]
    new_part = new_lines[start : len(new_lines) - end]
    diff = list(difflib.unified_diff(old_part, new_part, repr(name), repr(name)))
    names, lines = diff[:2], diff[2:]
    moved = [_move_position(line, start) for line in lines]
    return "".join(names) + "".join(_show_line_ends(moved))


def _equal_lines_around(old: list[str], new: list[str]) -> tuple[int, int]:
    """Count the equal lines at the start and at the end, without the context."""
    start = _count_equal(zip(old, new, strict=False))
    # The same line must not count both at the start and at the end.
    old_rest, new_rest = old[start:], new[start:]
    end = _count_equal(zip(reversed(old_rest), reversed(new_rest), strict=False))
    return max(start - CONTEXT_LINES, 0), max(end - CONTEXT_LINES, 0)


def _count_equal(pairs: Iterable[tuple[str, str]]) -> int:
    """Count the pairs of equal lines before the first that differs."""
    return sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], pairs))


def _move_position(line: str, lines_before: int) -> str:
    """Correct the line numbers in "@@ -1,7 +1,7 @@" for lines that were left out."""
    if not line.startswith("@@"):
        return line
    return re.sub(r"(?<=[-+])\d+", lambda n: str(int(n[0]) + lines_before), line)


def _show_line_ends(lines: list[str]) -> list[str]:
    """Label the line endings if the changed lines have both kinds."""
    changed = [line for line in lines if line.startswith(("-", "+"))]
    windows_endings, unix_endings = _count_line_endings("".join(changed).encode())
    if windows_endings and unix_endings:
        lines = [_label_line_ending(line) for line in lines]
    return [_end_line(line) for line in lines]


def _label_line_ending(line: str) -> str:
    if not line.startswith(("-", "+")):
        return line
    if line.endswith("\r\n"):
        return f"{line[:-2]} [Windows line ending]\n"
    if line.endswith("\n"):
        return f"{line[:-1]} [Unix line ending]\n"
    return line


def _split_lines(text: str) -> list[str]:
    # Unlike splitlines(), splits only at "\n".
    return list(io.StringIO(text))


def _end_line(line: str) -> str:
    """Keep the next line of the diff from continuing on this one."""
    if line.endswith("\n"):
        return line
    return f"{line} [no line break at end]\n"


def _create_file(path: Path, name: str, content: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ToolError(f"{name} cannot be created: {error.strerror}") from None
    _write_new_file(path, name, content)


def _open_new(path: Path, name: str) -> BinaryIO:
    try:
        return path.open("xb")
    except FileExistsError:
        raise _changed_meanwhile(name) from None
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


def _replace_file(path: Path, name: str, content: bytes) -> None:
    try:
        # In the same folder, because a file cannot be moved atomically between disks.
        handle, temporary = tempfile.mkstemp(prefix=".harnesslite-", dir=path.parent)
        try:
            with open(handle, "wb") as file:
                file.write(content)
            shutil.copymode(path, temporary)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    except OSError as error:
        raise ToolError(f"{name} cannot be replaced: {error.strerror}") from None

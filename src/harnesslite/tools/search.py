"""Tools that look through the project's folders."""

import asyncio
import os
import re
import sys
import unicodedata
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path

from pydantic import Field

from harnesslite.paths import ProjectPaths, glob_matches, parse_glob
from harnesslite.tools.base import (
    Arguments,
    OptionalCount,
    PreparedCall,
    ToolError,
    existing_path,
)
from harnesslite.types import Limits, ToolRequest, ToolResult, ToolSpec

# Noise rather than secrets, so they are left out but not blocked.
SKIPPED_FOLDERS = frozenset(
    {
        *(".git", "node_modules", ".venv", "venv", "__pycache__"),
        *(".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"),
    }
)
MAX_NAMED_UNREADABLE = 10


@dataclass(frozen=True)
class Entry:
    path: Path  # starts with the path given to the walker
    is_folder: bool


class Walker:
    """Goes through a folder level by level, leaving out what must not be shown."""

    def __init__(self, paths: ProjectPaths) -> None:
        self._paths = paths
        self.hidden = 0  # a hidden folder counts as one
        self.unreadable: list[Path] = []

    async def walk(self, start: Path, depth: int) -> AsyncIterator[Entry]:
        folders = deque([(start, 1)])
        while folders:
            folder, level = folders.popleft()
            listing = self._list_folder(folder, is_start=folder == start)
            if listing is None:
                self.unreadable.append(folder)
                continue
            real_folder, names = listing
            for name in names:
                await asyncio.sleep(0)  # lets Ctrl+C stop a long walk
                path = folder / name
                real = self._visible_path(path)
                if real is None:
                    continue
                is_folder = os.path.isdir(real)  # never raises
                if is_folder and name in SKIPPED_FOLDERS:
                    continue
                yield Entry(path, is_folder)
                # Comparing paths also recognizes Windows junctions. Linked folders
                # are not entered, because they could lead back here.
                is_link = real != real_folder / name
                if is_folder and not is_link and level < depth:
                    folders.append((path, level + 1))

    def _list_folder(
        self, folder: Path, is_start: bool
    ) -> tuple[Path, list[str]] | None:
        """Return the real folder and its names, or None. The start folder may raise."""
        check = self._paths.check(str(folder))
        # The folder may have been replaced by a link since it was listed.
        if check.status != "ok":
            return None
        try:
            return check.real, sorted(os.listdir(check.real))
        except OSError:
            if is_start:
                raise
            return None

    def _visible_path(self, path: Path) -> Path | None:
        """Return the real path, or None if it must not be shown. Count hidden ones."""
        check = self._paths.check(str(path))
        if check.status == "hidden":
            self.hidden += 1
        return check.real if check.status == "ok" else None


def _path_text(path: Path, is_folder: bool) -> str:
    text = path.as_posix() + ("/" if is_folder else "")
    # A line break in a name could otherwise imitate another entry or a note.
    return text if text.isprintable() else repr(text)


async def _first_lines(
    entries: AsyncIterator[Entry], limit: int
) -> tuple[list[str], bool]:
    """Return the entries as text, up to the limit, and whether there are more."""
    lines: list[str] = []
    async for entry in entries:
        if len(lines) == limit:
            return lines, True
        lines.append(_path_text(entry.path, entry.is_folder))
    return lines, False


def _format(lines: list[str], truncation_note: str | None, walker: Walker) -> str:
    """Join the lines and say what they leave out."""
    notes = []
    if not lines:
        notes.append("[Nothing was found.]")
    if truncation_note:
        notes.append(truncation_note)
    if walker.hidden:
        notes.append(f"[Hidden items omitted: {walker.hidden}]")
    notes.extend(
        f"[{_path_text(folder, is_folder=True)} could not be opened.]"
        for folder in walker.unreadable[:MAX_NAMED_UNREADABLE]
    )
    unnamed = len(walker.unreadable) - MAX_NAMED_UNREADABLE
    if unnamed > 0:
        notes.append(f"[Other folders that could not be opened: {unnamed}]")
    return "\n".join(lines + notes)


class ListDirectoryArguments(Arguments):
    path: str = Field(
        description='Folder path, relative to the project folder. "." is the project'
    )
    depth: OptionalCount = Field(
        description="How many levels to list. Omit for the default"
    )


class ListDirectory:
    def __init__(self, paths: ProjectPaths, limits: Limits) -> None:
        self._paths = paths
        self._limits = limits
        self.spec = ToolSpec(
            "list_directory",
            "List the files and folders in a project folder, "
            f"{limits.list_depth} levels deep by default. Folders end with a slash.",
            ListDirectoryArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = ListDirectoryArguments.parse(args)
        request = ToolRequest(self.spec.name, arguments.path)
        depth = arguments.depth or self._limits.list_depth
        return _PreparedList(request, depth, self._paths, self._limits.list_entries)


@dataclass
class _PreparedList:
    request: ToolRequest
    depth: int
    paths: ProjectPaths
    max_entries: int

    async def run(self) -> ToolResult:
        name = self.request.path
        if not existing_path(self.paths, name).is_dir():
            raise ToolError(f"{name} is not a folder.")
        walker = Walker(self.paths)
        entries = walker.walk(Path(name), self.depth)
        try:
            lines, truncated = await _first_lines(entries, self.max_entries)
        except OSError as error:
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None
        note = self._truncation_note() if truncated else None
        return ToolResult(_format(lines, note, walker))

    def _truncation_note(self) -> str:
        return (
            f"[Truncated: only the first {self.max_entries} entries are shown. "
            "To see more, list a subfolder, use a smaller depth or call find_files.]"
        )


class FindFilesArguments(Arguments):
    pattern: str = Field(
        description='Such as "*.py" for any folder, or "docs/**/*.md" for one folder. '
        'To match "[" itself, write "[[]"'
    )


class FindFiles:
    def __init__(self, paths: ProjectPaths, limits: Limits) -> None:
        self._paths = paths
        self._limits = limits
        self.spec = ToolSpec(
            "find_files",
            "Find files in the project by a case-sensitive glob pattern, "
            "relative to the project folder.",
            FindFilesArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        parts = _parse_pattern(FindFilesArguments.parse(args).pattern)
        fixed = tuple(takewhile(_has_no_wildcard, parts))
        request = ToolRequest(self.spec.name, "/".join(fixed) or ".")
        # Without wildcards, the last part is the file itself.
        folders = fixed[: len(parts) - 1]
        return _PreparedFind(
            request, parts, folders, self._paths, self._limits.find_results
        )


def _parse_pattern(pattern: str) -> tuple[str, ...]:
    try:
        _check_pattern(pattern)
        return parse_glob(_compose(pattern))
    except ValueError as error:
        raise ToolError(f"pattern: {error}") from None


def _check_pattern(pattern: str) -> None:
    """Refuse what only .harnessignore accepts, or what can never match a file."""
    if not pattern.strip():
        raise ValueError('it is empty. Use "**" to find every file.')
    if re.match(r"/|[A-Za-z]:[/\\]", pattern):
        raise ValueError(
            "absolute paths are not supported. Write the path from the project folder, "
            'such as "src/*.py".'
        )
    if pattern.endswith("/"):
        raise ValueError('only files are returned. Add "*" after the last "/".')


def _has_no_wildcard(part: str) -> bool:
    return not any(char in part for char in "*?[")


def _compose(text: str) -> str:
    # The same accented letter can be stored as one character or as two.
    return unicodedata.normalize("NFC", text)


@dataclass
class _PreparedFind:
    request: ToolRequest
    parts: tuple[str, ...]
    folders: tuple[str, ...]  # the parts that lead to where the search starts
    paths: ProjectPaths
    max_files: int

    async def run(self) -> ToolResult:
        walker = Walker(self.paths)
        try:
            lines, truncated = await _first_lines(
                self._matching_files(walker), self.max_files
            )
        except OSError as error:
            name = "/".join(self.folders) or "."
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None
        note = self._truncation_note() if truncated else None
        return ToolResult(_format(lines, note, walker))

    async def _matching_files(self, walker: Walker) -> AsyncIterator[Entry]:
        start = self._start_folder()
        if start is None:
            return
        depth = len(self.parts) - len(self.folders)
        if "**" in self.parts:
            depth = sys.maxsize
        async for entry in walker.walk(start, depth):
            names = [_compose(name) for name in entry.path.parts]
            if glob_matches(self.parts, names) and self._is_file(entry.path):
                yield entry

    def _is_file(self, path: Path) -> bool:
        # A link that leads nowhere is neither a file nor a folder.
        check = self.paths.check(str(path))
        return check.status == "ok" and os.path.isfile(check.real)

    def _start_folder(self) -> Path | None:
        """Return the folder as it is named on disk, or None if there is none.

        Windows and macOS would also open it under a name in another case.
        """
        folder = Path()
        for part in self.folders:
            names = self._names_in(folder)
            name = next((name for name in names if _compose(name) == part), None)
            if name is None:
                return None
            folder /= name
        return folder if self._real_folder(folder) else None

    def _names_in(self, folder: Path) -> list[str]:
        real = self._real_folder(folder)
        return os.listdir(real) if real else []

    def _real_folder(self, folder: Path) -> Path | None:
        # Checked again, because it may have been replaced by a link.
        check = self.paths.check(str(folder))
        is_folder = check.status == "ok" and os.path.isdir(check.real)
        return check.real if is_folder else None

    def _truncation_note(self) -> str:
        return (
            f"[Truncated: only the first {self.max_files} files are shown. "
            "To see the others, use a narrower pattern, such as one that starts with "
            "a folder.]"
        )

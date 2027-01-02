"""Tools that look through the project's folders."""

import asyncio
import os
import re
import sys
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path

from pydantic import Field

from harnesslite.paths import ProjectPaths, compose_accents, glob_matches, parse_glob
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
        return parse_glob(compose_accents(pattern))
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


@dataclass
class _PreparedFind:
    request: ToolRequest
    parts: tuple[str, ...]
    folders: tuple[str, ...]  # the parts that lead to where the search starts
    paths: ProjectPaths
    max_files: int

    async def run(self) -> ToolResult:
        walker = Walker(self.paths)
        files = self._matching_files(walker)
        lines, truncated = await _first_lines(files, self.max_files)
        note = self._truncation_note() if truncated else None
        return ToolResult(_format(lines, note, walker))

    async def _matching_files(self, walker: Walker) -> AsyncIterator[Entry]:
        async for entry in self._entries(walker):
            names = [compose_accents(name) for name in entry.path.parts]
            if glob_matches(self.parts, names) and self._is_file(entry.path):
                yield entry

    async def _entries(self, walker: Walker) -> AsyncIterator[Entry]:
        for start in self._start_folders():
            async for entry in self._entries_below(start, walker):
                yield entry

    async def _entries_below(self, start: Path, walker: Walker) -> AsyncIterator[Entry]:
        depth = len(self.parts) - len(self.folders)
        if "**" in self.parts:
            depth = sys.maxsize
        try:
            async for entry in walker.walk(start, depth):
                yield entry
        except OSError as error:
            name = start.as_posix()
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None

    def _is_file(self, path: Path) -> bool:
        # A link that leads nowhere is neither a file nor a folder.
        check = self.paths.check(str(path))
        return check.status == "ok" and os.path.isfile(check.real)

    def _start_folders(self) -> list[Path]:
        """Return the folders as they are named on disk.

        Windows and macOS would also open them under a name in another case.
        """
        found = self.paths.spellings("/".join(self.folders))
        if found.unreadable is not None:
            raise ToolError(
                f"{found.unreadable.as_posix()} cannot be read, so the search could "
                "not reach the folders in it."
            )
        return [path for path in found.paths if self._is_folder(path)]

    def _is_folder(self, path: Path) -> bool:
        # Checked again, because it may have been replaced by a link.
        check = self.paths.check(str(path))
        return check.status == "ok" and os.path.isdir(check.real)

    def _truncation_note(self) -> str:
        return (
            f"[Truncated: only the first {self.max_files} files are shown. "
            "To see the others, use a narrower pattern, such as one that starts with "
            "a folder.]"
        )

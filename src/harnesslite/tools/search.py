"""Tools that look through the project's folders."""

import asyncio
import os
import re
import stat
import sys
import time
import warnings
from collections import deque
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path
from typing import TextIO

from pydantic import Field

from harnesslite.paths import ProjectPaths, compose_accents, glob_matches, parse_glob
from harnesslite.tools.base import (
    Arguments,
    OptionalCount,
    PreparedCall,
    ToolError,
    existing_path,
)
from harnesslite.types import Limits, Preview, ToolRequest, ToolResult, ToolSpec

# Noise rather than secrets, so they are left out but not blocked.
SKIPPED_FOLDERS = frozenset(
    {
        *(".git", "node_modules", ".venv", "venv", "__pycache__"),
        *(".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"),
    }
)
MAX_NAMED_UNREADABLE = 10
SECONDS_PER_PAUSE = 0.05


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


def _format(lines: list[str], tool_notes: Sequence[str], walker: Walker) -> str:
    """Join the lines and say what they leave out."""
    notes = []
    if not lines:
        notes.append("[Nothing was found.]")
    notes.extend(tool_notes)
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
class _PreparedList(PreparedCall):
    request: ToolRequest
    depth: int
    paths: ProjectPaths
    max_entries: int

    async def run(self, preview: Preview | None) -> ToolResult:
        name = self.request.target
        if not existing_path(self.paths, name).is_dir():
            raise ToolError(f"{name} is not a folder.")
        walker = Walker(self.paths)
        entries = walker.walk(Path(name), self.depth)
        try:
            lines, truncated = await _first_lines(entries, self.max_entries)
        except OSError as error:
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None
        notes = [self._truncation_note()] if truncated else []
        return ToolResult(_format(lines, notes, walker))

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
class _PreparedFind(PreparedCall):
    request: ToolRequest
    parts: tuple[str, ...]
    folders: tuple[str, ...]  # the parts that lead to where the search starts
    paths: ProjectPaths
    max_files: int

    async def run(self, preview: Preview | None) -> ToolResult:
        walker = Walker(self.paths)
        files = self._matching_files(walker)
        lines, truncated = await _first_lines(files, self.max_files)
        notes = [self._truncation_note()] if truncated else []
        return ToolResult(_format(lines, notes, walker))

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


class SearchTextArguments(Arguments):
    pattern: str = Field(
        description="Python regular expression, tested on each line separately. "
        'Case-sensitive unless it starts with "(?i)"'
    )
    path: str = Field(
        ".",
        description="File or folder to search, relative to the project folder. "
        "Omit to search the whole project",
    )


class SearchText:
    def __init__(self, paths: ProjectPaths, limits: Limits) -> None:
        self._paths = paths
        self._limits = limits
        self.spec = ToolSpec(
            "search_text",
            "Search the contents of text files with a regular expression. "
            "Returns the file, line number and text of each matching line.",
            SearchTextArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = SearchTextArguments.parse(args)
        expression = _compile(arguments.pattern)
        request = ToolRequest(self.spec.name, arguments.path)
        return _PreparedSearch(request, expression, self._paths, self._limits)


def _compile(pattern: str) -> re.Pattern[str]:
    try:
        with warnings.catch_warnings():
            # Python only warns about "[[:digit:]]", then matches something else.
            warnings.simplefilter("error", FutureWarning)
            return re.compile(pattern)
    except FutureWarning as warning:
        raise ToolError(
            f"pattern: {warning}. Put a backslash before a special character inside "
            r'brackets, such as "[\[]". Instead of "[[:digit:]]", write "\d".'
        ) from None
    except (re.error, OverflowError, ValueError) as error:
        raise ToolError(f"pattern: {error}") from None


class FileSearcher:
    """Finds matching lines in files, and counts the files it could not search."""

    def __init__(
        self, expression: re.Pattern[str], paths: ProjectPaths, max_chars: int
    ) -> None:
        self._expression = expression
        self._paths = paths
        self._max_chars = max_chars
        self.not_text = 0
        self.unreadable = 0

    async def search(self, path: Path, limit: int) -> list[str]:
        """Return the first matches, or none if any part of the file is not text."""
        # The file may have been replaced by a link since it was listed.
        check = self._paths.check(str(path))
        if check.status != "ok":
            self.unreadable += 1
            return []
        try:
            # Opening a named pipe could hang.
            if not stat.S_ISREG(check.real.stat().st_mode):
                return []
            # Lines end only at "\n", so that their numbers agree with read_file.
            with check.real.open(encoding="utf-8-sig", newline="\n") as file:
                matches = await self._matching_lines(file, limit)
        except UnicodeError:
            self.not_text += 1
            return []
        except OSError:
            self.unreadable += 1
            return []
        name = _path_text(path, is_folder=False)
        return [f"{name}:{match}" for match in matches]

    async def _matching_lines(self, file: TextIO, limit: int) -> list[str]:
        matches: list[str] = []
        next_pause = time.monotonic() + SECONDS_PER_PAUSE
        for number, line in enumerate(file, 1):
            # Counting lines would not do, because one line can take milliseconds.
            if time.monotonic() >= next_pause:
                await asyncio.sleep(0)  # lets Ctrl+C stop a long search
                next_pause = time.monotonic() + SECONDS_PER_PAUSE
            if "\0" in line:
                raise UnicodeError("The file is binary.")
            text = line.removesuffix("\n").removesuffix("\r")
            # Reads on after the limit, because the rest may not be text.
            if len(matches) < limit and self._expression.search(text):
                matches.append(f"{number}: {self._cut(text)}")
        return matches

    def _cut(self, text: str) -> str:
        if len(text) <= self._max_chars:
            return text
        return f"{text[: self._max_chars]} [Line cut at {self._max_chars} characters]"

    def notes(self) -> list[str]:
        notes = []
        if self.not_text:
            notes.append(
                f"[Files skipped because they are not UTF-8 text: {self.not_text}]"
            )
        if self.unreadable:
            notes.append(f"[Files that could not be read: {self.unreadable}]")
        return notes


@dataclass
class _PreparedSearch(PreparedCall):
    request: ToolRequest
    expression: re.Pattern[str]
    paths: ProjectPaths
    limits: Limits

    async def run(self, preview: Preview | None) -> ToolResult:
        walker = Walker(self.paths)
        searcher = FileSearcher(
            self.expression, self.paths, self.limits.search_line_chars
        )
        max_matches = self.limits.search_matches
        # One more than the limit shows whether there are others.
        matches = await self._first_matches(walker, searcher, max_matches + 1)
        notes = searcher.notes()
        if len(matches) > max_matches:
            notes.insert(0, self._truncation_note())
        return ToolResult(_format(matches[:max_matches], notes, walker))

    async def _first_matches(
        self, walker: Walker, searcher: FileSearcher, limit: int
    ) -> list[str]:
        matches: list[str] = []
        async for path in self._files(walker):
            matches += await searcher.search(path, limit - len(matches))
            if len(matches) == limit:
                break
        return matches

    async def _files(self, walker: Walker) -> AsyncIterator[Path]:
        name = self.request.target
        real = existing_path(self.paths, name)
        if real.is_file():
            yield Path(name)
            return
        if not real.is_dir():
            raise ToolError(f"{name} is not a file or a folder.")
        try:
            async for entry in walker.walk(Path(name), sys.maxsize):
                if not entry.is_folder:
                    yield entry.path
        except OSError as error:
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None

    def _truncation_note(self) -> str:
        return (
            f"[Truncated: only the first {self.limits.search_matches} matches are "
            "shown. To see the others, use a narrower pattern or path.]"
        )

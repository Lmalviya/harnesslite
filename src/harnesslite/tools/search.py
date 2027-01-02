"""Tools that look through the project's folders."""

import asyncio
import os
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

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

# Noise rather than secrets, so they are left out but not blocked.
SKIPPED_FOLDERS = frozenset(
    {
        *(".git", "node_modules", ".venv", "venv", "__pycache__"),
        *(".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"),
    }
)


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
        lines: list[str] = []
        truncated = False
        try:
            async for entry in walker.walk(Path(name), self.depth):
                if len(lines) == self.max_entries:
                    truncated = True
                    break
                lines.append(_path_text(entry.path, entry.is_folder))
        except OSError as error:
            raise ToolError(f"{name} cannot be read: {error.strerror}") from None

        if not lines:
            lines.append("[Nothing was found.]")
        lines += self._notes(walker, truncated)
        return ToolResult("\n".join(lines))

    def _notes(self, walker: Walker, truncated: bool) -> list[str]:
        """Say what the list leaves out."""
        notes = []
        if truncated:
            notes.append(
                f"[Truncated: only the first {self.max_entries} entries are shown. "
                "To see more, list a subfolder or use a smaller depth.]"
            )
        if walker.hidden:
            notes.append(f"[Hidden items omitted: {walker.hidden}]")
        notes.extend(
            f"[{_path_text(folder, is_folder=True)} could not be opened.]"
            for folder in walker.unreadable
        )
        return notes

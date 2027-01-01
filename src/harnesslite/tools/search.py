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
            folder_check = self._paths.check(str(folder))
            # The folder may have been replaced by a link since it was listed.
            if folder_check.status != "ok":
                self.unreadable.append(folder)
                continue
            real_folder = folder_check.real
            try:
                names = sorted(os.listdir(real_folder))
            except OSError:
                if folder == start:
                    raise
                self.unreadable.append(folder)
                continue
            for name in names:
                await asyncio.sleep(0)  # lets Ctrl+C stop a long walk
                path = folder / name
                check = self._paths.check(str(path))
                if check.status == "hidden":
                    self.hidden += 1
                if check.status != "ok":
                    continue
                is_folder = os.path.isdir(check.real)  # never raises
                if is_folder and name in SKIPPED_FOLDERS:
                    continue
                yield Entry(path, is_folder)
                # Comparing paths also recognizes Windows junctions. Linked folders
                # are not entered, because they could lead back here.
                is_link = check.real != real_folder / name
                if is_folder and not is_link and level < depth:
                    folders.append((path, level + 1))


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
        if truncated:
            lines.append(
                f"[Truncated: only the first {self.max_entries} entries are shown. "
                "To see more, list a subfolder or use a smaller depth.]"
            )
        if walker.hidden:
            lines.append(f"[Hidden items omitted: {walker.hidden}]")
        for folder in walker.unreadable:
            lines.append(f"[{_path_text(folder, is_folder=True)} could not be opened.]")
        return ToolResult("\n".join(lines))

"""The tools the model can use."""

from harnesslite.paths import ProjectPaths
from harnesslite.tools.base import PreparedCall, Tool, ToolError
from harnesslite.tools.bash import Bash
from harnesslite.tools.files import EditFile, ReadFile, WriteFile
from harnesslite.tools.process import BASH_MISSING, find_bash
from harnesslite.tools.search import FindFiles, ListDirectory, SearchText
from harnesslite.types import Limits

__all__ = [
    "BASH_MISSING",
    "PreparedCall",
    "Tool",
    "ToolError",
    "build_tools",
    "find_bash",
]


def build_tools(paths: ProjectPaths, limits: Limits) -> list[Tool]:
    return [
        ReadFile(paths, limits),
        ListDirectory(paths, limits),
        FindFiles(paths, limits),
        SearchText(paths, limits),
        WriteFile(paths),
        EditFile(paths),
        Bash(limits),
    ]

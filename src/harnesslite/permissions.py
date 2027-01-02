"""Decides whether a tool call is allowed. Never prompts."""

from harnesslite.paths import ProjectPaths
from harnesslite.types import Decision, ToolRequest

# Kept apart from the tools, so that a new tool is denied until it is added here.
READ_TOOLS = frozenset({"read_file", "list_directory", "find_files"})

DENIALS = {
    "hidden": "blocked by policy",
    "outside": "blocked by policy: the path is outside the project",
    "invalid": "blocked by policy: the path is not valid",
}


class Permissions:
    def __init__(self, paths: ProjectPaths) -> None:
        self._paths = paths

    def decide(self, request: ToolRequest) -> Decision:
        if request.tool not in READ_TOOLS:
            return Decision("deny", "blocked by policy: the tool has no permission")
        status = self._paths.check(request.path).status
        if status != "ok":
            return Decision("deny", DENIALS[status])
        return Decision("allow")

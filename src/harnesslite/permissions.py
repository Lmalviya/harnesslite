"""Decides whether a tool call is allowed. Never prompts."""

from typing import Literal

from harnesslite.paths import PathStatus, ProjectPaths
from harnesslite.types import Decision, ToolRequest

# Kept apart from the tools, so that a new tool is denied until it is added here.
TOOL_RULES: dict[str, Literal["allow", "ask"]] = {
    "read_file": "allow",
    "list_directory": "allow",
    "find_files": "allow",
    "search_text": "allow",
    "write_file": "ask",
    "edit_file": "ask",
}

DENIALS = {
    "hidden": "blocked by policy",
    "outside": "blocked by policy: the path is outside the project",
    "invalid": "blocked by policy: the path is not valid",
}


class Permissions:
    def __init__(self, paths: ProjectPaths, user_present: bool) -> None:
        self._paths = paths
        self._user_present = user_present

    def decide(self, request: ToolRequest) -> Decision:
        rule = TOOL_RULES.get(request.tool)
        if rule is None:
            return Decision("deny", "blocked by policy: the tool has no permission")
        status = self._path_status(request)
        if status != "ok":
            return Decision("deny", DENIALS[status])
        if rule == "allow":
            return Decision("allow")
        if self._paths.check(request.path).protected:
            return Decision("deny", "blocked by policy: the file is protected")
        if not self._user_present:
            return Decision("deny", "blocked by policy: no user is present to approve")
        return Decision("ask")

    def _path_status(self, request: ToolRequest) -> PathStatus:
        status = self._paths.check(request.path).status
        if status != "ok" or request.tool != "find_files":
            return status
        # find_files searches every spelling, so one that is blocked denies the call.
        for path in self._paths.spellings(request.path).paths:
            status = self._paths.check(str(path)).status
            if status != "ok":
                return status
        return "ok"

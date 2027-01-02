"""Decides whether a tool call is allowed. Never prompts."""

from typing import Literal

from harnesslite.commands import (
    TooManyNamesError,
    UnreadableCommandError,
    read_command,
)
from harnesslite.paths import PathStatus, ProjectPaths, TooManyMatchesError
from harnesslite.types import Decision, ToolRequest

# Kept apart from the tools, so that a new tool is denied until it is added here.
TOOL_RULES: dict[str, Literal["allow", "ask"]] = {
    "read_file": "allow",
    "list_directory": "allow",
    "find_files": "allow",
    "search_text": "allow",
    "write_file": "ask",
    "edit_file": "ask",
    "bash": "ask",
}

DENIALS = {
    "hidden": "blocked by policy",
    "outside": "blocked by policy: the path is outside the project",
    "invalid": "blocked by policy: the path is not valid",
}
NO_USER = "blocked by policy: no user is present to approve"
TOO_MANY_NAMES = (
    "blocked by policy: the wildcard or list covers too many names to check. "
    "Use a narrower one"
)
RECURSIVE_SEARCH = (
    "blocked by policy: this search may read hidden files. "
    "Use search_text, which skips them"
)


class Permissions:
    def __init__(self, paths: ProjectPaths, user_present: bool) -> None:
        self._paths = paths
        self._user_present = user_present

    def decide(self, request: ToolRequest) -> Decision:
        rule = TOOL_RULES.get(request.tool)
        if rule is None:
            return Decision("deny", "blocked by policy: the tool has no permission")
        if request.tool == "bash":
            return self._decide_command(request.target)
        return self._decide_path(request, rule)

    def _decide_path(
        self, request: ToolRequest, rule: Literal["allow", "ask"]
    ) -> Decision:
        status = self._path_status(request)
        if status != "ok":
            return Decision("deny", DENIALS[status])
        if rule == "allow":
            return Decision("allow")
        if self._paths.check(request.target).protected:
            return Decision("deny", "blocked by policy: the file is protected")
        if not self._user_present:
            return Decision("deny", NO_USER)
        return Decision("ask")

    def _decide_command(self, command: str) -> Decision:
        try:
            reason = self._find_hidden(command)
        except (TooManyMatchesError, TooManyNamesError):
            reason = TOO_MANY_NAMES
        except UnreadableCommandError as error:
            reason = f"blocked by policy: {error}"
        if reason:
            return Decision("deny", reason)
        if not self._user_present:
            return Decision("deny", NO_USER)
        return Decision("deny", "commands cannot run yet")

    def _find_hidden(self, command: str) -> str | None:
        """Return why the command may not run, or None if it names nothing hidden."""
        parts = read_command(command)
        paths = self._paths
        if any(paths.word_is_hidden(w.pattern, w.folder) for w in parts.words):
            return DENIALS["hidden"]
        if any(
            paths.search_reaches_hidden(s.targets, s.folder) for s in parts.searches
        ):
            return RECURSIVE_SEARCH
        return None

    def _path_status(self, request: ToolRequest) -> PathStatus:
        status = self._paths.check(request.target).status
        if status != "ok" or request.tool != "find_files":
            return status
        # find_files searches every spelling, so one that is blocked denies the call.
        for path in self._paths.spellings(request.target).paths:
            status = self._paths.check(str(path)).status
            if status != "ok":
                return status
        return "ok"

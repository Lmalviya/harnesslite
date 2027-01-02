"""Decides whether a tool call is allowed. Never prompts."""

import os
import re
import shlex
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
    "bash": "ask",
}

DENIALS = {
    "hidden": "blocked by policy",
    "outside": "blocked by policy: the path is outside the project",
    "invalid": "blocked by policy: the path is not valid",
}
NO_USER = "blocked by policy: no user is present to approve"

# Characters that separate words in bash. A backtick starts or ends a command.
OPERATORS = "();<>|&`"
SEPARATORS = re.compile(rf"[\s{re.escape(OPERATORS)}]+")
CURRENT_FOLDER = re.compile(r"\$\(pwd\)|\$PWD\b|\$\{PWD\}")
HOME_FOLDER = re.compile(r"\$HOME\b|\$\{HOME\}")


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
        words = _words_and_folders(command)
        if any(self._paths.word_is_hidden(word, folder) for word, folder in words):
            return Decision("deny", DENIALS["hidden"])
        if not self._user_present:
            return Decision("deny", NO_USER)
        return Decision("deny", "commands cannot run yet")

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


def _words_and_folders(command: str) -> set[tuple[str, str]]:
    """Return each word with the folder that an earlier "cd" changed to."""
    found = set()
    folder = ""
    previous = ""
    for word in _command_words(command):
        found.add((word, folder))
        if previous == "cd" and word.strip(OPERATORS):
            folder = os.path.join(folder, os.path.expanduser(word))
        previous = word
    return found


def _command_words(command: str) -> list[str]:
    """Return the words of a command, also those inside quotes that hold commands."""
    words: list[str] = []
    texts = [command]
    for text in texts:  # grows while it is read
        new_words = _split(text)
        words += new_words
        texts += [w for w in new_words if _may_hold_commands(w) and w not in texts]
    return words


def _may_hold_commands(word: str) -> bool:
    # Two apostrophes in comments look like one quote around the lines between them.
    return "$(" in word or "`" in word or "\n" in word


def _split(command: str) -> list[str]:
    """Split a command into words roughly as bash does."""
    command = _simplify(command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace_split = True
    lexer.commenters = ""  # a "#" can also be part of a word
    try:
        return list(lexer)
    except ValueError:  # a quote is not closed, such as in "# don't"
        unquoted = re.sub("[\"']", "", command)
        # bash drops a backslash, but it can also be part of a Windows path.
        return SEPARATORS.split(unquoted) + SEPARATORS.split(unquoted.replace("\\", ""))


def _simplify(command: str) -> str:
    """Replace bash syntax that shlex does not know."""
    command = command.replace("\\\n", "")  # bash joins such lines
    command = CURRENT_FOLDER.sub(".", command)
    command = HOME_FOLDER.sub("~", command)
    return re.sub("\\$(?=[\"'])", "", command)  # $'a' and $"a" are quotes too

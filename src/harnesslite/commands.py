"""Reads a bash command into the names and searches in it.

It knows a limited set of forms, and refuses every other form.
"""

import getopt
import glob
import os
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import takewhile

import bracex
import tree_sitter_bash
from tree_sitter import Language, Node, Parser

from harnesslite.paths import unescape

BASH = Language(tree_sitter_bash.language())
MAX_LIST = 1000  # names from one list in braces, such as "{1..9}"

# Programs that run the program named in their arguments.
LAUNCHERS = {
    *("sudo", "env", "xargs", "time", "timeout", "nice", "nohup", "busybox"),
    *("setsid", "stdbuf"),
    *("command", "builtin", "exec"),
}
# A number, an option or a variable before the name of that program.
LAUNCHER_ARGUMENT = re.compile(r"-.*|[\d.]+[smhd]?|\w+=.*")
FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir"}
UNKNOWN_FILES = ("{}",)  # find writes the names it found in this place
UNCHECKED_BUILTINS = {"eval", "pushd", "popd", "shopt"}

SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
# As for getopt: a ":" or "=" means that a value follows.
SHELL_OPTIONS = "abcefhiklmnprstuvxBCDEHPTo:O:"
SHELL_LONG_OPTIONS = (
    *("debugger", "dump-po-strings", "dump-strings", "help", "init-file=", "login"),
    *("noediting", "noprofile", "norc", "posix", "rcfile=", "restricted", "verbose"),
    "version",
)
# Not a script file: an option, "-" for the input, or a device such as /dev/stdin.
NO_SCRIPT = re.compile(r"[-+].*|/dev/.*|\$_")
GREPS = {"grep", "egrep", "fgrep", "rgrep"}
# What GNU and BSD grep accept.
GREP_OPTIONS = "EFGHILOPRSTUVZabchilnopqrsuvwxyz0123456789A:B:C:D:d:e:f:m:"
GREP_LONG_OPTIONS = (
    *("after-context=", "basic-regexp", "before-context=", "binary", "binary-files="),
    *("byte-offset", "context=", "count", "dereference-recursive", "devices="),
    *("directories=", "exclude=", "exclude-dir=", "exclude-from=", "extended-regexp"),
    *("file=", "files-with-matches", "files-without-match", "fixed-strings", "help"),
    *("ignore-case", "include=", "include-dir=", "initial-tab", "invert-match"),
    *("label=", "line-buffered", "line-number", "line-regexp", "max-count="),
    *("no-filename", "no-ignore-case", "no-messages", "null", "null-data"),
    *("only-matching", "perl-regexp", "quiet", "recursive", "regexp=", "silent"),
    *("text", "version", "with-filename", "word-regexp"),
)
GREP_COLOR = re.compile("--colou?r(=.*)?")  # its value is optional, unlike in getopt
RECURSIVE_OPTIONS = {"-r", "-R", "--recursive", "--dereference-recursive"}
PATTERN_OPTIONS = {"-e", "-f", "--regexp", "--file"}
# They let git grep read files that git does not track. Git accepts shorter forms.
GIT_UNTRACKED = ("--no-i", "--unt")

# What stands for a folder. Any other variable stays as it is written.
FOLDERS = {
    **{"$PWD": ".", "${PWD}": ".", "$(pwd)": ".", "`pwd`": "."},
    **{"$HOME": "~", "${HOME}": "~"},
}
UNKNOWN_OUTPUT = "$_"  # stands for what a command inside the word prints

WORDS = {
    *("word", "string", "raw_string", "ansi_c_string", "concatenation", "number"),
    *("simple_expansion", "expansion", "brace_expression", "extglob_pattern", "regex"),
}
SUBSTITUTIONS = {"command_substitution", "process_substitution"}
WORD_OVER_TWO_LINES = re.compile(r"\S\\\r?\n\S")
PARTS_IN_TEXT = re.compile(r"[^\s()<>|&;`\"']+")

# Quoted characters that would mean something without quotes are moved to code
# points that no file name uses, until lists in braces are expanded.
SPECIAL = "*?[]{},\\"
MARKS = {ord(char): 0xE000 + ord(char) for char in SPECIAL}
UNMARKS = {mark: chr(char) for char, mark in MARKS.items()}


UNREADABLE = (
    "the command could not be fully read. Check its quotes, or write it more simply"
)
ONE_CD = (
    'cd is allowed only once, at the start, as in "cd folder && ...". '
    "Send the rest as separate commands"
)
BUILTIN = (
    "eval, pushd, popd and shopt cannot be checked. Write the command without them"
)
SHELL_INPUT = (
    "a shell must get its commands from a file or after -c. "
    "Otherwise they cannot be checked"
)
ESCAPES = "a backslash inside $'...' cannot be checked. Use other quotes"
JOINED_WORD = (
    "a word split over two lines cannot be checked. Put a space before the backslash"
)


class UnreadableCommandError(Exception):
    """The command has a form that is not known. Says how to write it instead."""


class TooManyNamesError(Exception):
    """A list in braces stands for too many names."""


@dataclass(frozen=True)
class Word:
    pattern: str  # as for glob, so a quoted "*" is written as "[*]"
    folder: str  # where a "cd" at the start changed to, also as a pattern


@dataclass(frozen=True)
class Search:
    """A recursive grep."""

    targets: tuple[str, ...]  # patterns. Empty for the folder itself
    folder: str


@dataclass(frozen=True)
class Program:
    arguments: Sequence[str]  # starting with its name
    files: tuple[str, ...] = ()  # what find or xargs adds, as patterns


@dataclass(frozen=True)
class CommandParts:
    words: frozenset[Word]
    searches: tuple[Search, ...]


def read_command(command: str) -> CommandParts:
    reader = _Reader()
    reader.read(command)
    return CommandParts(frozenset(reader.words), tuple(reader.searches))


class _Reader:
    """Collects the names and searches in a command, which starts in a folder."""

    def __init__(self, folder: str = "") -> None:
        self.words: set[Word] = set()
        self.searches: list[Search] = []
        self._folder = folder
        self._first_cd: int | None = None
        self._late_arguments: dict[int, list[Node]] = {}  # by command

    def read(self, text: str) -> None:
        root = _parse(text)
        first = _first_command(root)
        folder = _cd_folder(first) if first else None
        if first and folder is not None:
            self._first_cd = first.id
            # bash also shortens ".." by text, so that it leaves a link again.
            folder = os.path.normpath(os.path.join(self._folder, folder))
            self._folder = folder.replace(os.sep, "/")
        self._visit(root)

    def _visit(self, node: Node) -> None:
        if node.type == "command":
            self._visit_command(node)
        elif node.type == "heredoc_body":
            self._visit_substitutions(node)
            for part in PARTS_IN_TEXT.findall(_text(node)):
                self.words.add(Word(glob.escape(part), self._folder))
        elif node.type in WORDS:
            self._add_word(node)
        else:
            self._find_late_arguments(node)
            self._visit_children(node)

    def _visit_children(self, node: Node) -> None:
        for child in node.named_children:
            self._visit(child)

    def _find_late_arguments(self, node: Node) -> None:
        """Give the words after a redirect, as in "grep 2>x -r .", to their command."""
        body = node.child_by_field_name("body")
        if node.type != "redirected_statement" or body is None:
            return
        while body.type != "command" and body.named_children:
            body = body.named_children[-1]
        self._late_arguments[body.id] = [
            word
            for redirect in node.children_by_field_name("redirect")
            for word in redirect.children_by_field_name("destination")[1:]
        ]

    def _visit_command(self, node: Node) -> None:
        arguments: list[str] = []
        others = []
        for child in node.named_children:
            if child.type == "command_name":
                arguments += self._add_word(child.named_children[0])
            elif child.type in WORDS | SUBSTITUTIONS:
                arguments += self._add_word(child)
            else:
                others.append(child)
        for child in self._late_arguments.get(node.id, []):
            arguments += self._add_word(child)
        if node.id != self._first_cd:
            self._read_program(arguments)
        for child in others:
            self._visit(child)

    def _add_word(self, node: Node) -> list[str]:
        """Record a word, and return the patterns that bash makes of it."""
        self._visit_substitutions(node)
        patterns = _patterns(node)
        self.words |= {Word(pattern, self._folder) for pattern in patterns}
        return patterns

    def _visit_substitutions(self, node: Node) -> None:
        if node.type in SUBSTITUTIONS:
            self._visit(node)
            return
        for child in node.named_children:
            if node.type == "expansion" and child.type in WORDS:
                self._add_word(child)  # the other value, as in ${name:-value}
            else:
                self._visit_substitutions(child)

    def _read_program(self, arguments: Sequence[str]) -> None:
        for program in _started_programs(Program(arguments)):
            name = _program_name(program.arguments[0])
            if name == "cd":
                raise UnreadableCommandError(ONE_CD)
            if name in UNCHECKED_BUILTINS:
                raise UnreadableCommandError(BUILTIN)
            self._read_shell(name, program.arguments[1:])
            self._read_search(name, program)

    def _read_search(self, name: str, program: Program) -> None:
        if name in GREPS and program.files:
            self.searches.append(Search(program.files, self._folder))
        if name in GREPS or name == "git":
            targets = _search_targets(name, program.arguments[1:])
        else:
            targets = _targets_for_other_program(program.arguments[1:])
        if targets is not None:
            self.searches.append(Search(tuple(targets), self._folder))

    def _read_shell(self, name: str, arguments: Sequence[str]) -> None:
        if name in SHELLS:
            script = _shell_script(arguments)
        elif name in ("source", ".") and any(map(NO_SCRIPT.fullmatch, arguments[:1])):
            raise UnreadableCommandError(SHELL_INPUT)
        else:
            script = _script_for_other_program(arguments)
        if script is not None:
            inner = _Reader(self._folder)
            inner.read(script)
            self.words |= inner.words
            self.searches += inner.searches


def _parse(text: str) -> Node:
    if WORD_OVER_TWO_LINES.search(text):
        raise UnreadableCommandError(JOINED_WORD)
    try:
        root = Parser(BASH).parse(text.encode()).root_node
    except UnicodeEncodeError:
        raise UnreadableCommandError(UNREADABLE) from None
    if root.has_error:
        raise UnreadableCommandError(UNREADABLE)
    return root


def _first_command(root: Node) -> Node | None:
    """Return the first command, if everything else runs after it in the same shell."""
    statements = [child for child in root.children if child.type != "comment"]
    runs_in_background = len(statements) > 1 and statements[1].type == "&"
    if not statements or runs_in_background:
        return None
    node = statements[0]
    while node.type in ("list", "redirected_statement"):
        if node.type == "list" and node.children[1].type != "&&":
            return None
        node = node.children[0]
    return node if node.type == "command" else None


def _cd_folder(command: Node) -> str | None:
    """Return the folder of a plain "cd folder", or None for anything else."""
    name, *others = command.named_children
    if _text(name) != "cd" or len(others) != 1:
        return None
    folders = _patterns(others[0])
    folder = os.path.expanduser(folders[0])
    is_plain = glob.escape(unescape(folder)) == folder and "$" not in folder
    if len(folders) > 1 or not is_plain or folder.startswith("-"):
        return None
    return folder


def _started_programs(program: Program) -> Iterator[Program]:
    """Return the program itself, or else the programs that it starts."""
    arguments = program.arguments
    name = _program_name(arguments[0]) if arguments else ""
    only_looks_up = name == "command" and arguments[1:2] in (["-v"], ["-V"])
    if not arguments or only_looks_up:
        return
    if name in LAUNCHERS:
        files = UNKNOWN_FILES if name == "xargs" else program.files
        yield from _started_programs(Program(_launched_program(arguments[1:]), files))
    elif name == "find":
        for started in _programs_in_find(arguments):
            yield from _started_programs(started)
    else:
        yield program


def _programs_in_find(arguments: Sequence[str]) -> Iterator[Program]:
    # The folders come before the first condition.
    folders = takewhile(lambda a: not a.startswith(("-", "(", "!")), arguments[1:])
    searched = tuple(folders) or (".",)
    for index, argument in enumerate(arguments):
        if argument in FIND_ACTIONS:
            own = takewhile(lambda a: a not in (";", "+"), arguments[index + 1 :])
            started = list(own)
            gets_files = any("{}" in word for word in started)
            yield Program(started, searched if gets_files else ())


def _launched_program(arguments: Sequence[str]) -> Sequence[str]:
    """Skip the options of a launcher, as in "sudo -u me bash"."""
    known = SHELLS | GREPS | LAUNCHERS | UNCHECKED_BUILTINS | {"cd", "find"}
    follows_option = False
    for index, argument in enumerate(arguments):
        is_option = LAUNCHER_ARGUMENT.fullmatch(argument) is not None
        # After an option, an unknown word can be its value.
        is_program = _program_name(argument) in known or not follows_option
        if is_program and not is_option:
            return arguments[index:]
        follows_option = is_option
    return []


def _shell_script(arguments: Sequence[str]) -> str | None:
    """Return the command after -c, or None if the shell runs a script file."""
    try:
        found, rest = getopt.getopt(
            list(arguments), SHELL_OPTIONS, list(SHELL_LONG_OPTIONS)
        )
    except getopt.GetoptError:
        raise UnreadableCommandError(UNREADABLE) from None
    options = {option for option, _ in found}
    if options & {"--version", "--help"}:
        return None
    # In "-oc name", bash takes the next word as the value, unlike getopt.
    values_are_words = all(value in arguments for _, value in found if value)
    has_script = bool(rest) and not NO_SCRIPT.fullmatch(rest[0])
    if "-s" in options or not values_are_words or not has_script:
        raise UnreadableCommandError(SHELL_INPUT)
    return unescape(rest[0]) if "-c" in options else None


def _script_for_other_program(arguments: Sequence[str]) -> str | None:
    """Return the command in, for example, docker exec app bash -c "ls"."""
    for index, argument in enumerate(arguments):
        if _program_name(argument) in SHELLS:
            try:
                return _shell_script(arguments[index + 1 :])
            except UnreadableCommandError:
                return None  # only a word, as in "apt install bash"
    return None


def _targets_for_other_program(arguments: Sequence[str]) -> Sequence[str] | None:
    """Return what is searched in, for example, uv run grep -r KEY src."""
    for index, argument in enumerate(arguments):
        name = _program_name(argument)
        if name in GREPS:
            try:
                return _search_targets(name, arguments[index + 1 :])
            except UnreadableCommandError:
                return None  # only a word, as in "rg grep --type py"
    return None


def _search_targets(name: str, arguments: Sequence[str]) -> Sequence[str] | None:
    """Return what a program searches, or None if it does not search folders."""
    if name == "git":
        reads_all = any(word.startswith(GIT_UNTRACKED) for word in arguments)
        return [] if "grep" in arguments and reads_all else None
    found, targets = _grep_options(arguments)
    options = {option for option, _ in found}
    searches_folders = ("-d", "recurse") in found or (
        "--directories",
        "recurse",
    ) in found
    is_recursive = searches_folders or bool(options & RECURSIVE_OPTIONS)
    if name != "rgrep" and not is_recursive:
        return None
    # Without such an option, the first word is the text to find.
    return targets if options & PATTERN_OPTIONS else targets[1:]


def _grep_options(arguments: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    words = [word for word in arguments if not GREP_COLOR.fullmatch(word)]
    try:
        return getopt.gnu_getopt(words, GREP_OPTIONS, GREP_LONG_OPTIONS)
    except getopt.GetoptError:
        raise UnreadableCommandError(UNREADABLE) from None


def _program_name(pattern: str) -> str:
    name = pattern.rsplit("/", maxsplit=1)[-1]
    return name.lower().removesuffix(".exe")


def _patterns(node: Node) -> list[str]:
    word = _marked(node)
    names = [word]
    if "{" in word:
        try:
            names = list(bracex.expand(word, limit=MAX_LIST))
        except bracex.ExpansionLimitException:
            raise TooManyNamesError from None
    patterns = [_to_pattern(name) for name in names]
    if any("[:" in pattern for pattern in patterns):  # a class that glob does not know
        raise UnreadableCommandError(UNREADABLE)
    return patterns


def _to_pattern(marked: str) -> str:
    return "".join(
        glob.escape(UNMARKS[ord(char)]) if ord(char) in UNMARKS else char
        for char in marked
    )


def _text(node: Node) -> str:
    return (node.text or b"").decode()


def _quote(text: str) -> str:
    return text.translate(MARKS)


def _marked(node: Node) -> str:
    """Return a word without its quotes, with the quoted special characters marked."""
    text = _text(node)
    if text in FOLDERS:
        return FOLDERS[text]
    if node.type in ("string", "concatenation"):
        return _marked_parts(node)
    if node.type in SUBSTITUTIONS:
        return UNKNOWN_OUTPUT
    if node.type == "ansi_c_string" and "\\" in text:
        raise UnreadableCommandError(ESCAPES)
    if node.type in ("raw_string", "ansi_c_string"):
        return _quote(text[text.index("'") + 1 : -1])
    if node.type in ("simple_expansion", "expansion", "regex"):
        return _quote(text)
    return _unquote_plain(text)


def _marked_parts(node: Node) -> str:
    if node.type == "string":
        return _join_parts(node, _unquote_double).removeprefix('"').removesuffix('"')
    return _join_parts(node, _unquote_plain)


def _join_parts(node: Node, unquote: Callable[[str], str]) -> str:
    """Join the parts of a word. The text between them has no node of its own."""
    source = node.text or b""
    parts = []
    end = 0
    for child in node.named_children:
        if child.type == "string_content":
            continue
        start = child.start_byte - node.start_byte
        parts += [unquote(source[end:start].decode()), _marked(child)]
        end = child.end_byte - node.start_byte
    return "".join([*parts, unquote(source[end:].decode())])


def _unquote_plain(text: str) -> str:
    return re.sub(r"\\(.)", lambda match: _quote(match[1]), text, flags=re.DOTALL)


def _unquote_double(text: str) -> str:
    return _quote(re.sub(r'\\([$`"\\])', r"\1", text))

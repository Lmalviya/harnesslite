"""Decides where a path really leads and whether the agent may use it."""

import glob
import os
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from itertools import pairwise
from pathlib import Path
from typing import Literal

# Compared with every file and folder name in a path, in lower case.
HIDDEN_NAMES = (
    *(".env", ".env.*", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks"),
    *("*.keystore", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc"),
    *("_netrc", ".pgpass", ".pypirc", ".npmrc", ".git-credentials"),
    *("credentials.json", "service-account*.json", "secrets.toml"),
    *("*.tfvars", "*.tfstate"),
    *(".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"),
)
VISIBLE_NAMES = (".env.example", ".env.sample", ".env.template")
WINDOWS_DEVICES = (
    *("con", "prn", "aux", "nul", "conin$", "conout$"),
    *("com[0-9¹²³]", "lpt[0-9¹²³]"),
)
IGNORE_FILE = ".harnessignore"
BRACKETS = re.compile(r"\[[!^]?\]?[^]]*\]")  # such as "[a-c]" or "[^a]"
WORD_PARTS = re.compile("[=@:,]")  # what can join a path to other text
GIT_BASH_DRIVE = re.compile(r"^/([A-Za-z])(?=[/\\]|$)")
WILDCARD = re.compile(r"[*?\[]")
FOLDER_AND_BACK = re.compile(r"[^/.][^/]*/+\.\.(/|$)")  # such as "build/.."
ESCAPED = re.compile(r"\[([*?\[])\]")  # what glob.escape makes of a special character
MAX_MATCHES = 2000  # for one wildcard, so that a wide one does not take minutes
MAX_SEARCHED = 20_000  # files and folders, before a search counts as too large

PathStatus = Literal["ok", "outside", "hidden", "invalid"]


class IgnoreFileError(Exception):
    """.harnessignore cannot be used, so its files would not be hidden."""


class TooManyMatchesError(Exception):
    """A wildcard covers too many names to check each of them."""


@dataclass(frozen=True)
class IgnoreRule:
    parts: tuple[str, ...]  # patterns for one name each, or "**" for any folders
    folders_only: bool
    hides: bool  # False for a rule that starts with "!"


@dataclass(frozen=True)
class PathCheck:
    status: PathStatus
    real: Path
    protected: bool = False  # may be read, but not created or changed


@dataclass(frozen=True)
class Spellings:
    """The paths on disk that differ from a given path only in how accents are stored.

    A path that is blocked partway ends at the blocked folder.
    """

    paths: tuple[Path, ...]
    unreadable: Path | None = None  # the first folder that could not be searched


def check_start_dir(cwd: Path, home: Path) -> str | None:
    """Return why harnesslite must not start in this folder, or None."""
    cwd, home = cwd.resolve(), home.resolve()
    if cwd == Path(cwd.anchor):
        return f"{cwd} is the root of a drive or file system."
    # samefile also recognizes a different spelling of the same folder.
    if any(p.exists() and p.samefile(cwd) for p in (home, *home.parents)):
        return f"{cwd} is your home folder or a folder above it."
    return None


class ProjectPaths:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        # Read only once, so that a later change cannot reveal files.
        self._ignore_rules = _parse_rules(_read_ignore_file(self._root / IGNORE_FILE))
        # .harnessignore can be a link, and changing its target changes the rules.
        self._ignore_target = _normalize_all((self._root / IGNORE_FILE).resolve())

    def check(self, raw: str) -> PathCheck:
        written = self._root / raw
        # Resolving a network path contacts its host, so refuse other hosts first.
        if self._is_on_other_host(written):
            return PathCheck("outside", written)
        try:
            real = written.resolve()
            written_parts = self._parts_below_root(written)
            tidy_parts = self._parts_below_root(Path(os.path.normpath(written)))
        except (OSError, ValueError, RuntimeError):  # such as a link loop
            return PathCheck("invalid", written)
        if any(_is_invalid_name(part) for part in written_parts):
            return PathCheck("invalid", real)
        if not real.is_relative_to(self._root):
            return PathCheck("outside", real)
        if self._is_hidden_here(written_parts, tidy_parts, real):
            return PathCheck("hidden", real)
        return PathCheck("ok", real, self._is_protected(real))

    def _is_on_other_host(self, path: Path) -> bool:
        is_network_path = path.drive.startswith("\\\\")
        return is_network_path and path.drive.casefold() != self._root.drive.casefold()

    def word_is_hidden(self, pattern: str, folder: str = "") -> bool:
        """Whether a word of a command names a hidden file, in or outside the project.

        Both are patterns as for glob. The name can start from the project folder or
        from the given folder.
        """
        word, plain_folder = unescape(pattern), unescape(folder)
        if any(self._is_hidden_part(part, plain_folder) for part in _word_parts(word)):
            return True
        if _has_wildcard(pattern) and self._is_uncertain(folder, pattern):
            return True
        # bash replaces wildcards only in a whole word.
        locations = _locations(pattern, folder)
        wildcards = [name for name in locations if _has_wildcard(name)]
        return any(self._matches_hidden(wildcard) for wildcard in wildcards)

    def search_reaches_hidden(self, targets: Sequence[str], folder: str) -> bool:
        """Whether a recursive search in a folder may read a hidden file.

        All are patterns. Without targets, it searches the folder itself.
        """
        return any(self._target_reaches_hidden(t, folder) for t in targets or ["."])

    def _target_reaches_hidden(self, target: str, folder: str) -> bool:
        if self._is_uncertain(folder, target):
            return True
        location = _windows_path(os.path.join(folder, os.path.expanduser(target)))
        # What a variable, or "{}" in a find command, stands for is not known.
        is_unknown = "$" in target or "{}" in target
        if is_unknown or self._is_on_other_host(self._root / location):
            return True
        return any(self._contains_hidden(name) for name in self._find(location))

    def _is_uncertain(self, folder: str, pattern: str) -> bool:
        """Whether a pattern may lead elsewhere when the command runs."""
        location = _windows_path(folder)
        if self._is_on_other_host(self._root / location):
            return True
        folders = [self._root / name for name in self._find(location)]
        if not folders or not all(folder.is_dir() for folder in folders):
            return True  # "cd" fails, so bash stays in the project folder
        # An earlier command can create the folder before "..".
        return FOLDER_AND_BACK.search(pattern) is not None

    def _contains_hidden(self, name: str) -> bool:
        start = self.check(name).real
        is_inside = start.is_relative_to(self._root)
        base = self._root if is_inside else start.parent
        searched = 0
        for folder, folders, files in os.walk(start):
            searched += len(folders) + len(files)
            if searched > MAX_SEARCHED:
                return True  # too large to be sure
            paths = [Path(folder, name) for name in folders + files]
            # Only names, because resolving every path would take seconds.
            if any(self._has_hidden_name(path, base) for path in paths):
                return True
        return False

    def _has_hidden_name(self, path: Path, base: Path) -> bool:
        parts = path.relative_to(base).parts
        if _is_hidden(parts):
            return True
        if not path.is_relative_to(self._root):
            return False
        return self._is_ignored(path.relative_to(self._root).parts, path.is_dir())

    def _matches_hidden(self, pattern: str) -> bool:
        if self._is_on_other_host(self._root / pattern):
            return True  # not looked up, because that would contact the host
        return any(self._is_hidden_name(name) for name in self._find(pattern))

    def _find(self, pattern: str) -> list[str]:
        """Return the paths on disk that a name with or without wildcards matches."""
        path = Path(pattern)
        found = [path.anchor]
        for part in path.relative_to(path.anchor).parts:
            part_pattern = BRACKETS.sub(_negate_for_fnmatch, part)
            longer: list[str] = []
            for folder in found:
                names = glob.glob(part_pattern, root_dir=self._root / folder)
                longer += [os.path.join(folder, name) for name in names]
                if len(longer) > MAX_MATCHES:
                    raise TooManyMatchesError
            found = longer
        return found

    def _is_hidden_part(self, part: str, folder: str) -> bool:
        names = _locations(part, folder)
        hidden_names = [name for name in names if self._is_hidden_name(name)]
        if " " in part:  # may be a sentence that only ends like a hidden name
            return any(self._may_exist(name) for name in hidden_names)
        return bool(hidden_names)

    def _is_hidden_name(self, name: str) -> bool:
        check = self.check(name)
        if check.status == "ok":
            return False
        is_hidden = check.status == "hidden" or _is_hidden(Path(name).parts)
        if check.status == "outside":
            is_hidden = is_hidden or _is_hidden(check.real.parts)
        return is_hidden

    def _may_exist(self, name: str) -> bool:
        path = self._root / name
        # Looking up a network path would contact its host.
        return self._is_on_other_host(path) or os.path.lexists(path)

    def spellings(self, raw: str) -> Spellings:
        """Find a relative path on disk, name by name and case-sensitively."""
        found = Spellings((Path(),))
        for part in Path(compose_accents(raw)).parts:
            longer = self._spell_next(found.paths, part)
            found = Spellings(longer.paths, found.unreadable or longer.unreadable)
        return found

    def _spell_next(self, folders: Sequence[Path], part: str) -> Spellings:
        paths: list[Path] = []
        unreadable = None
        for folder in folders:
            try:
                paths.extend(self._spellings_in(folder, part))
            except OSError:
                unreadable = unreadable or folder
        return Spellings(tuple(paths), unreadable)

    def _spellings_in(self, folder: Path, part: str) -> list[Path]:
        check = self.check(str(folder))
        if check.status != "ok":
            return [folder]  # not opened, so that the caller can deny it
        if not os.path.isdir(check.real):
            return []
        return [folder / name for name in _names_like(check.real, part)]

    def _is_protected(self, real: Path) -> bool:
        """Whether writing here would create or change .harnessignore."""
        names = [_normalize(part) for part in real.relative_to(self._root).parts]
        # A path below it counts too, because writing there would create a folder.
        return names[:1] == [IGNORE_FILE] or _normalize_all(real) == self._ignore_target

    def _is_hidden_here(
        self, written_parts: Sequence[str], tidy_parts: tuple[str, ...], real: Path
    ) -> bool:
        """Whether a built-in name or .harnessignore hides a path in the project."""
        real_parts = real.relative_to(self._root).parts
        if _is_hidden(written_parts) or _is_hidden(real_parts):
            return True
        is_folder = os.path.isdir(real)
        # A set, because both are usually the same path.
        return any(self._is_ignored(p, is_folder) for p in {tidy_parts, real_parts})

    def _parts_below_root(self, path: Path) -> tuple[str, ...]:
        # Folders above the project do not count, even if their names are hidden.
        if path.is_relative_to(self._root):  # saves resolving every folder above
            return path.relative_to(self._root).parts
        # An absolute path can spell the project folder differently.
        for parent in reversed((path, *path.parents)):
            if parent.resolve() == self._root:
                return path.relative_to(parent).parts
        return path.relative_to(path.anchor).parts

    def _is_ignored(self, parts: Sequence[str], is_folder: bool) -> bool:
        """Whether .harnessignore hides the path or any folder it is in."""
        names = [_lower(part) for part in parts]
        # Every folder is decided on its own, because a "!" rule must not reveal a
        # file inside a hidden folder.
        return any(
            self._is_ignored_itself(names[:depth], is_folder or depth < len(names))
            for depth in range(1, len(names) + 1)
        )

    def _is_ignored_itself(self, names: Sequence[str], is_folder: bool) -> bool:
        ignored = False
        for rule in self._ignore_rules:  # the last rule that matches decides
            if (is_folder or not rule.folders_only) and glob_matches(rule.parts, names):
                ignored = rule.hides
        return ignored


def _word_parts(word: str) -> set[str]:
    """Return the word and the names in it, as in "--file=.env" or "-f.env"."""
    parts = {word, *WORD_PARTS.split(word)}
    if re.match("-[A-Za-z]", word):
        parts.add(word[2:])
    return parts


def unescape(pattern: str) -> str:
    """Return the text of a pattern. Undoes glob.escape."""
    return ESCAPED.sub(r"\1", pattern)


def _has_wildcard(pattern: str) -> bool:
    return WILDCARD.search(ESCAPED.sub("", pattern)) is not None


def _locations(text: str, folder: str) -> set[str]:
    """Return the text as a path from the project folder and from the given folder."""
    name = os.path.expanduser(text)
    return {_windows_path(name), _windows_path(os.path.join(folder, name))}


def _windows_path(name: str) -> str:
    """On Windows, read a Git Bash path such as "/c/a.txt" as "C:/a.txt"."""
    return GIT_BASH_DRIVE.sub(r"\1:/", name) if os.name == "nt" else name


def _names_like(folder: Path, part: str) -> list[str]:
    """Return the names in the folder that equal this composed name."""
    try:
        names = os.listdir(folder)
    except OSError:
        return _look_up(folder, part)
    return sorted(name for name in names if compose_accents(name) == part)


def _look_up(folder: Path, part: str) -> list[str]:
    """Find a name in a folder that cannot be listed but may still be entered."""
    for name in (part, unicodedata.normalize("NFD", part)):
        if not _is_missing(folder / name):
            return [name]
    return []


def _read_ignore_file(file: Path) -> str:
    try:
        if _is_missing(file):
            return ""
        text = file.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise IgnoreFileError(
            f"{IGNORE_FILE} cannot be read: {error.strerror}"
        ) from None
    except UnicodeError:
        raise IgnoreFileError(f"{IGNORE_FILE} is not a UTF-8 text file.") from None
    if "\0" in text:  # such as UTF-16 without a byte order mark
        raise IgnoreFileError(f"{IGNORE_FILE} is not a UTF-8 text file.")
    return text


def _is_missing(file: Path) -> bool:
    try:
        file.lstat()  # a link that leads nowhere is not missing
    except FileNotFoundError:
        return True
    return False


def _parse_rules(text: str) -> list[IgnoreRule]:
    rules = []
    # splitlines() would also split at characters that a file name can contain.
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        try:
            rules.append(_parse_rule(line.rstrip()))
        except ValueError as error:
            raise IgnoreFileError(f"{IGNORE_FILE} line {number}: {error}") from None
    return rules


def _parse_rule(line: str) -> IgnoreRule:
    """Read one rule. Refuse any that would not hide what its author expects."""
    text = line.removeprefix("!")
    if text[:1].isspace():
        raise ValueError("remove the space before the rule.")
    if re.search(r"\s#", text):
        raise ValueError("put the comment on its own line.")
    return IgnoreRule(
        parts=tuple(_lower(part) for part in parse_glob(text.removesuffix("/"))),
        folders_only=text.endswith("/"),
        hides=not line.startswith("!"),
    )


def parse_glob(pattern: str) -> tuple[str, ...]:
    """Split a pattern into patterns for one name each, or "**" for any folders.

    A slash at the start ties a single name to the project folder.
    """
    if "\\" in pattern:
        raise ValueError('backslashes are not supported. Use "/" between folders.')
    if "***" in pattern:
        raise ValueError('"***" is not supported. Use "*" or "**".')
    parts = pattern.removeprefix("/").split("/")
    if len(parts) > 1 and "" in parts:
        raise ValueError('"//" is not supported. Use a single "/" between folders.')
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError('write the path from the project folder, without "." or "..".')
    for part in parts:
        _check_brackets(part)
    if "/" not in pattern:
        parts.insert(0, "**")  # a single name matches in every folder
    if parts[-1] == "**":
        parts.append("*")  # everything inside, but not the folder itself
    return tuple(BRACKETS.sub(_negate_for_fnmatch, part) for part in parts)


def _negate_for_fnmatch(brackets: re.Match[str]) -> str:
    # fnmatch knows only "!" for "none of these characters". Elsewhere in the
    # brackets, "^" is an ordinary character.
    group = brackets[0]
    return "[!" + group[2:] if group.startswith("[^") else group


def _check_brackets(part: str) -> None:
    """Refuse brackets that fnmatch would read differently or never match."""
    if "[:" in part:
        raise ValueError(
            'character classes such as "[:digit:]" are not supported. '
            'Use a range, such as "[0-9]".'
        )
    if "[" in BRACKETS.sub("", part):
        raise ValueError('"[" has no matching "]". To match "[" itself, write "[[]".')
    for group in BRACKETS.findall(part):
        characters = re.sub(r"^\[[!^]?", "", group)
        for first, last in re.findall("(.)-(.)", characters[:-1]):
            # Rules are compared in lower case, which changes a range like A-z.
            if first > last or first.isupper() != last.isupper():
                raise ValueError(
                    f'the range "{first}-{last}" is not supported. Use ranges that '
                    'go upward in one case, such as "[A-Za-z]".'
                )


def glob_matches(parts: Sequence[str], names: Sequence[str]) -> bool:
    """Whether the pattern matches this exact path, not only a folder above it."""
    reached = {0}  # how many names the parts so far can cover
    for part in parts:
        if not reached:
            return False
        if part == "**":
            reached = set(range(min(reached), len(names) + 1))
        else:
            reached = {
                count + 1
                for count in reached
                if count < len(names) and fnmatchcase(names[count], part)
            }
    return len(names) in reached


def _is_hidden(parts: Sequence[str]) -> bool:
    names = [_normalize(part) for part in parts]
    return (".git", "config") in pairwise(names) or any(
        name not in VISIBLE_NAMES and _matches(name, HIDDEN_NAMES) for name in names
    )


def _is_invalid_name(part: str) -> bool:
    # Not every Python version refuses a NUL when it resolves a path.
    return "\0" in part or (os.name == "nt" and _is_windows_special(part))


def _is_windows_special(part: str) -> bool:
    """Whether Windows reads the name as a data stream or a device."""
    stem = part.split(".", maxsplit=1)[0]
    return ":" in part or _matches(_normalize(stem), WINDOWS_DEVICES)


def compose_accents(text: str) -> str:
    # The same accented letter can be stored as one character or as two.
    return unicodedata.normalize("NFC", text)


def _normalize(name: str) -> str:
    # Windows ignores dots and spaces at the end of a name.
    folded = unicodedata.normalize("NFC", name).casefold()
    return unicodedata.normalize("NFC", folded).rstrip(". ")


def _normalize_all(path: Path) -> list[str]:
    return [_normalize(part) for part in path.parts]


def _lower(text: str) -> str:
    # Unlike casefold(), this keeps "ß" one character, so that "?" can match it.
    lowered = unicodedata.normalize("NFC", text).lower()
    return unicodedata.normalize("NFC", lowered)


def _matches(name: str, patterns: Sequence[str]) -> bool:
    return any(fnmatchcase(name, pattern) for pattern in patterns)

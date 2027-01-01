"""Decides where a path really leads and whether the agent may use it."""

import os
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


@dataclass(frozen=True)
class PathCheck:
    status: Literal["ok", "outside", "hidden", "invalid"]
    real: Path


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

    def check(self, raw: str) -> PathCheck:
        written = self._root / raw
        # Resolving a network path contacts its host, so refuse other hosts first.
        if written.drive.startswith("\\\\") and (
            written.drive.casefold() != self._root.drive.casefold()
        ):
            return PathCheck("outside", written)
        try:
            real = written.resolve()
            written_parts = self._parts_below_root(written)
        except (OSError, ValueError, RuntimeError):  # such as a NUL or a link loop
            return PathCheck("invalid", written)
        if os.name == "nt" and any(_is_windows_special(p) for p in written_parts):
            return PathCheck("invalid", real)
        if not real.is_relative_to(self._root):
            return PathCheck("outside", real)
        if _is_hidden(written_parts) or _is_hidden(real.relative_to(self._root).parts):
            return PathCheck("hidden", real)
        return PathCheck("ok", real)

    def _parts_below_root(self, path: Path) -> Sequence[str]:
        # Folders above the project do not count, even if their names are hidden.
        if path.is_relative_to(self._root):  # saves resolving every folder above
            return path.relative_to(self._root).parts
        # An absolute path can spell the project folder differently.
        for parent in reversed((path, *path.parents)):
            if parent.resolve() == self._root:
                return path.relative_to(parent).parts
        return path.relative_to(path.anchor).parts


def _is_hidden(parts: Sequence[str]) -> bool:
    names = [_normalize(part) for part in parts]
    return (".git", "config") in pairwise(names) or any(
        name not in VISIBLE_NAMES and _matches(name, HIDDEN_NAMES) for name in names
    )


def _is_windows_special(part: str) -> bool:
    """Whether Windows reads the name as a data stream or a device."""
    return ":" in part or _matches(_normalize(part.split(".")[0]), WINDOWS_DEVICES)


def _normalize(name: str) -> str:
    # Windows ignores dots and spaces at the end of a name.
    folded = unicodedata.normalize("NFC", name).casefold()
    return unicodedata.normalize("NFC", folded).rstrip(". ")


def _matches(name: str, patterns: Sequence[str]) -> bool:
    return any(fnmatchcase(name, pattern) for pattern in patterns)

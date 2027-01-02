import os
import sys
import time
from pathlib import Path

import pytest
from helpers import HIDDEN_FILES, HIDDEN_FOLDERS, link, link_folder

from harnesslite.paths import IgnoreFileError, ProjectPaths, check_start_dir

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows names")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


def status(root: Path, raw: str) -> str:
    return ProjectPaths(root).check(raw).status


@pytest.mark.parametrize("name", HIDDEN_FILES)
def test_hidden_files(root: Path, name: str) -> None:
    """C43"""
    for raw in (name, name.upper(), f"sub/{name}", str(root / name)):
        assert status(root, raw) == "hidden", raw


@pytest.mark.parametrize("name", HIDDEN_FOLDERS)
def test_hidden_folders(root: Path, name: str) -> None:
    """C44, C45"""
    for raw in (name, name.upper(), f"{name}/a/b.txt", f"sub/{name}/.env.example"):
        assert status(root, raw) == "hidden", raw


@pytest.mark.parametrize(
    "raw",
    [
        *("README.md", ".", "src/../a.txt", ".git/HEAD", "config", "src/config"),
        *(".env.example", ".env.sample", "sub/.Env.Template", "environment.py"),
        *("comb.py", "console.log", "monkey"),
    ],
)
def test_ordinary_paths(root: Path, raw: str) -> None:
    check = ProjectPaths(root).check(raw)
    assert (check.status, check.real) == ("ok", (root / raw).resolve())


def test_outside(root: Path) -> None:
    """C39"""
    sibling = root.parent / "project-two" / "a.txt"
    for raw in ("..", "../a.txt", "src/../../a.txt", str(sibling), root.anchor):
        assert status(root, raw) == "outside", raw


def test_project_inside_a_hidden_folder(tmp_path: Path) -> None:
    """C46"""
    root = tmp_path / ".aws" / "project"
    root.mkdir(parents=True)
    assert status(root, "a.txt") == "ok"
    assert status(root, str(root / "a.txt")) == "ok"
    assert status(root, str(root / ".env")) == "hidden"


def test_file_link_to_hidden_file(root: Path) -> None:
    """C47"""
    (root / ".env").touch()
    link(root / "notes.txt", root / ".env")
    assert status(root, "notes.txt") == "hidden"


def test_file_link_with_hidden_name(root: Path) -> None:
    (root / "notes.txt").touch()
    link(root / ".env", root / "notes.txt")
    assert status(root, ".env") == "hidden"


def test_folder_links(root: Path, tmp_path: Path) -> None:
    """C39, C47"""
    (tmp_path / "other").mkdir()
    (root / ".aws").mkdir()
    (root / "src").mkdir()
    link_folder(root / "out", tmp_path / "other")
    link_folder(root / "cloud", root / ".aws")
    link_folder(root / ".ssh", root / "src")
    link_folder(tmp_path / "alias", root)
    assert status(root, "out/a.txt") == "outside"
    assert status(root, "cloud/a.txt") == "hidden"
    assert status(root, ".ssh/a.txt") == "hidden"
    assert status(root, str(tmp_path / "alias" / "a.txt")) == "ok"
    assert status(root, str(tmp_path / "alias" / ".ssh" / "a.txt")) == "hidden"


def test_invalid_path(root: Path) -> None:
    assert status(root, "a\0b") != "ok"


@pytest.mark.parametrize("raw", ["a\0b", "\0", ".env\0", "../x\0", "sub/\0/../a.txt"])
def test_path_with_a_nul_is_invalid(root: Path, raw: str) -> None:
    assert status(root, raw) == "invalid"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../.env", "outside"),
        (".env/../a.txt", "hidden"),
        ("private.txt/../a.txt", "ok"),
        ("a\0b", "invalid"),
    ],
)
def test_first_check_that_applies_decides(root: Path, raw: str, expected: str) -> None:
    write_rules(root, "private.txt")
    assert status(root, raw) == expected


@pytest.mark.parametrize("raw", [".env.", ".env ", ".ENV. .", ".aws./a.txt"])
def test_trailing_dots_and_spaces(root: Path, raw: str) -> None:
    """C48"""
    (root / ".env").touch()
    assert status(root, raw) == "hidden"


@windows_only
@pytest.mark.parametrize(
    "raw", [".env::$DATA", "a.txt:b", "NUL", "nul.txt", "sub/COM1", "con .txt"]
)
def test_windows_streams_and_devices(root: Path, raw: str) -> None:
    assert status(root, raw) in ("invalid", "outside")


def test_start_dir(tmp_path: Path) -> None:
    """C4"""
    home = tmp_path / "users" / "me"
    project = home / "project"
    project.mkdir(parents=True)
    link_folder(project / "link", home)
    for refused in (home, home.parent, Path(home.anchor), project / "link"):
        assert check_start_dir(refused, home), refused
    assert check_start_dir(project, home) is None


def write_rules(root: Path, rules: str) -> None:
    (root / ".harnessignore").write_bytes(rules.encode())


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_ignore_file(root: Path, newline: str) -> None:
    """C50"""
    write_rules(root, newline.join(["\ufeffprivate.txt", "# note", "", "internal/"]))
    (root / "internal").mkdir()
    (root / "sub").mkdir()
    for raw in (
        *("private.txt", "sub/private.txt", "PRIVATE.txt", "sub/../private.txt"),
        *("internal", "internal/", "internal/a/b.txt", "Internal/a.txt"),
        str(root / "private.txt"),
    ):
        assert status(root, raw) == "hidden", raw
    for raw in (".", "a.txt", "sub", "private.txt.md", "sub/internal", "note"):
        assert status(root, raw) == "ok", raw


def test_ignore_rule_for_one_place(root: Path) -> None:
    write_rules(root, "/top.txt\ndocs/*.md")
    assert status(root, "top.txt") == "hidden"
    assert status(root, "docs/a.md") == "hidden"
    assert status(root, "sub/top.txt") == "ok"
    assert status(root, "docs/sub/a.md") == "ok"


def test_ignore_rule_in_another_unicode_form(root: Path) -> None:
    write_rules(root, "caf\u00e9.txt")
    assert status(root, "cafe\u0301.txt") == "hidden"


def test_ignore_file_cannot_reveal_built_in_names(root: Path) -> None:
    """C51"""
    write_rules(root, "!.env\n!.aws/\n!.aws/**")
    assert status(root, ".env") == "hidden"
    assert status(root, ".aws/a.txt") == "hidden"


def test_exceptions_in_the_ignore_file(root: Path) -> None:
    write_rules(root, "*.log\n!keep.log\ninternal/\n!internal/ok.txt")
    assert status(root, "a.log") == "hidden"
    assert status(root, "keep.log") == "ok"
    assert status(root, "internal/ok.txt") == "hidden"


def test_links_and_the_ignore_file(root: Path) -> None:
    """C50"""
    write_rules(root, "internal/\nalias/")
    (root / "internal").mkdir()
    (root / "src").mkdir()
    link_folder(root / "open", root / "internal")
    link_folder(root / "alias", root / "src")
    assert status(root, "open/a.txt") == "hidden"
    assert status(root, "alias/a.txt") == "hidden"
    assert status(root, "src/a.txt") == "ok"


@pytest.mark.parametrize(
    "raw",
    [
        *(".harnessignore", ".HarnessIgnore", ".harnessignore/a.txt"),
        "src/../.harnessignore",
    ],
)
def test_ignore_file_is_protected(root: Path, raw: str) -> None:
    """C52"""
    check = ProjectPaths(root).check(raw)
    assert (check.status, check.protected) == ("ok", True)


@pytest.mark.parametrize("raw", ["a.txt", "sub/.harnessignore", "."])
def test_other_paths_are_not_protected(root: Path, raw: str) -> None:
    assert not ProjectPaths(root).check(raw).protected


def test_links_to_and_from_the_ignore_file_are_protected(root: Path) -> None:
    """C52"""
    (root / "rules.txt").touch()
    link(root / ".harnessignore", root / "rules.txt")
    link(root / "alias.txt", root / ".harnessignore")
    paths = ProjectPaths(root)
    for raw in (".harnessignore", "rules.txt", "alias.txt"):
        assert paths.check(raw).protected, raw


def test_ignore_file_is_read_once(root: Path) -> None:
    write_rules(root, "private.txt")
    paths = ProjectPaths(root)
    (root / ".harnessignore").unlink()
    assert paths.check("private.txt").status == "hidden"


# The expected results are what "git check-ignore" gives for the same rules.
@pytest.mark.parametrize(
    ("rules", "hidden", "visible"),
    [
        (["!docs/**", "docs/private/"], ["docs/private/a"], ["docs/a"]),
        (["!*", "internal"], ["internal/a", "b/internal/a"], ["a"]),
        (["a", "!/a"], ["b/a/c"], ["a/c"]),
        (["d.*", "!b/"], ["b/d.md"], ["b/c"]),
        (["*", "!*/", "!*.py"], ["a/b.txt"], ["a/b.py", "b.py"]),
        (["/*", "!/src/", "/src/*", "!/src/ok"], ["a", "src/a"], ["src/ok"]),
        (["docs/**", "!docs/ok"], ["docs/a", "docs/b/ok"], ["docs/ok"]),
        (["docs/*", "!docs/ok"], ["docs/a/ok"], ["docs/ok"]),
        (["a/**/c"], ["a/c", "a/b/c", "a/b/b/c/d"], ["c", "b/a/c"]),
        (["**/a/b"], ["a/b", "c/a/b"], ["a/c/b"]),
        (["a/**"], ["a/b", "a/b/c"], ["b/a/c"]),
        (["?.md", "[!a].txt", "[^a].csv"], ["a.md", "b.txt", "b.csv"], ["a.txt"]),
        (["[a-c]1", "[]]"], ["b1", "]"], ["d1", "a]"]),
        (["x[[^]", "[^[^]y"], ["x^", "x[", "ay"], ["x!", "^y", "[y"]),
    ],
)
def test_rules_work_like_git(
    root: Path, rules: list[str], hidden: list[str], visible: list[str]
) -> None:
    """C50"""
    write_rules(root, "\n".join(rules))
    assert {raw: status(root, raw) for raw in hidden} == dict.fromkeys(hidden, "hidden")
    assert {raw: status(root, raw) for raw in visible} == dict.fromkeys(visible, "ok")


def test_everything_inside_a_folder_does_not_hide_the_folder(root: Path) -> None:
    (root / "docs").mkdir()
    write_rules(root, "docs/**")
    assert status(root, "docs") == "ok"


def test_ignore_file_can_hide_a_built_in_exception(root: Path) -> None:
    write_rules(root, ".env.example")
    assert status(root, ".env.example") == "hidden"
    assert status(root, ".env.sample") == "ok"


@pytest.mark.parametrize(
    ("rule", "name"),
    [
        ("stra?e.txt", "stra\u00dfe.txt"),
        ("[\u00df].txt", "\u00df.txt"),
        ("x\u2028y.txt", "x\u2028y.txt"),
        ("x\u0085y.txt", "x\u0085y.txt"),
        ("private.txt", "a\nb/private.txt"),
        ("private.txt  ", "private.txt"),
        ("[A-C].txt", "b.txt"),
    ],
)
def test_rules_with_unusual_characters(root: Path, rule: str, name: str) -> None:
    write_rules(root, rule)
    # Windows cannot open a name with a line break, but it is still compared.
    assert status(root, name) == "hidden"


def test_comment_may_contain_what_a_rule_may_not(root: Path) -> None:
    write_rules(root, "# not \\ a [ rule # at all\nprivate.txt")
    assert status(root, "private.txt") == "hidden"


def test_rule_with_many_wildcards_is_fast(root: Path) -> None:
    write_rules(root, "*a" * 30 + "b\n" + "**/a/" * 30 + "b")
    paths = ProjectPaths(root)
    start = time.perf_counter()
    assert paths.check("a" * 200).status == "ok"
    assert paths.check("a/" * 60 + "c").status == "ok"
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize(
    ("rule", "problem"),
    [
        ("docs\\a.txt", "backslashes"),
        ("[[:digit:]].txt", "character classes.*Use a range"),
        *((rule, "from the project folder") for rule in ("!", "/", "./a", "../a")),
        ("a/.", "from the project folder"),
        *((rule, 'Use a single "/"') for rule in ("a//b", "//a", "a//")),
        *((rule, "space before") for rule in (" a", "! a")),
        *((rule, "its own line") for rule in ("a # note", "a\t# note")),
        *((rule, "no matching") for rule in ("a[", "[a/b]")),
        *((rule, "range") for rule in ("[z-a]", "[A-z]", "[A-_]")),
        ("a/***", "not supported"),
    ],
)
def test_bad_ignore_rule(root: Path, rule: str, problem: str) -> None:
    write_rules(root, f"ok.txt\n{rule}")
    with pytest.raises(IgnoreFileError, match=f"line 2: .*{problem}"):
        ProjectPaths(root)


@pytest.mark.parametrize("rule", ["[!-A].txt", "[^-A].txt"])
def test_dash_after_a_negation_is_not_a_range(root: Path, rule: str) -> None:
    write_rules(root, rule)
    assert status(root, "b.txt") == "hidden"
    assert status(root, "a.txt") == "ok"
    assert status(root, "-.txt") == "ok"


def test_unreadable_ignore_file(root: Path) -> None:
    for encoding in ("utf-16", "utf-16-le"):
        (root / ".harnessignore").write_bytes("private.txt".encode(encoding))
        with pytest.raises(IgnoreFileError, match="not a UTF-8"):
            ProjectPaths(root)
    (root / ".harnessignore").unlink()
    (root / ".harnessignore").mkdir()
    with pytest.raises(IgnoreFileError, match="cannot be read"):
        ProjectPaths(root)


def test_ignore_file_that_cannot_be_looked_up(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(path: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "lstat", fail)
    with pytest.raises(IgnoreFileError, match="Permission denied"):
        ProjectPaths(root)


def test_ignore_file_that_is_a_broken_link(root: Path, tmp_path: Path) -> None:
    (tmp_path / "gone").mkdir()
    link_folder(root / ".harnessignore", tmp_path / "gone")
    (tmp_path / "gone").rmdir()
    with pytest.raises(IgnoreFileError, match="cannot be read"):
        ProjectPaths(root)


@windows_only
def test_host_without_a_share_is_outside(root: Path) -> None:
    """C39"""
    assert status(root, r"\\host") == "outside"


@windows_only
@pytest.mark.parametrize(
    "raw",
    [
        *(r"\\host\share\a.txt", "//host/share/a.txt", r"\\?\UNC\host\s\a"),
        pytest.param(
            r"\\host",
            marks=pytest.mark.skipif(
                sys.version_info < (3, 12), reason="Python 3.11 reads it as C:\\host"
            ),
        ),
    ],
)
def test_network_path_is_refused_without_contacting_the_host(
    root: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    paths = ProjectPaths(root)

    def fail(path: Path, strict: bool = False) -> Path:
        raise AssertionError(f"resolved {path}")

    monkeypatch.setattr(Path, "resolve", fail)
    assert paths.check(raw).status == "outside"

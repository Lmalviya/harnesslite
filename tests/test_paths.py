import os
import sys
from pathlib import Path

import pytest
from helpers import link_folder

from harnesslite.paths import ProjectPaths, check_start_dir

HIDDEN_FILES = [
    *(".env", ".env.local", ".envrc", "a.pem", "a.key", "a.p12", "a.pfx", "a.jks"),
    *("a.keystore", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc"),
    *("_netrc", ".pgpass", ".pypirc", ".npmrc", ".git-credentials"),
    *("credentials.json", "service-account-1.json", "secrets.toml"),
    *("a.tfvars", "a.tfstate", ".git/config"),
]
HIDDEN_FOLDERS = [".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"]

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows names")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


def status(root: Path, raw: str) -> str:
    return ProjectPaths(root).check(raw).status


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("links are not allowed here")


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

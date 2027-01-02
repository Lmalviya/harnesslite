import asyncio
import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from harnesslite.executor import Executor
from harnesslite.paths import ProjectPaths
from harnesslite.permissions import Permissions
from harnesslite.tools import build_tools
from harnesslite.types import Limits, Preview, ToolCall, ToolResult

# Written out from the spec, so that a name missing from the code fails a test.
HIDDEN_FILES = [
    *(".env", ".env.local", ".envrc", "a.pem", "a.key", "a.p12", "a.pfx", "a.jks"),
    *("a.keystore", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc"),
    *("_netrc", ".pgpass", ".pypirc", ".npmrc", ".git-credentials"),
    *("credentials.json", "service-account-1.json", "secrets.toml"),
    *("a.tfvars", "a.tfstate", ".git/config"),
]
HIDDEN_FOLDERS = [".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"]
SKIPPED_FOLDERS = [
    *(".git", "node_modules", ".venv", "venv", "__pycache__"),
    *(".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"),
]

# mypy understands this check, so it skips the Windows part on other systems.
if sys.platform == "win32":
    import _winapi


def link_folder(path: Path, target: Path) -> None:
    if sys.platform == "win32":  # junctions need no special rights
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("links are not allowed here")


def add_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("text")


@contextmanager
def folder_mode(folder: Path, mode: int) -> Iterator[None]:
    """Limit what may be done in a folder, where the system supports it."""
    if sys.platform == "win32":
        pytest.skip("Windows folders have no mode")
    if os.geteuid() == 0:
        pytest.skip("root may open every folder")
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(0o755)


def no_prompt(preview: Preview) -> bool:
    pytest.fail("the user must not be asked")


def call_tool(
    root: Path,
    tool: str,
    args: dict[str, object],
    answer: Callable[[Preview], bool] = no_prompt,
) -> tuple[ToolResult, list[str]]:
    """Run a tool as the model would, and return what the user is told too."""

    async def approve(preview: Preview) -> bool:
        return answer(preview)

    paths = ProjectPaths(root)
    notices: list[str] = []
    executor = Executor(
        build_tools(paths, Limits()),
        Permissions(paths, user_present=True),
        notices.append,
        approve,
    )
    call = ToolCall("1", tool, json.dumps(args))
    return asyncio.run(executor.execute(call)), notices

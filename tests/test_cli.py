"""Tests for the command line. They run the installed command, as a user would."""

import subprocess
import sysconfig
from importlib.metadata import version
from pathlib import Path


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    command = Path(sysconfig.get_path("scripts")) / "harnesslite"
    return subprocess.run(
        [str(command), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_version_is_printed() -> None:
    result = run_cli("--version")

    assert result.returncode == 0
    assert result.stdout.strip() == f"harnesslite {version('harnesslite')}"


def test_unknown_flag_exits_with_2() -> None:
    """C12"""
    result = run_cli("--bogus")

    assert result.returncode == 2
    assert "--bogus" in result.stderr

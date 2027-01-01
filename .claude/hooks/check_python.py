"""Format and lint a Python file after Claude Code edits it."""

import json
import subprocess
import sys
from pathlib import Path

FEEDBACK_TO_CLAUDE = 2


def run_ruff(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def main() -> int:
    event = json.load(sys.stdin)
    path = Path(event["tool_input"]["file_path"])
    if path.suffix != ".py" or not path.exists():
        return 0

    run_ruff("check", "--select", "I", "--fix", "--quiet", str(path))
    formatting = run_ruff("format", str(path))
    # Claude often adds an import just before the code that uses it,
    # so unused imports are left for CI to report.
    lint = run_ruff("check", "--extend-ignore", "F401", str(path))

    for result in (formatting, lint):
        if result.returncode != 0:
            print(result.stdout + result.stderr, file=sys.stderr)
            return FEEDBACK_TO_CLAUDE
    return 0


if __name__ == "__main__":
    sys.exit(main())

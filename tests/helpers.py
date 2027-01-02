import sys
from pathlib import Path

# mypy understands this check, so it skips the Windows part on other systems.
if sys.platform == "win32":
    import _winapi


def link_folder(path: Path, target: Path) -> None:
    if sys.platform == "win32":  # junctions need no special rights
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)


def add_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("text")

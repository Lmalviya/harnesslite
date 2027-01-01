import sys
from pathlib import Path


def link_folder(path: Path, target: Path) -> None:
    # mypy understands this check, so it skips the Windows part on other systems.
    if sys.platform == "win32":  # junctions need no special rights
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)

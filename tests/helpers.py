import os
from pathlib import Path


def link_folder(path: Path, target: Path) -> None:
    if os.name == "nt":  # junctions need no special rights
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)

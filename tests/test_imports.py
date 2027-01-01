"""Enforces the module table in docs/design/000-architecture.md."""

import ast
from pathlib import Path

import harnesslite

ALLOWED = {
    "__init__": set[str](),
    "types": set[str](),
    "config": {"types"},
    "provider": {"types"},
    "cli": {"types", "config", "provider"},
}


def project_imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "use absolute imports"
            names = [f"{node.module}.{alias.name}" for alias in node.names]
        else:
            continue
        found |= {n.split(".")[1] for n in names if n.startswith("harnesslite.")}
    return found


def test_modules_import_only_what_the_design_allows() -> None:
    files = list(Path(harnesslite.__file__).parent.glob("**/*.py"))
    assert {file.stem for file in files} == set(ALLOWED)
    for file in files:
        extra = project_imports(file.read_text(encoding="utf-8")) - ALLOWED[file.stem]
        assert not extra, f"{file.name} may not import {extra}"

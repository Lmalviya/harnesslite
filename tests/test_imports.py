"""Enforces the module table in docs/design/000-architecture.md."""

import ast
from pathlib import Path

import harnesslite

ALLOWED = {
    "__init__": set[str](),
    "types": set[str](),
    "config": {"types"},
    "paths": set[str](),
    "provider": {"types"},
    "report": {"types"},
    "commands": {"paths"},
    "permissions": {"types", "paths", "commands"},
    "tools": {"types", "paths", "tools"},
    "executor": {"types", "permissions", "tools"},
    "agent": {"types", "provider", "executor"},
    "cli": {
        *("types", "config", "paths", "provider", "permissions"),
        *("tools", "executor", "agent", "report"),
    },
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
    package = Path(harnesslite.__file__).parent
    # A file in a subpackage follows the rules of that subpackage.
    modules = {
        file: file.relative_to(package).with_suffix("").parts[0]
        for file in package.glob("**/*.py")
    }
    assert set(modules.values()) == set(ALLOWED)
    for file, module in modules.items():
        source = file.read_text(encoding="utf-8")
        extra = project_imports(source) - ALLOWED[module]
        assert not extra, f"{file.name} may not import {extra}"
        if module != "tools":
            assert "harnesslite.tools." not in source, "import from tools itself"

"""The core must stay headless, silent and free of outside influence."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
CORE = sorted((ROOT / "game" / "core").glob("**/*.py"))
ALLOWED_IMPORTS = {
    "base64", "collections", "dataclasses", "functools", "hashlib", "json", "math", "numpy", "operator", "os",
    "pathlib", "tcod",
}


@pytest.mark.parametrize("path", CORE, ids=lambda p: p.name)
def test_core_imports_only_what_is_allowed(path):
    # A list of what is allowed, so pygame, time, random and the other parts of
    # this project are all refused without having to be named.
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
            assert "math" not in names
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module]
            if node.module == "math":  # the rest of it gives fractions, which may differ between machines
                assert [alias.name for alias in node.names] == ["isqrt"]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 1, f"{path.name} imports from outside the core"
            continue
        else:
            continue
        for name in names:
            assert name.split(".")[0] in ALLOWED_IMPORTS, f"{path.name} imports {name}"


@pytest.mark.parametrize("path", CORE, ids=lambda p: p.name)
def test_core_never_prints_or_draws_outside_randomness(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Name):
            assert node.id not in ("print", "input"), f"{path.name} uses {node.id}"
        if isinstance(node, ast.Attribute):
            assert node.attr not in ("random", "urandom"), f"{path.name} uses .{node.attr}"


def test_core_loads_no_other_part_of_the_project():
    code = "import game.core, sys; print([m for m in sys.modules if m.startswith(('game.', 'pygame'))])"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert all(name.startswith("game.core") for name in ast.literal_eval(out.stdout))

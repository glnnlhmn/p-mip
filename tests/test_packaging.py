"""Path: tests/test_packaging.py

Packaging and zero-runtime-dependency integrity tests for p-mip.
"""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

import pytest

__version__ = "1.0.0+build.1"

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PYPROJECT_PATH = _REPO_ROOT / "pyproject.toml"
_SRC_PACKAGE_DIR = _REPO_ROOT / "src" / "p_mip"


def _collect_top_level_imports(py_file: Path) -> set[str]:
    """Return top-level module names imported by a Python source file."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.add(node.module.split(".", 1)[0])
    return imports


# ==============================================================================
# GROUP 6: Integrity & Invariants
# Note: Guarantees p-mip declares zero runtime dependencies and imports only
# Python standard library modules (plus internal p_mip modules) under src/.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.integrity
def test_pyproject_declares_zero_runtime_dependencies() -> None:
    """Verify pyproject.toml keeps project.dependencies empty."""
    cfg = tomllib.loads(_PYPROJECT_PATH.read_text(encoding="utf-8"))
    deps = cfg["project"].get("dependencies", [])
    assert deps == [], f"Expected zero runtime dependencies, found: {deps}"


@pytest.mark.unit
@pytest.mark.integrity
def test_src_imports_stdlib_or_first_party_only() -> None:
    """Verify every .py file under src/p_mip/ imports only stdlib or p_mip."""
    allowed = sys.stdlib_module_names | {"p_mip"}
    py_files = sorted(_SRC_PACKAGE_DIR.rglob("*.py"))
    assert py_files, f"No Python files found under {_SRC_PACKAGE_DIR}"

    violations: dict[str, list[str]] = {}
    for py_file in py_files:
        disallowed = sorted(_collect_top_level_imports(py_file) - allowed)
        if disallowed:
            rel_path = py_file.relative_to(_REPO_ROOT).as_posix()
            violations[rel_path] = disallowed

    assert not violations, f"Non-stdlib runtime imports detected: {violations}"

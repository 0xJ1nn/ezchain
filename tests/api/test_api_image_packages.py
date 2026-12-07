# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API image installs every workspace package the API imports, and nothing else.

The image is built from ``apps/api/Dockerfile`` with the repository root as context. A
workspace import that is not installed there is a ``ModuleNotFoundError`` at startup
(#796: ``ezchain_harness``), and the deployability step only notices it on a host with a
Docker daemon. This test walks the API's imports through every workspace package they
reach and compares that set with the packages the Dockerfile installs, so the image's
package set is pinned without Docker.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "apps" / "api" / "Dockerfile"
API_SOURCES = (ROOT / "apps" / "api" / "src", ROOT / "apps" / "api" / "alembic")
WORKSPACE_ROOTS = (ROOT / "packages", ROOT / "apps", ROOT / "services")
# The compiled Rust extension is not a workspace Python package; the runtime stage
# copies the .so and the deployability step proves it imports.
BRIDGE_MODULE = "ezchain_bridge"


def _workspace_packages() -> dict[str, tuple[str, Path]]:
    """Top-level module name -> (distribution name, package directory)."""
    packages: dict[str, tuple[str, Path]] = {}
    for base in WORKSPACE_ROOTS:
        for manifest in sorted(base.glob("*/pyproject.toml")):
            directory = manifest.parent
            distribution = tomllib.loads(manifest.read_text(encoding="utf-8"))["project"]["name"]
            source = directory / "src"
            if not source.is_dir():
                continue
            for module in sorted(source.iterdir()):
                if module.name.startswith("ezchain_"):
                    packages[module.name] = (distribution, directory)
    return packages


def _imported_modules(path: Path) -> set[str]:
    """Every absolute workspace import in one file, including imports inside functions."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return {name for name in names if name.startswith("ezchain_")}


def _required() -> dict[Path, str]:
    """Package directory -> distribution for the API's transitive workspace imports."""
    packages = _workspace_packages()
    pending: set[str] = set()
    for source in API_SOURCES:
        for path in source.rglob("*.py"):
            pending |= _imported_modules(path)
    required: dict[Path, str] = {}
    unknown: set[str] = set()
    while pending:
        module = pending.pop()
        if module == BRIDGE_MODULE:
            continue
        if module not in packages:
            unknown.add(module)
            continue
        distribution, directory = packages[module]
        if directory in required:
            continue
        required[directory] = distribution
        for path in (directory / "src").rglob("*.py"):
            pending |= _imported_modules(path)
    assert not unknown, f"workspace imports with no package behind them: {sorted(unknown)}"
    return required


def _installed() -> set[Path]:
    """Package directories the Dockerfile installs with pip, from its RUN lines."""
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    installed: set[Path] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("RUN ") or "pip install" not in stripped:
            continue
        for token in stripped.split():
            candidate = ROOT / token
            if token.startswith("./") and candidate.is_dir():
                installed.add(candidate.resolve())
    return installed


def test_the_api_image_installs_exactly_the_workspace_packages_the_api_imports() -> None:
    required = {path.resolve(): name for path, name in _required().items()}
    installed = _installed()
    missing = {path: name for path, name in required.items() if path not in installed}
    assert not missing, (
        "apps/api/Dockerfile does not install every workspace package the API imports: "
        + ", ".join(f"{name} ({path.relative_to(ROOT)})" for path, name in sorted(missing.items()))
    )
    extra = sorted(installed - set(required))
    assert not extra, (
        "apps/api/Dockerfile installs workspace packages the API never imports: "
        + ", ".join(str(path.relative_to(ROOT)) for path in extra)
    )

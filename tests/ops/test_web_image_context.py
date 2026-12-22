# SPDX-License-Identifier: AGPL-3.0-or-later
"""The web image must be buildable from the files its build context keeps.

The local gate builds no image, so a file that imports something `.dockerignore` removes, or a
workspace package whose dependencies the Dockerfile does not copy, reaches a user first. These
checks read the same files the build does and need no container engine.
"""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web"
IMPORT = re.compile(r"""(?:from|import)\s*\(?\s*["'](\.{1,2}/[^"']+)["']""")


def _ignored() -> list[str]:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and line[0] not in "#!"]


def _is_ignored(path: Path, patterns: list[str]) -> bool:
    relative = path.relative_to(ROOT)
    names = [relative.as_posix(), *(p.as_posix() for p in relative.parents if p.as_posix() != ".")]
    for pattern in patterns:
        bare = pattern.removeprefix("**/")
        for name in names:
            if fnmatch.fnmatch(name, pattern):
                return True
            if bare != pattern and fnmatch.fnmatch(name.rsplit("/", 1)[-1], bare):
                return True
    return False


def test_no_file_in_the_web_image_imports_an_ignored_file() -> None:
    patterns = _ignored()
    broken: list[str] = []
    checked = 0
    for source in sorted([*WEB.glob("*.ts"), *WEB.glob("*.tsx"), *WEB.glob("*.mjs")]):
        if _is_ignored(source, patterns):
            continue
        checked += 1
        for target in IMPORT.findall(source.read_text(encoding="utf-8")):
            resolved = (source.parent / target).resolve()
            if resolved.is_relative_to(ROOT) and _is_ignored(resolved, patterns):
                broken.append(f"{source.relative_to(ROOT)} imports {target}")
    assert checked, "no web source was checked"
    assert broken == []


def test_the_web_image_copies_the_dependencies_of_every_workspace_package_it_builds() -> None:
    dockerfile = (WEB / "Dockerfile").read_text(encoding="utf-8")
    packages = re.findall(r"^COPY (packages/[\w-]+) \./", dockerfile, re.MULTILINE)
    assert packages, "the web image copies no workspace package"
    for package in packages:
        manifest = json.loads((ROOT / package / "package.json").read_text(encoding="utf-8"))
        if any(manifest.get(kind) for kind in ("dependencies", "devDependencies")):
            assert f"COPY --from=deps /app/{package}/node_modules" in dockerfile, package


def test_no_container_probe_renders_a_page() -> None:
    """Rendering `/` on every probe spends the deployment token's read limit."""
    compose = (ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
    dockerfile = (WEB / "Dockerfile").read_text(encoding="utf-8")
    probes = re.findall(r"wget -qO- http://127\.0\.0\.1:(?:3000|8080)(/\S*)", compose + dockerfile)
    pages = [path for path in probes if path not in ("/desktop-health", "/api/health")]
    assert len(probes) >= 3
    assert pages == []

#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apply first-party SPDX headers and manifest identifiers.

Run once, review the recorded output, commit the result. The script is
idempotent for files that already carry the correct header, but it is not meant
to be re-run blindly in later batches.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

AGPL = "AGPL-3.0-or-later"
APACHE = "Apache-2.0"

SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "target",
    ".next",
    "dist",
    "build",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "__pycache__",
    ".worktrees",
    ".claude",
    ".turbo",
    "coverage",
}

SOURCE_EXTS = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".rs", ".sh"}
# Manifests that get an SPDX field.
MANIFEST_NAMES = {"pyproject.toml", "package.json", "Cargo.toml"}


def licence_for(path: Path) -> str:
    rel = path.relative_to(ROOT).as_posix()
    if rel.startswith("packages/sdk-py/"):
        return APACHE
    if rel.startswith("docs/"):
        return APACHE
    return AGPL


def comment_style(path: Path) -> str:
    if path.suffix in {".py", ".sh"}:
        return "hash"
    return "slash"


def header_line(path: Path) -> str:
    spdx = licence_for(path)
    if comment_style(path) == "hash":
        return f"# SPDX-License-Identifier: {spdx}\n"
    return f"// SPDX-License-Identifier: {spdx}\n"


def has_spdx(text: str) -> bool:
    for line in text.splitlines()[:5]:
        if "SPDX-License-Identifier:" in line:
            return True
    return False


def apply_header(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if has_spdx(text):
        return False
    line = header_line(path)
    if text.startswith("#!"):
        first, rest = text.split("\n", 1)
        # preserve shebang, add header after it
        if rest.startswith("\n"):
            new = first + "\n" + line + rest[1:]
        else:
            new = first + "\n" + line + rest
    elif text.startswith("<?xml"):
        first, rest = text.split("\n", 1)
        new = first + "\n" + line + rest
    else:
        new = line + text
    path.write_text(new, encoding="utf-8")
    return True


def apply_manifest(path: Path) -> bool:
    spdx = licence_for(path)
    if path.name == "package.json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("license") == spdx:
            return False
        data["license"] = spdx
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return True
    if path.name == "pyproject.toml":
        text = path.read_text(encoding="utf-8")
        if f'license = "{spdx}"' in text or f"license = '{spdx}'" in text:
            # still may be in wrong format; check for SPDX
            if "SPDX" in text or 'license = "' + spdx + '"' in text:
                pass
        # naive: add license to [project] if missing
        if re.search(r"(?m)^license\s*=", text):
            if spdx in text:
                return False
            text = re.sub(r"(?m)^license\s*=.*$", f'license = "{spdx}"', text)
            path.write_text(text, encoding="utf-8")
            return True
        m = re.search(r"(?m)^\[project\]\s*$", text)
        if not m:
            return False
        insert_at = m.end()
        text = text[:insert_at] + f'\nlicense = "{spdx}"' + text[insert_at:]
        path.write_text(text, encoding="utf-8")
        return True
    if path.name == "Cargo.toml":
        text = path.read_text(encoding="utf-8")
        if re.search(r"(?m)^license\.workspace\s*=\s*true\s*$", text):
            return False
        if re.search(r'(?m)^license\s*=\s*"', text):
            if spdx in text:
                return False
            text = re.sub(r'(?m)^license\s*=\s*".*"$', f'license = "{spdx}"', text)
            path.write_text(text, encoding="utf-8")
            return True
        m = re.search(r"(?m)^\[package\]\s*$", text)
        if not m:
            return False
        insert_at = m.end()
        text = text[:insert_at] + f'\nlicense = "{spdx}"' + text[insert_at:]
        path.write_text(text, encoding="utf-8")
        return True
    return False


def should_skip(path: Path) -> bool:
    try:
        parts = path.relative_to(ROOT).parts
    except ValueError:
        parts = path.parts
    return any(part in SKIP_DIRS for part in parts)


def main() -> int:
    changed = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or should_skip(p):
            continue
        rel = p.relative_to(ROOT).as_posix()
        if p.suffix in SOURCE_EXTS:
            if apply_header(p):
                changed.append(("header", rel, licence_for(p)))
        if p.name in MANIFEST_NAMES:
            # skip node_modules manifests etc already skipped
            if apply_manifest(p):
                changed.append(("manifest", rel, licence_for(p)))
    for kind, rel, lic in changed:
        print(f"{kind}\t{lic}\t{rel}")
    print(f"TOTAL {len(changed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

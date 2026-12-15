#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check doc/source consistency for mode claims, API reference, licence, and disclaimer.

Run from the repository root:
    python tools/check-docs.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BANNED_PHRASES = [
    "PAPER only",  # stale product-mode claim; use the live-first-class mode statement
]

# Files where a historical record may mention the old phrase on purpose.
BANNED_PHRASE_ALLOW = {
    Path("docs/evidence/p0-production/README.md"),
    Path("docs/evidence/p0-production/stress-all-2026-10-23.md"),
    Path("docs/evidence/p0-production/docker-up.md"),
    Path("docs/evidence/p0-production/graph-api-paper.md"),
    Path("docs/evidence/p0-production/live-ui-paper-flow.md"),
    Path("docs/evidence/compose-drill/README.md"),
    Path("docs/evidence/desktop/linux-app.md"),
    Path("docs/evidence/agent-integration/hermes.md"),
    Path("docs/evidence/agent-integration/openclaw.md"),
    Path("docs/release-notes/TEMPLATE.md"),
    Path("CHANGELOG.md"),
    Path("ROADMAP.md"),
}

DISCLAIMER_SOURCE = Path("apps/web/lib/disclaimer.ts")
DISCLAIMER_DOC = Path("DISCLAIMER.md")
README = Path("README.md")
API_DOC = Path("docs/API.md")
NOTICE_START = "<!-- canonical-notices:start -->"
NOTICE_END = "<!-- canonical-notices:end -->"
REQUIRED_NOTICES = [
    "DISCLAIMER_VERSION",
    "DISCLAIMER_SUMMARY",
    "RISK_INTRO",
    "RISK_NOTICE_POINTS",
    "FIRST_RUN_INTRO",
    "FIRST_RUN_POINTS",
    "STRATEGY_CONSENT",
    "BYPASS_CONSENT",
    "REVIEW_MARKER",
]

# Package manifests that declare a licence. sdk-py carries its own Apache-2.0 LICENSE.
LICENCE_MANIFESTS = [
    (Path("package.json"), Path("LICENSE")),
    (Path("apps/desktop/package.json"), Path("LICENSE")),
    (Path("apps/mcp/pyproject.toml"), Path("LICENSE")),
    (Path("packages/sdk-py/pyproject.toml"), Path("packages/sdk-py/LICENSE")),
]


def tracked_markdown() -> list[Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"],
        cwd=ROOT,
        text=True,
    )
    return [Path(line) for line in out.splitlines() if line]


def check_banned_phrases(errors: list[str]) -> None:
    for rel in tracked_markdown():
        if rel in BANNED_PHRASE_ALLOW:
            continue
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        for phrase in BANNED_PHRASES:
            if phrase.lower() in text.lower():
                for i, line in enumerate(text.splitlines(), 1):
                    if phrase.lower() in line.lower():
                        errors.append(f"{rel}:{i}: banned paper-only phrase {phrase!r}")
                        break


def canonical_notices() -> dict[str, str | list[str]]:
    """Parse the notice block the generator reads, so one document is the source."""
    text = (ROOT / DISCLAIMER_DOC).read_text(encoding="utf-8")
    if NOTICE_START not in text or NOTICE_END not in text:
        return {}
    block = text.split(NOTICE_START, 1)[1].split(NOTICE_END, 1)[0]
    raw: dict[str, list[str]] = {}
    current: str | None = None
    for line in block.splitlines():
        heading = re.match(r"^### (\S+)\s*$", line)
        if heading:
            current = heading.group(1)
            raw[current] = []
        elif current is not None:
            raw[current].append(line.strip())
    notices: dict[str, str | list[str]] = {}
    for name, lines in raw.items():
        body = [line for line in lines if line]
        if body and all(line.startswith("- ") for line in body):
            notices[name] = [line[2:].strip() for line in body]
        elif body:
            notices[name] = " ".join(body)
    return notices


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def check_disclaimer(errors: list[str]) -> None:
    notices = canonical_notices()
    for name in REQUIRED_NOTICES:
        if name not in notices:
            errors.append(f"{DISCLAIMER_DOC}: canonical notice {name} is missing")
    source = _norm((ROOT / DISCLAIMER_SOURCE).read_text(encoding="utf-8"))
    for name, value in notices.items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            # The generated module holds JSON string literals, so a notice with a
            # quote or a backslash appears there escaped; accept either form.
            escaped = json.dumps(item, ensure_ascii=False)[1:-1]
            if _norm(item) not in source and _norm(escaped) not in source:
                errors.append(
                    f"{DISCLAIMER_SOURCE}: {name} is not generated from {DISCLAIMER_DOC} "
                    "(run node tools/build-disclaimer.mjs)"
                )
    summary = notices.get("DISCLAIMER_SUMMARY")
    if isinstance(summary, str) and _norm(summary) not in _norm(
        (ROOT / README).read_text(encoding="utf-8")
    ):
        errors.append(f"{README}: missing DISCLAIMER_SUMMARY from {DISCLAIMER_DOC}")


def _manifest_license(path: Path) -> str | None:
    text = (ROOT / path).read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(text)
        return data.get("license")
    m = re.search(r'^license\s*=\s*\{\s*text\s*=\s*"([^"]+)"\s*\}', text, re.M)
    return m.group(1) if m else None


def _license_identity(path: Path) -> str:
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace").lower()
    if "gnu affero general public license" in text and "version 3" in text:
        return "AGPL-3.0-or-later"
    if "apache license" in text and "version 2.0" in text:
        return "Apache-2.0"
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    return first[:80]


def check_licences(errors: list[str]) -> None:
    for manifest, license_file in LICENCE_MANIFESTS:
        manifest_license = _manifest_license(manifest)
        if manifest_license is None:
            errors.append(f"{manifest}: missing license field (expected to match {license_file})")
            continue
        actual = _license_identity(license_file)
        if manifest_license != actual:
            errors.append(
                f"{manifest}: license {manifest_license!r} does not match {license_file} ({actual!r})"
            )


def load_openapi_paths() -> set[tuple[str, str]]:
    spec_path = ROOT / "docs" / "openapi.json"
    if spec_path.exists():
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    else:
        # Import the app to generate the spec. Requires the worktree sources on PYTHONPATH.
        sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))
        for extra in ["packages/adapters/src", "packages/core-py/src", "packages/sdk-py/src",
                      "apps/mcp/src", "services/engine/src", "services/executor/src",
                      "services/ingest/src", "services/agent-runtime/src", "services/harness/src"]:
            p = ROOT / extra
            if p.exists():
                sys.path.insert(0, str(p))
        from ezchain_api.main import app  # type: ignore

        spec = app.openapi()
    paths: set[tuple[str, str]] = set()
    for path, ops in spec.get("paths", {}).items():
        for method in ops:
            if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                paths.add((method.upper(), path))
    return paths


def check_api_reference(errors: list[str]) -> None:
    text = (ROOT / API_DOC).read_text(encoding="utf-8")
    doc_paths: set[tuple[str, str]] = set()
    for m in re.finditer(r"\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*(`[^`]+`)\s*\|", text):
        method = m.group(1).upper()
        raw = m.group(2).strip("`")
        # normalize path params
        path = re.sub(r"\{[^}]+\}", "{param}", raw)
        doc_paths.add((method, path))

    try:
        spec_paths = load_openapi_paths()
    except Exception as exc:
        errors.append(f"API reference check could not load OpenAPI: {exc}")
        return

    # Only require /api/ paths to be documented (health/metrics are documented separately).
    required = {(m, re.sub(r"\{[^}]+\}", "{param}", p)) for m, p in spec_paths if p.startswith("/api/")}
    missing = sorted(required - doc_paths)
    for method, path in missing:
        errors.append(f"{API_DOC}: missing {method} {path} from the API reference")


def main() -> int:
    errors: list[str] = []
    check_banned_phrases(errors)
    check_disclaimer(errors)
    check_licences(errors)
    check_api_reference(errors)
    if errors:
        print(f"docs-check: {len(errors)} problem(s)")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("docs-check: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Render the API route index in docs/API.md from the OpenAPI document.

The route index between the markers is generated. Hand-written prose elsewhere in the
file is left alone. Run from the repository root:

    python tools/gen-api-doc.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = "<!-- BEGIN GENERATED API ROUTES -->"
END = "<!-- END GENERATED API ROUTES -->"


def load_spec() -> dict:
    spec_path = ROOT / "docs" / "openapi.json"
    if spec_path.exists():
        return json.loads(spec_path.read_text(encoding="utf-8"))
    sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))
    for extra in ["packages/adapters/src", "packages/core-py/src", "packages/sdk-py/src",
                  "apps/mcp/src", "services/engine/src", "services/executor/src",
                  "services/ingest/src", "services/agent-runtime/src", "services/harness/src"]:
        p = ROOT / extra
        if p.exists():
            sys.path.insert(0, str(p))
    from ezchain_api.main import app  # type: ignore

    return app.openapi()


def scope_for(method: str, path: str) -> str:
    try:
        from ezchain_api.auth import required_scope  # type: ignore

        if not path.startswith("/api/"):
            return "public"
        return required_scope(method, path)
    except Exception:
        if not path.startswith("/api/"):
            return "public"
        if method.upper() == "GET":
            return "read"
        return "trade"


def purpose_for(op: dict) -> str:
    summary = (op.get("summary") or "").strip()
    desc = (op.get("description") or "").strip().splitlines()
    desc0 = desc[0].strip() if desc else ""
    # Prefer first description line when it is informative; fall back to summary.
    text = desc0 if len(desc0) > len(summary) else summary
    text = text.rstrip(".")
    text = re.sub(r"\s+", " ", text)
    return text or summary or "(no description)"


def render(spec: dict) -> str:
    rows: list[tuple[str, str, str, str]] = []
    for path, ops in spec.get("paths", {}).items():
        for method, op in ops.items():
            if method.upper() not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                continue
            rows.append((method.upper(), path, scope_for(method.upper(), path), purpose_for(op)))
    rows.sort(key=lambda r: (r[1], ["GET", "POST", "PUT", "PATCH", "DELETE"].index(r[0])))
    lines = [
        BEGIN,
        "",
        "| Method | Path | Auth | Purpose |",
        "|---|---|---|---|",
    ]
    for method, path, scope, purpose in rows:
        purpose = purpose.replace("|", "\\|")
        lines.append(f"| {method} | `{path}` | {scope} | {purpose} |")
    lines += ["", END]
    return "\n".join(lines)


def main() -> int:
    spec = load_spec()
    block = render(spec)
    doc = ROOT / "docs" / "API.md"
    text = doc.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        print(f"docs: {doc} is missing API route markers", file=sys.stderr)
        return 2
    new = re.sub(
        re.escape(BEGIN) + r".*?" + re.escape(END),
        block,
        text,
        flags=re.S,
    )
    if new != text:
        doc.write_text(new, encoding="utf-8")
        print("docs: updated API route index")
    else:
        print("docs: API route index up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

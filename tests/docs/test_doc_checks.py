# SPDX-License-Identifier: AGPL-3.0-or-later
"""Doc consistency checks (mode copy, API reference, licence, disclaimer) stay green."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("check_docs", ROOT / "tools" / "check-docs.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_banned_paper_only_phrase_is_caught(tmp_path, monkeypatch) -> None:
    mod = _load()
    bad = tmp_path / "bad.md"
    bad.write_text("This is PAPER only.\n", encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "tracked_markdown", lambda: [Path("bad.md")])
    errors: list[str] = []
    mod.check_banned_phrases(errors)
    assert any("banned paper-only phrase" in e for e in errors)


def test_disclaimer_source_strings_match_docs() -> None:
    mod = _load()
    errors: list[str] = []
    mod.check_disclaimer(errors)
    assert errors == []


def test_licence_manifests_match_licence_files() -> None:
    mod = _load()
    errors: list[str] = []
    mod.check_licences(errors)
    assert errors == []


def test_api_reference_covers_every_public_path() -> None:
    mod = _load()
    errors: list[str] = []
    mod.check_api_reference(errors)
    assert errors == []


def test_api_reference_flags_a_missing_path(tmp_path, monkeypatch) -> None:
    mod = _load()
    doc = tmp_path / "docs" / "API.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("# API\n\nno routes here\n", encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "API_DOC", Path("docs/API.md"))
    monkeypatch.setattr(mod, "load_openapi_paths", lambda: {("GET", "/api/v1/example")})
    errors: list[str] = []
    mod.check_api_reference(errors)
    assert any("missing GET /api/v1/example" in e for e in errors)


def test_licence_mismatch_is_caught(tmp_path, monkeypatch) -> None:
    mod = _load()
    (tmp_path / "LICENSE").write_text(
        "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007\n", encoding="utf-8"
    )
    (tmp_path / "package.json").write_text('{"license":"MIT"}\n', encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "LICENCE_MANIFESTS", [(Path("package.json"), Path("LICENSE"))])
    errors: list[str] = []
    mod.check_licences(errors)
    assert any("does not match" in e for e in errors)


def test_api_reference_generator_is_stable() -> None:
    spec = importlib.util.spec_from_file_location("gen_api_doc", ROOT / "tools" / "gen-api-doc.py")
    gen = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(gen)
    spec_doc = gen.load_spec()
    first = gen.render(spec_doc)
    second = gen.render(spec_doc)
    assert first == second


def test_disclaimer_mismatch_is_caught(tmp_path, monkeypatch) -> None:
    """DISCLAIMER.md is the one source: a stale module and a README without its summary fail."""
    mod = _load()
    (tmp_path / "apps" / "web" / "lib").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "lib" / "disclaimer.ts").write_text(
        'export const DISCLAIMER_SUMMARY = "An older summary."\n', encoding="utf-8"
    )
    (tmp_path / "DISCLAIMER.md").write_text(
        f"{mod.NOTICE_START}\n### DISCLAIMER_SUMMARY\nCanonical summary.\n{mod.NOTICE_END}\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("A README without the summary.\n", encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "DISCLAIMER_SOURCE", Path("apps/web/lib/disclaimer.ts"))
    monkeypatch.setattr(mod, "DISCLAIMER_DOC", Path("DISCLAIMER.md"))
    monkeypatch.setattr(mod, "README", Path("README.md"))
    errors: list[str] = []
    mod.check_disclaimer(errors)
    assert any("missing DISCLAIMER_SUMMARY" in e for e in errors)
    assert any("DISCLAIMER_SUMMARY is not generated" in e for e in errors)
    assert any("canonical notice RISK_INTRO is missing" in e for e in errors)


def _load_licences():
    spec = importlib.util.spec_from_file_location(
        "check_licences", ROOT / "tools" / "check-licences.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    import sys

    sys.modules["check_licences"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_own_root_manifest_is_not_a_dependency(tmp_path) -> None:
    """Our AGPL root manifest passes the dependency audit; an AGPL dependency still fails it."""
    lic = _load_licences()
    (tmp_path / "package.json").write_text(
        '{"name":"ezchain","version":"0.1.0","license":"AGPL-3.0-or-later"}\n', encoding="utf-8"
    )
    report = lic.build_report(tmp_path)
    assert not [e for e in report.errors if "ezchain" in e]

    dep = tmp_path / "node_modules" / "copyleft-dep"
    dep.mkdir(parents=True)
    (dep / "package.json").write_text(
        '{"name":"copyleft-dep","version":"1.0.0","license":"AGPL-3.0-or-later"}\n',
        encoding="utf-8",
    )
    report = lic.build_report(tmp_path)
    assert any("copyleft-dep" in e for e in report.errors)

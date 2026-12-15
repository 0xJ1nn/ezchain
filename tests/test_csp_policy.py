# SPDX-License-Identifier: AGPL-3.0-or-later
"""The web and desktop CSP copies stay byte-identical and script-strict."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps/web/lib/csp.ts"
DESKTOP = ROOT / "apps/desktop/csp.cjs"


def _template(path: Path) -> str:
    """The policy array literal, exact bytes, without the language around it."""
    text = path.read_text(encoding="utf-8")
    start = text.index("= [")
    end = text.index('].join("; ");', start)
    return text[start:end]


def test_web_and_desktop_csp_templates_are_byte_identical() -> None:
    assert _template(WEB) == _template(DESKTOP)


def test_production_policy_has_no_inline_script_or_eval() -> None:
    for path in (WEB, DESKTOP):
        template = _template(path)
        script = next(part for part in template.split('"') if part.startswith("script-src"))
        assert "'nonce-__NONCE__'" in script
        assert "'strict-dynamic'" in script
        assert "unsafe-inline" not in script
        assert "unsafe-eval" not in template

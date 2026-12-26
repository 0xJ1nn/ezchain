# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_missing_spdx_header_fails(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.0.0"\nlicense = "AGPL-3.0-or-later"\n',
        encoding="utf-8",
    )
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "ok.py").write_text(
        "# SPDX-License-Identifier: AGPL-3.0-or-later\nprint('ok')\n", encoding="utf-8"
    )
    (pkg / "bad.py").write_text("print('missing header')\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check-licences.py"), "--root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "missing SPDX header in pkg/bad.py" in result.stderr


def test_next_generated_type_declarations_are_excluded(tmp_path: Path) -> None:
    """`next build` rewrites next-env.d.ts without a header; that file cannot be the proof."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.0.0"\nlicense = "AGPL-3.0-or-later"\n',
        encoding="utf-8",
    )
    generated = tmp_path / "apps" / "web" / "next-env.d.ts"
    generated.parent.mkdir(parents=True)
    generated.write_text('/// <reference types="next" />\n', encoding="utf-8")

    ok = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check-licences.py"), "--root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr

    handwritten = tmp_path / "apps" / "web" / "page.ts"
    handwritten.write_text("export default 1;\n", encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check-licences.py"), "--root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert "missing SPDX header in apps/web/page.ts" in bad.stderr


def test_a_pep621_table_licence_is_read_from_a_pyproject(tmp_path: Path) -> None:
    """tools/check-docs.py reads `license = { text = ... }`; this check must accept it too."""

    def run(licence_line: str) -> subprocess.CompletedProcess[str]:
        (tmp_path / "pyproject.toml").write_text(
            f'[project]\nname = "demo"\nversion = "0.0.0"\n{licence_line}\n', encoding="utf-8"
        )
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check-licences.py"), "--root", str(tmp_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    ok = run('license = { text = "AGPL-3.0-or-later" }')
    assert ok.returncode == 0, ok.stdout + ok.stderr

    wrong = run('license = { text = "MIT" }')
    assert wrong.returncode == 1, wrong.stdout + wrong.stderr
    assert "missing or wrong SPDX in manifest pyproject.toml: 'MIT'" in wrong.stderr


@pytest.mark.parametrize("folder", [".worktrees", ".claude/worktrees"])
def test_other_checkouts_inside_the_repository_are_not_scanned(tmp_path: Path, folder: str) -> None:
    """A second checkout is checked on its own; its paths do not follow this one's policy."""
    spec = importlib.util.spec_from_file_location("licences", ROOT / "tools/check-licences.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    copy = tmp_path / folder / "branch"
    (copy / "packages/sdk-py").mkdir(parents=True)
    (copy / "packages/sdk-py/a.py").write_text("# SPDX-License-Identifier: Apache-2.0\n")
    installed = copy / "node_modules/left-pad"
    installed.mkdir(parents=True)
    (installed / "package.json").write_text('{"name": "left-pad", "version": "1.0.0"}')

    assert module.check_first_party_spdx(tmp_path) == []
    assert module.node_declarations(tmp_path) == []

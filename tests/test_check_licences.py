# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_missing_spdx_header_fails(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.0.0"\nlicense = "AGPL-3.0-or-later"\n',
        encoding="utf-8",
    )
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "ok.py").write_text("# SPDX-License-Identifier: AGPL-3.0-or-later\nprint('ok')\n", encoding="utf-8")
    (pkg / "bad.py").write_text("print('missing header')\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check-licences.py"), "--root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "missing SPDX header in pkg/bad.py" in result.stderr

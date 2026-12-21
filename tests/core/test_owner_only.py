# SPDX-License-Identifier: AGPL-3.0-or-later
"""Owner-only files: mode 0600 on POSIX, an explicit refusal where there is no mode.

Windows ignores the mode argument of ``chmod``/``open`` and has no 0600; an ACL
decides access there. A file that is meant to be owner-only must not be written
world-readable just because the host cannot express the mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from ezchain_core import filelock


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no file mode")
def test_owner_only_sets_mode_0600(tmp_path: Path) -> None:
    path = tmp_path / "secret.json"
    path.write_text("{}", encoding="utf-8")
    path.chmod(0o644)

    filelock.owner_only(path)

    assert path.stat().st_mode & 0o777 == 0o600


def test_owner_only_refuses_when_the_platform_has_no_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "secret.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(filelock.sys, "platform", "win32")

    with pytest.raises(PermissionError):
        filelock.owner_only(path)

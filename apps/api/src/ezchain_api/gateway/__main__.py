# SPDX-License-Identifier: AGPL-3.0-or-later
"""Allow the supervised unit to be started with ``python -m ezchain_api.gateway``."""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())

# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the ML reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from ml import TinyScore  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = TinyScore()
    features = {"returns": [0.01, -0.02, 0.03]}
    return {
        "slot": "ml",
        "plugin": "template.ml.tiny_score",
        "methods": {
            "models": {"ok": True, "value": impl.models()},
            "score": {"ok": True, "value": impl.score(features)},
            "forecast": {"ok": True, "value": impl.forecast(features, 2)},
        },
    }

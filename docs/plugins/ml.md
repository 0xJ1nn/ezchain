# ML mode slot

[All slots](README.md)

An ML plugin scores or forecasts features the host supplies. A strategy or the agent may
ask an enabled plugin for a score. A score is advice: the existing decision path may use or
refuse it. This slot makes no claim about outcomes.

## Contract

`ezchain_sdk.plugin.slots.ml.MLMode`

| Method | Returns |
|---|---|
| `models()` | array of `model_id`, `version`, `input_schema` |
| `score(features)` | `model_id`, `version`, `score`, `input_schema` |
| `forecast(features, horizon)` | array of `model_id`, `version`, `horizon`, `value`, `observed_at` |

Every result carries the model id, version and input schema it was produced with, so a later
reader can tell which model produced it. Capability: `read_market`; scope `read`.

## Manifest

`kind` is `ml`. `capabilities` is `read_market`; `required_scopes` is `read`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/ml/` — a dependency-free model that takes
the mean of supplied returns. It never reads a chain, opens a socket or holds a key.
Check it with `ezchain-plugin test --path <dir>`.

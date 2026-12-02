# Data source slot

[All slots](README.md)

A data source supplies prices, metadata, wallet activity or news. Every value carries its
source and its age. An unknown or stale observation is refused under the same fail-closed
rules the host uses for its own sources; a missing source is never read as a fresh zero.

## Contract

`ezchain_sdk.plugin.slots.data_source.DataSourceSlot`

| Method | Returns |
|---|---|
| `fetch(kind, chain)` | `value`, `source`, `observed_at`, `age_seconds` |

Capability: `read_market`; scope `read`.

## Manifest

`kind` is `data_source`. `capabilities` is `read_market`; `required_scopes` is `read`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/data_source/` — one fixed observation whose
source and age travel with the value. Check it with `ezchain-plugin test --path <dir>`.

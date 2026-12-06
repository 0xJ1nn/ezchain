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

## Built-in consumer: token safety

The first data source the platform itself consumes is the token safety check behind the
new-pairs feed (`packages/adapters/src/ezchain_adapters/safety.py`, wired in
`apps/api/src/ezchain_api/services/safety.py`). It emits the same four fields every sourced
value carries — the report, its source, when it was observed and its age — and the feed
takes the checker as an injected dependency, so a plugin-backed implementation can replace
it without changing the read model. The host refuses its verdict unless every named check is
positive, exactly as it refuses a stale value. See `docs/CHAINS.md` §4.1 for the checks,
the source and its terms.

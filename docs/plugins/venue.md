# Venue slot

[All slots](README.md)

A venue plugin supplies quotes and markets through the adapter contract. Adapter internals
are unchanged. A quote carries a source and an observation time; the host applies
fail-closed rules before any quote can reach the ledger. A venue never signs or writes it.

## Contract

`ezchain_sdk.plugin.slots.venue.VenueConnector`

| Method | Returns |
|---|---|
| `quote(chain, token_address, side, amount_usd)` | quote with `source` (`name`, `url`, `observed_at`) |
| `markets(chain, query, limit)` | array of markets with a `source` each |

A quote has `chain`, `token_in`, `token_out`, `side`, `amount_in`, `amount_out`, `price`,
`fee_usd`, `route` and `source`. A market has `chain`, `address`, `symbol`, `price_usd`,
`liquidity_usd` and `source`. Capability: `read_market`; scope `read`.

## Manifest

`kind` is `venue`. `capabilities` is `read_market`; `required_scopes` is `read`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/venue/` — fixed test vectors, not a
supported venue. Check it with `ezchain-plugin test --path <dir>`.

# Strategy slot

[All slots](README.md)

A strategy proposes intents from closed bars or a timer. The host checks every intent
through `Intent → RiskDecision → Quote → Order → Fill → Journal`; the plugin never signs
and never writes the ledger. An order past a limit is refused under agent rules.

## Contract

`ezchain_sdk.plugin.slots.strategy.StrategySlot`

| Method | Returns |
|---|---|
| `on_candle(ctx, candle)` | array of intents for the latest closed bar |
| `on_timer(ctx)` | array of intents when no primary timeframe is declared |

An intent has `side`, `notional_usd`, `reason`, `dedupe_key`, `limit_price`, `ttl_s` and
`size_pct`. Lifecycle hooks `on_start`, `on_signal`, `on_fill`, `on_stop` and `state` are
optional. Capabilities: `read_market`, `read_account`, `propose_order`; scopes `read` and
`trade`.

## Manifest

`kind` is `strategy`. `capabilities` names the slot's capability set; `required_scopes`
names `read` and `trade`. A key, a ledger write or an undeclared host is refused at load.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/strategy/` — a mean-reversion example on
test vectors. Check it with `ezchain-plugin test --path <dir>`.

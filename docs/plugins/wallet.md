# Wallet slot

[All slots](README.md)

A wallet connector lists balances, builds an unsigned transaction and asks the user's own
wallet to sign. The plugin never holds a key: signing is a request the host routes to the
user's wallet, and the core records the result.

## Contract

`ezchain_sdk.plugin.slots.wallet.WalletConnector`

| Method | Returns |
|---|---|
| `list_balances(address)` | array of `chain`, `address`, `symbol`, `amount`, `decimals`, `source`, `observed_at` |
| `build_transaction(request)` | `chain`, `from_address`, `to_address`, `value`, `data`, `nonce`, `chain_id` |
| `request_signature(transaction)` | `request_id`, `wallet`, `unsigned_transaction`, `status` |

Capabilities: `read_account`, `sign_request`; scopes `read` and `trade`. A key, a signature
returned by the plugin or a ledger write is refused at load.

## Manifest

`kind` is `wallet`. `capabilities` is `read_account` and `sign_request`; `required_scopes`
is `read` and `trade`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/wallet/` — test-vector balances and a
pending signature request. Check it with `ezchain-plugin test --path <dir>`.

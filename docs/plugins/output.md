# Output slot

[All slots](README.md)

An output plugin notifies, posts a webhook or exports data the host hands it. It never reads
account or ledger state and holds no key. Network hosts are declared in the manifest before
the plugin runs.

## Contract

`ezchain_sdk.plugin.slots.output.OutputSlot`

| Method | Returns |
|---|---|
| `notify(message, level)` | `channel`, `id`, `status`, `payload` |
| `webhook(url, payload)` | `channel`, `id`, `status`, `payload` |
| `export(format, rows)` | `channel`, `id`, `status`, `payload` |

Capability: `emit_output`; scope `config`.

## Manifest

`kind` is `output`. `capabilities` is `emit_output`; `required_scopes` is `config`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/output/` — emits receipts and makes no
network call. Check it with `ezchain-plugin test --path <dir>`.

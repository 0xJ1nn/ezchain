# AI provider slot

[All slots](README.md)

An AI provider supplies chat models to the agent through the provider registry. Credentials
are resolved by the host; no key, token or provider secret crosses this contract. A provider
never holds a key of its own.

## Contract

`ezchain_sdk.plugin.slots.ai_provider.AIProviderSlot`

| Method | Returns |
|---|---|
| `models()` | array of `model_id`, `provider`, `context_window` |
| `complete(model_id, messages)` | `model_id`, `content`, `usage`, `observed_at` |

Capability: `provide_model`; scope `config`. An `api_key` or any other key material in a
declaration or a result is refused at load.

## Manifest

`kind` is `ai_provider`. `capabilities` is `provide_model`; `required_scopes` is `config`.

## Template

`packages/sdk-py/src/ezchain_sdk/templates/slots/ai_provider/` — a deterministic echo model
with no provider key. Check it with `ezchain-plugin test --path <dir>`.

# Plugin slots

A capability a third party may supply is a plugin slot. Each slot has one typed contract,
one manifest and the isolation host. A plugin never sees a key and never writes the ledger;
it proposes data or intents, and the core checks, records and signs.

Plugins are off until the user turns one on.

| Slot | Supplies |
|---|---|
| [Strategy](strategy.md) | Signals or intents from market data |
| [ML mode](ml.md) | Scores and forecasts from features |
| [Wallet](wallet.md) | Balances, an unsigned transaction, a request for the user's wallet to sign |
| [Venue](venue.md) | Quotes and markets behind the adapter contract |
| [AI provider](ai-provider.md) | Chat models through the provider registry |
| [Data source](data-source.md) | Prices, metadata, activity or news with source and age |
| [Output](output.md) | Notifications, webhooks and exports |

## Manifest and test

Every plugin ships an `ezchain.plugin.json` manifest. It declares `schema`, `id`, `name`,
`version`, `kind`, `capabilities`, `required_scopes`, `compatibility`, `config_schema`,
`license`, `author` and `source_hash`, and may add `description`, `entrypoint`, `slot`,
`chains`, `venues`, `data_scopes`, `modes`, `timeframes`, `sdk`, `access` (the `read` and
`write` scopes it needs), `network_hosts` (the hosts it may reach) and `limits` (numeric
resource bounds). Loading is strict: an unknown
key, kind, capability or scope is refused before any plugin process starts. A plugin
declares no key and no ledger write, and a contract result that carries one is refused.

Check a plugin folder before installing it:

```bash
ezchain-plugin test --path <dir>
```

The command validates the manifest first, then runs the slot's contract probe in the
isolation host. It exits 0 for a conforming plugin and non-zero with a reason for a bad
manifest or a contract violation.

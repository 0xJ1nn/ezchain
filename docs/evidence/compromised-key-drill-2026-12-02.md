# Compromised-key drill transcript

Run by `python tools/ops/compromised_key_drill.py` on this machine. Every time below is read from the process clock; the kill switch's own `updated_at` is the persisted audit timestamp.

| Step | Observed at (UTC) |
|---|---|
| Detection (drill starts) | `2026-12-01T21:52:51.319375+00:00` |
| Kill switch armed (persisted) | `2026-12-01T21:52:51.339091+00:00` |
| Test key revoked (sealed record removed) | `2026-12-01T21:52:51.927717+00:00` |

**Time to kill: 0.020 s — under the 60 s bound.**

## What the drill proved

- The authenticated `POST /api/v1/system/kill-switch` route returned 200 and persisted `active: true` with reason `drill: suspected signing-key compromise`.
- A new buy through the executor refused with `KILL_SWITCH_ACTIVE`.
- The test wallet `21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9` (handle `h-661f3af3bed23b826025d12e8deb09de`) could unlock before revocation.
- After the sealed record was removed, unlock refused with `CorruptVaultFile`.
- Sweep: not performed: the paper stack holds no funds to sweep.
- Post-mortem template: `docs/postmortems/TEMPLATE.md`.

## What this drill did not cover

- A real hardware device or a real OS keychain on another operating system.
- A live venue, real funds, or a real key. The key is the published RFC 8032 test vector and the database is a throwaway SQLite file.
- The scheduler and market clients are not started; they do not touch the switch, and starting them would need network access.

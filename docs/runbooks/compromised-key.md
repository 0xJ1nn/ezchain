# Compromised key — detect, kill, revoke, sweep, disclose

Use this when a signing key, an exchange API key, a vault passphrase or the host that
holds them may be in someone else's hands. Speed first: an armed switch stops new risk in
one authenticated call, and a revoked credential is dead on the next request.

The measured drill is [`docs/evidence/compromised-key-drill-2026-12-02.md`](../evidence/compromised-key-drill-2026-12-02.md).
The one-line summary of this page is the same procedure the drill rehearses.

## Who does what

| Role | Owns | Authority |
|---|---|---|
| On-call operator | Arm the kill switch, stop the executor, preserve logs | any authenticated operator with `admin` scope |
| Key owner | Revoke their own agent/CEX keys; sweep funds from their own wallet | the credential's owner |
| Maintainer | Rotate the signing key, publish disclosure, own the post-mortem | Red-action authority (`SAFETY.md` §1–§2) |
| Everyone else | Do not restart anything, do not wipe the host | — |

One person is the **incident lead** for the whole event: they say when the switch can be
released and when the event is closed.

## The first sixty seconds

1. **Arm the kill switch** (the only step that must happen before anything else).
2. **Stop the executor** so no in-flight signature can be produced.
3. **Write the detection time down** — the switch's own `updated_at` is the persisted
   audit timestamp and the number the drill measures.

## 1. Arm the kill switch

```bash
curl -fsS -X POST "$EZCHAIN_API_URL/api/v1/system/kill-switch" \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"active":true,"reason":"incident: suspected signing-key compromise"}'
```

The response carries `active: true`, the reason and `updated_at`. Confirm it with a read:

```bash
curl -fsS "$EZCHAIN_API_URL/api/v1/system/kill-switch" \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN"
```

An armed switch refuses every new buy at the executor (`KILL_SWITCH_ACTIVE`) and still
lets a reduce-only exit settle. It is persisted, so it survives a restart.

## 2. Stop the executor

```bash
# Compose deployment
docker compose -f infra/compose.yaml stop executor

# systemd deployment
sudo systemctl stop ezchain-executor

# A source checkout: stop the process that holds the vault daemon
pkill -f 'ezchain_executor.daemon' || true
```

If the executor is not running, say so in the record; do not start it to "check".

## 3. Revoke, in this order

Every command below is authenticated with the deployment token or an `admin`-scoped key.
Revoking an already-revoked credential is a `404`; that is not a failure.

```bash
# Agent keys (hash-at-rest, revocable)
curl -fsS -X DELETE "$EZCHAIN_API_URL/api/v1/agent/keys/$KEY_ID" \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN"

# Exchange / provider keys
curl -fsS -X DELETE "$EZCHAIN_API_URL/api/v1/provider-keys/$KEY_ID" \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN"
```

**Signing key.** This build has no authenticated revocation route yet (tracked in #224);
the executor library has the rotation and revocation seam, not the product route. Until
it ships, treat the signing key as unrecoverable:

1. Stop the vault daemon (step 2).
2. Preserve `vault.json` as evidence (copy it, mode 0600, do not open it).
3. Move the vault file out of service: `mv "$EZCHAIN_DATA_DIR/vault.json" \
   "$EZCHAIN_DATA_DIR/vault.json.compromised"`.
4. Import a new key into a fresh vault with the reviewed import path; never reuse the
   passphrase or the old key.

A revoked signing key must never sign again. The drill proves the storage-level effect:
after the sealed record is removed, unlock refuses (`CorruptVaultFile`).

## 4. Sweep

There is no sweep command in this build: a sweep is a transaction the owner signs in their
own wallet, not a server operation. Use a known-good device (hardware preferred), move the
remaining assets to a new address, and record the transaction signatures. Never type a
seed or a private key into a shell, a chat or a ticket.

For a paper deployment there is nothing to sweep; say that in the record instead of
inventing a transfer.

## 5. Preserve evidence

Do this before restarting the host:

```bash
EV="evidence/incident-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$EV"
docker compose -f infra/compose.yaml logs --no-color > "$EV/compose.log"
python -m tools.ops backup --database "$EZCHAIN_DATABASE_URL" --dest "$EV"
cp "$EZCHAIN_DATA_DIR/vault.json.compromised" "$EV/vault.json" 2>/dev/null || true
```

Keep the audit trail, the switch's `updated_at`, the revoked key ids and the sweep
signatures. Do not edit a log and do not wipe the host.

## 6. Disclose and write the post-mortem

Follow the disclosure process in [`SECURITY.md`](../SECURITY.md): private advisory, 90-day
window, never a public issue with a working exploit or key material. Publish the
post-mortem within seven days, using [`docs/postmortems/TEMPLATE.md`](../postmortems/TEMPLATE.md).
The test that would have caught the incident lands before the fix is announced
(`SAFETY.md` §7).

## The drill

```bash
P=$(ls -d "$PWD"/packages/*/src "$PWD"/apps/*/src "$PWD"/services/*/src | tr '\n' ':')
env -u PYTHONPATH PYTHONPATH="$P" .venv/bin/python tools/ops/compromised_key_drill.py \
  --output docs/evidence/compromised-key-drill-2026-12-02.md
```

The drill drives the real system router and bearer middleware on a throwaway SQLite
database, arms the persisted switch, runs a buy through the executor, and revokes a
published RFC 8032 test key from a throwaway vault. It prints the measured time-to-kill and
exits non-zero if it is 60 seconds or more. The transcript records the three timestamps and
what was not covered (hardware, another OS's keychain, live funds).

Re-run it after a change to the switch, the executor's kill-switch read, or the vault
storage format, and commit the new transcript beside the old one only when it replaces the
same date.

## What the drill does not prove

- A hardware wallet or an OS keychain on another operating system.
- A live venue or real funds.
- A real key: the drill uses a published test vector and a throwaway database.

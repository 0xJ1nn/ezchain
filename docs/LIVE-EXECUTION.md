# LIVE EXECUTION — the real-money contract (v1)

Status: **contract for live trading.** Normative together with [SECURITY.md](SECURITY.md)
§1–§3 and [ARCHITECTURE.md](ARCHITECTURE.md). ADR-0026 records the decision. Paper and
live are designed to share one pipeline — `Intent → RiskDecision → Quote → Order → Fill →
Journal` — with only the custodian (executor) and the venue transaction differing.

## 0. What exists in this build

This document is the contract for a system that is **partly built**. Read this table before
treating any section below as a description of running code; where the two disagree, the
code is right and this table is the index.

| Contract element | In this build |
|---|---|
| The one pipeline (`services/executor`, `Intent → … → Journal`) | **Built**, behind the `Venue` protocol, with a fake venue and 18 transaction-binding tests |
| User-signed order flow (§3.2a) | **Superseded for 0.1.0 by ADR-0055**: a local encrypted trading vault is the live signer, and this path ships in 0.1.1 (L8). **Built as an executor seam and web wallet slots**: the executor prepares, binds and simulates unsigned bytes; a Solana wallet returns a signature over them, and an EVM wallet sends the executor's transaction object itself, verified on-chain before the journal. A changed byte, an on-chain mismatch, a changed approval or a venue digest refuses. No key reaches the browser. **Not wired to a live API route or a shipped wallet SDK**, and no real simulation transport is supplied here. |
| Live gate wrapper and mode-tagged results (§3.3) | **Built**: `LiveExecutionPipeline` refuses a live run before any stage without a verified signed gate, and stamps `paper` or `live` on results and reconciliation rows. It does not create, sign or store a gate record; `LIVE_EXECUTOR_SHIPPED` stays false. |
| Live readiness and the switch request (§4) | **Built as a refusal surface**: the ordered checks are read at `GET /api/v1/vault/live-readiness` and a switch request names the first failed one at `POST /api/v1/vault/live/switch`. The shipped check is false, so live is always refused and named; paper is always granted. The route flips no process setting. |
| Signing boundary: decode and bind before any signer runs | **Built** |
| Chain-native decoders/builders and submission-only broadcast (§5) | **Built** for five families (Solana now also reads v0 messages with ALT resolution and structural binding, L1 #886): real Solana/EVM/TON/Sui/Cosmos unsigned-byte decoders feed the trust `decode_and_bind` boundary, builders speak `TransactionAdapter.prepare`, and broadcast is idempotent/time-bounded. A venue injects `RegistryTransactionAdapter` for its chain, and an unregistered chain refuses with `TRANSACTION_BUILD_FAILED` instead of a generic builder. **Not built:** signing, `Fill`, `Venue.submit` wiring. An RPC hash is a `submitted` receipt, never a fill. The adapter, simulation and reconciliation rehearsal is recorded in `docs/evidence/live-rehearsal/README.md`. |
| Read-only chain confirmation/status and executor reconciliation seam (§6) | **Built**: typed `confirmed`/`failed`/`pending`/`unknown` readers over documented RPC shapes, plus `ChainConfirmationVenue` for the existing outbox. A confirmed hash maps to `unknown` for the outbox because no executed amount is proven, so no claim journals from status alone. |
| Sui signed transport (§5) | **Built as a request shape only**: `SignedTransaction` carries an optional *public* key so the adapter can serialize `flag‖sig‖pk`. Sui Foundation disabled legacy JSON-RPC on mainnet in July 2026, so this shape is not live-ready; no node was contacted. |
| Scoped local session keys for automation (§2.1) | **Built as a contract and executor seam**: chain and token allow-list, per-trade and per-day USD caps, expiry, spend counter and one-step revocation, checked before any signer is called. **Not wired to the agent/strategy order caller or to a shipped OS-keychain backend**; no key material is created or stored here. |
| CEX credentials and trade-only reference adapter (§2.2) | **Built as a contract and reference**: an opaque OS-keychain reference with withdrawal permission observed at setup (warning when enabled or unknown), a vault gate that allows trade operations only, and one reference adapter with no withdrawal method. **No real exchange is supported or contacted**; no keychain backend is shipped here. |
| Custody seam: `KeyHandle`, `SignerTransport`, typed refusals | **Built** — a *seam*, with a fake transport in tests; no shipped device or local-vault transport |
| Key rotation and revocation with a fill fingerprint (§2.2) | **Built** — `ezchain_executor.rotation`; the authenticated routes `POST /api/v1/vault/keys/rotate` and `/keys/revoke` mint the Red-action grant |
| Local vault daemon: a fixed set of operations over a unix socket or loopback, two per-start secrets (§2.2) | **Built** — `ezchain_executor.daemon` and the API client `ezchain_api.services.vault_daemon` that relays to it |
| Start-up mode/endpoint guard (§2.2) | **Built** — paper refuses a mainnet RPC endpoint before anything is signed |
| Custody seam: `KeyHandle`, `SignerTransport`, typed refusals | **Built** — a *seam*, with a fake transport in tests. The device path is built: `DeviceSigner` + `HttpDeviceChannel` hand an immutable approval to the owner's wallet and accept only a matching signature; the local vault keeps its own path |
| Broadcast outbox and reconciliation of claims without a journal | **Built** (plus L4 #893: same-bytes resend never re-signs, and a blockhash is proven expired only by a passed finalized height followed by an explicit not-found status) — `FileAttemptLog` + `Reconciler`; the durable log must be injected, the in-memory default is not durable. Claims age from `in_flight` to `unconfirmed` to `stuck`, and one unresolved claim quarantines its wallet |
| Executor HTTP service, `executor_client`, HMAC loopback (§1) | **Not built** — no FastAPI app, no client module, no port |
| The host vault CLI and idle auto-lock (ADR-0055, L8 #895) | **Built**: `ezchain-vault import|serve|unlock|lock|status|session-scope`, with no-echo stdin import, a daemon that starts locked and auto-locks when idle, and public-field audit lines. The daemon holds unattended orders to the wallet's session scope. `serve` runs the signer process over the encrypted vault: it opens one key per unlock, checks that the key is the account the file names, and forgets it on a lock, an idle timeout or a stop. It is not wired into the live order path. |
| The Solana live venue (ADR-0060 §1-5, L5 #894) | **Built**: `JupiterLiveVenue` prices, builds, broadcasts and reads back a USDC swap through the one pipeline; `solana_swap` reads the amount, the floor and the wallet's own accounts from the bytes to be signed; `SolanaEffectSimulation` compares the wallet before and after a simulation. Solana is the one chain that declares `live_execute`, which says that a venue exists and nothing more. |
| The live composition (ADR-0060 §8, L7 #896) | **Built, never constructed in this build**: `services/live_execution.py` wires the venue, the signer process, the simulation, the durable outbox, the spend limits, the kill switch and the live book into one `ExecutionPipeline`, only when the derived mode is live and every other precondition holds. `LIVE_EXECUTOR_SHIPPED` is false, so the live routes answer 503 and `/api/v1/vault/live-readiness` names what is missing. Paper orders run through the same pipeline (#889). |
| Encrypted `vault.json` with argon2id + AES-GCM (§2) | **Built**: versioned record, Argon2id KEK, AES-256-GCM with the header as associated data, typed refusals, import, and first-run creation from an operator-supplied seed. No signing transport, CLI or auto-lock wiring |
| Simulate port and `SIMULATION_FAILED` (§3.4) | **Built as a keyless chain-adapter port** (plus L2 #892: the wallet-effect check binds the simulated balance diffs to the approval: spend, floor, other accounts, and the SOL cost): built bytes are bound to the approval, simulated through an injected read-only transport, and a failure, an ambiguous response or a changed chain/address refuses with a typed code. No money fact leaves the result. It is a pre-sign stage of the executor pipeline, required in live mode: a refusal keeps its typed code, is recorded in the durable outbox log and never reaches the signer. |
| Live tables `live_intents` / `live_orders` / `live_fills` (§3.1) | **Not built** — no live tables exist |
| Live spend caps and per-chain enable gates (§4.1) | **Built** in core and the pipeline, inert by default: zero caps and no enabled chain refuse every live order until an operator sets a budget |
| Live ledger book (§3.8) | **Partition and live writer built (L6, #888).** `ledger_entries.book` is `paper` or `live` (ADR-0056), derived from the server's mode; accounts keep their names instead of gaining a `live:` prefix. The live writer (`services/live_book.py`) books a receipt-derived Fill with `book=live`, idempotent on the claim id; the paper order service remains the paper writer. |
| Receipt → Fill from the wallet's balance deltas (ADR-0060 §5, L3 #887) | **Built as a keyless reader**: `solana_receipt.fill_from_receipt` builds the Fill from raw integer token deltas and lamport balances, describes the traded asset on both sides (quantity is the output for a buy and the input for a sell; notional is the trade's USD value; price is USD per traded unit), excludes the network fee and ATA rent from a native-SOL input, prices the fee at the caller's SOL price, and refuses an unreadable document, a receipt whose fee payer is not the wallet, or one over the approval. Not yet wired into a live venue (L5). |
| On-chain balance reconciliation and `RECONCILE_DRIFT` (§6) | **Built and composed at boot when a chain endpoint is configured.** `apps/api/src/ezchain_api/services/onchain.py` compares a book's positions with an injected chain capability, quarantines a drift, and never rewrites a row; `services/onchain_reconcile.py` runs one pass at boot and then every interval from `apps/api/src/ezchain_api/main.py`. Unconfigured, it runs nothing |
| `LIVE_EXECUTOR_SHIPPED` flipped, a live intent executed | **False** — mode `live` refuses with `GATE_NOT_MET` |

The pipeline's real success and refusal codes are the taxonomy in
[REASON-CODES.md](REASON-CODES.md); anything named in this document but absent there is a
plan, not a code.

The reference pipeline is implemented once, in
`services/executor/src/ezchain_executor/pipeline.py`. Its stages are the typed objects in
`ezchain_core.execution` (`Intent`, `RiskDecision`, `Quote`, `Order`, `Fill`, `Journal`);
the venue sits behind the core `Venue` protocol, so paper, testnet and live differ only by
the adapter and the custodian injected. Paper orders use it as well: the API paper order
service (`apps/api/src/ezchain_api/services/paper.py`) claims the order and re-reads the
position under the account lock, then runs the pipeline inside that same transaction with a
venue whose receipt is the quote. Only paper may supply its own risk gate, because a
person's own paper limits are warnings; a live or testnet pipeline refuses one. Both books
are written by `services/ledger_write.py`. The executor runner fails closed: a buy
with no market snapshot is denied before any venue call, a missing or non-executable quote
produces no order, a stale quote or missing snapshot is denied after the quote stage for
both sides, and an unreadable kill switch refuses. Duplicate intents are deduped on the
idempotency key bound to the payload before the venue is quoted, so a retry yields one
order and one fill, while the same key with a different payload is a conflict. A
reduce-only exit is sized to the held position, re-bounded against it before submit, and is
never capped below it. The runner never writes the ledger: it appends a balanced `Journal`
through a sink, and only from the venue receipt.

With a signing boundary configured, what is signed is provably what was approved. The
venue adapter receives an immutable `ezchain_core.signing.ApprovedIntent` (chain, cluster,
mint, side, amount, minimum output, recipient, program id, idempotency key) and returns
bytes; it is not handed the order or the quote, so it has no second source of truth. The
pipeline itself decodes those bytes and compares every one of those fields with the
approval before any signer runs: a swapped mint, an inflated amount, a changed recipient, a
foreign program, another cluster, the wrong side, a lowered floor or a replaced key refuses
with its own `TRANSACTION_*` code and no signature. Because the check is in the pipeline,
not in the signer, a substitute or buggy `TransactionSigner` cannot disarm it; a signer that
also checks keeps that as defence in depth rather than as the guarantee. The signature that
returns is verified again against the pipeline's decode — the approval it carries must be
the approved one (`TRANSACTION_APPROVAL_MISMATCH`) and its bytes and digest must be the ones
that were bound. The signed payload's SHA-256 digest is then carried through submission, and a
receipt that does not echo it is refused (`TRANSACTION_DIGEST_MISMATCH`) and never
journaled. Paper may run without a boundary and submits unsigned; a pipeline in any other
mode refuses an unsigned submit with `SIGNING_BOUNDARY_REQUIRED` before the venue is
called.

Live also requires custody, not just a boundary (ADR-0040). Custody is the user's: a key is
added by its owner, addressed by a `KeyHandle` that names that owner, and signed through
the `Vault` seam. A signer that carries no signable per-user handle — a bare in-memory key
ring — refuses in live with `VAULT_BOUNDARY_REQUIRED` before the venue, because a key
nobody custodies must not spend real money. A watch-only handle cannot sign and refuses
there too. The device is one custody option among `local_vault` and `hardware`, behind a
vendor-agnostic `SignerTransport`, so an unreachable device, a declined approval, an
unknown handle, a locked signer or a device that answers for another key each produce no
signature and one typed reason.

The device path is built as a `VaultBackedSigner`, not as a second pipeline.
`DeviceSigner` decodes the prepared bytes and compares them with the approved intent
before it builds a `DeviceApproval`; only a matching request crosses the `DeviceChannel`.
The request carries the chain, cluster, mint, side, amount, floor, recipient, program,
idempotency key, both digests and the raw bytes — public facts only, with no field a key,
seed or passphrase could occupy. `HttpDeviceChannel` is the wire transport to the owner's
relay: a refusal status is a decline, a transport error is unreachable, and a body that is
not a signature is malformed. The answer must name the handle's fingerprint and echo both
digests, so a device that signs different bytes, answers for another key or stays silent
produces no order and no journal row. The local-vault path is untouched and independent:
it never consults the device.

## 1. Deployables and trust

```
web ──proxy──▶ api (+ inline engine) ──HMAC/loopback──▶ executor ──▶ RPC / venue APIs
                     │ Postgres (orders, ledger, intents)        │ vault file (0600)
```

**None of this topology is deployed yet** (§0): `services/executor` is a library with no
HTTP app, no client module and no port. The box below is the design the boundary must
satisfy when it is written, kept here because the custody argument depends on it.

- `services/executor` is the intended separate process (`ezchain-executor`, FastAPI on
  `127.0.0.1:8100` or a unix socket). It is the **only** code meant to import signing
  libraries (`solders`, `eth-account`) or read the vault. `apps/api` and the engine would
  talk to it only through `ezchain_api.executor_client` with a per-request HMAC
  (`EZCHAIN_EXECUTOR_SECRET`, ≥ 32 bytes) over `intent_id|ts|body-sha256`, 30 s skew. The
  gate already refuses to run with that variable set, so a test can never inherit one.
- The executor is to expose **no generic sign endpoint**. Endpoints: `GET /health`,
  `GET /wallets` (public addresses only), `POST /vault/unlock`, `POST /vault/lock`,
  `POST /intents/{intent_id}/execute`, `GET /intents/{intent_id}`.
- The executor re-reads the kill switch and the live-arm state before every signature (fail
  closed if unreadable) and re-validates the intent (amount ≤ approved, wallet, chain, side,
  venue, expiry ≤ 60 s). The kill-switch half of that is built in the pipeline; the arm
  state has no reader because there is no arm flow.

## 2. Vault

**The custody seam and an encrypted file (import, or first-run creation from an
operator-supplied seed) are built** (§0).
`services/executor/src/ezchain_executor/vault.py` holds the signing seam: a
`SignerTransport`, a `HardwareSignerVault` over it, a `VaultTransactionSigner` that binds
a prepared transaction to an `ApprovedIntent`, and one typed refusal per failure.
`vault_local.py` holds import validation, the versioned record and
`EncryptedLocalVaultStore`. The store seals an imported secret with Argon2id
(`argon2-cffi`) and AES-256-GCM (`cryptography`) into a mode-0600 file written atomically,
and binds the version, id, family, address, fingerprint, KDF parameters and nonce as AEAD
associated data. The vault passphrase must be non-empty, and version 1 reads only the
reviewed Argon2id parameters this build writes; a header that asks for more work is
refused before the KDF runs. Files over 8 MiB are refused before parsing. BIP39
sentences are checked with `mnemonic`, including the optional passphrase. Derivation
paths are bound as public metadata; no child key is derived here. Unlock compares the
handle's owner, custody, address, chain and fingerprint before authenticating, and
returns a `KeyHandle`, never the bytes it opened.

What the rest of this section describes is still a design, not running code:

- File `${EZCHAIN_DATA_DIR}/vault.json`, mode 0600. One record per key: `{id, label,
  family (svm|evm), address, fingerprint, kdf: {alg: argon2id, salt, t: 3, m: 65536, p: 1},
  cipher: {alg: aes-256-gcm, nonce, ct}, created_at}`. The KEK comes from Argon2id over the
  owner's vault passphrase with that record's salt; the imported secret is sealed under
  the KEK.
- Unlock is explicit (passphrase, plus TOTP when 2FA is enabled) and auto-locks after
  `EZCHAIN_VAULT_IDLE_MINUTES` (default 30). With
  `EZCHAIN_VAULT_AUDIT_LOG` set to a file path, every unlock, lock and sign appends one
  public-field audit line. **Without it the daemon keeps no audit trail.** The passphrase
  and the idle auto-lock are built; TOTP is not.
- Keys are **imported only**: no generation, export, recovery kit or browser key entry.
  Import runs on the host with `ezchain-vault import`. The public address and fingerprint are supplied by the caller, because
  this tier has no chain signing library and derives neither. The encrypted file is the
  only persistence, not a backup product.
- The API stores wallet metadata (`wallets` table: id, label, family, address, custody
  `local_vault|watch`, chains, policy) — never key material.

### 2.1 Session keys for unattended orders

`SessionScope` in `ezchain_core.vault` is the one declaration of what a local session key may
do: one chain, an exact token allow-list, a per-trade and a per-day USD cap taken from the
quote (never from `approved.amount`, which is a token quantity on a sell), an expiry and a
persisted spend counter. `SessionKey` carries only a public `KeyHandle` and that scope; there
is no field a secret could occupy. The secret stays behind the executor's
`SignerTransport`, which is where an OS-keychain backend belongs.

`SessionKeyVault` reads the key on every request, so revocation takes effect immediately. It
refuses before the signer is touched when the key is unknown, revoked or expired, when the
actor or chain is outside the scope, or when the notional crosses either cap. An unattended
order signs through the pipeline's own boundary, so `sign` never runs for it: the guard calls
`reserve`, which checks the scope and records the spend in one synchronous step. A refused
order writes nothing; an order that passes the scope consumes the day's budget even if a
later stage fails, because the budget bounds attempts the agent made, not only fills. An exit
adds no risk, so a sell passes the token allow-list and both USD caps and charges no budget,
while the active key, owner and chain still bind: an agent that can enter a position must not
be trapped in it. The refusals reuse the existing vault reason codes (`VAULT_UNKNOWN_HANDLE`,
`VAULT_APPROVAL_DENIED`, `CUSTODY_OWNER_MISMATCH`, `VAULT_WATCH_ONLY`), so no new taxonomy row
is needed. This is a seam: the agent and strategy order callers and a real OS-keychain
backend are not wired here, and no key is created, read or logged by this change.
### 2.2 Several signing identities per chain

One owner may hold several signing identities per chain. `ezchain_executor.identities`
keeps the list as public metadata beside the encrypted vault: each record is a
`KeyHandle` (id, owner, custody, chain, address, fingerprint) and an `IdentityPolicy`
(label, token allow-list, per-trade and per-day USD caps, enabled). The file is mode 0600
and holds no key, seed or passphrase. `select` returns the smallest-cap enabled identity
whose policy permits a trade, so the caller never guesses which key signs; `enable` turns
one off without touching its key. The wallet screen names the identity that signs each
wallet.

### 2.2 CEX credentials

`CexCredential` holds an opaque OS-keychain reference and a public fingerprint; it has no
field a key or token could occupy. Setup observes whether the key can withdraw. When it can,
or when the permission could not be read, `CexKeyVault.register` returns a warning for the
user at the place they are adding the key
(`CEX_WITHDRAWAL_PERMISSION_ENABLED` or `CEX_WITHDRAWAL_PERMISSION_UNKNOWN`). A warning never
blocks a trade and an unknown permission is never treated as proof that withdrawals are
disabled.

The permission is a **point-in-time observation**, not a guarantee. It can be changed at the
exchange at any time after setup, `checked_at` records only when it was read, and nothing
re-reads or expires it. The guarantee is the vault gate below — no trade-only credential can
reach a withdrawal through this process whatever the exchange allows — so a stale notice
misinforms the user but cannot move funds.

`CexKeyVault.authorize` is typed to one operation, `trade`. A withdrawal is not a string a
caller can pass here, and untyped callers that try are refused with `VAULT_APPROVAL_DENIED`.
`ReferenceCexAdapter` implements the CEX venue slot with place, cancel and status only; it
has no withdrawal method, asks the authorizer before every request, and proves the slot with
a recorded in-memory client. No real venue is claimed as supported and no exchange account
or keychain was contacted.

### 2.2 The vault daemon

`ezchain_executor.daemon` is the process boundary the API relays to. It listens on a unix
socket the owning user created (mode 0600 in a mode 0700 directory), or on `127.0.0.1`
when no socket path is given; it never binds another interface. Its whole surface is:

| Operation | Input | Output |
|---|---|---|
| `address_for_account` | an opaque handle id | the public address and fingerprint |
| `sign_approved_transaction` | a handle id, the approval fields and base64 prepared bytes | a base64 signature and the public fingerprint |
| `status` | — | readiness, the lock state, the public handle ids and which wallets have a scope |
| `lock` | — | the vault forgets the unlock |
| `unlock` (operator) | a handle id and its passphrase | unlocked, for that handle only |
| `set_session_scope`, `revoke_session_scope` (operator) | the bounds for one wallet's unattended orders | the wallet they apply to |

`sign_approved_transaction` decodes the prepared bytes and compares every bound field with
the approval before the signer is touched, so it cannot be used to sign an arbitrary
payload. No operation returns a key, a seed or a passphrase. A request that does not say a
person approved the order is unattended, and is refused unless it fits the live scope of its
wallet. The API makes that statement, so a scope bounds a faulty strategy or agent, not an
API that has been taken over.

The daemon refuses to start without two different per-start secrets of at least 32 bytes:
`EZCHAIN_VAULT_DAEMON_SECRET` for the API and `EZCHAIN_VAULT_OPERATOR_SECRET` for the
operator's commands on the host. There is no default and nothing is persisted. The caller
sends the HMAC-SHA-256 of each request body as `auth`. A
missing secret, a wrong MAC and an unknown operation are refusals before the signer runs.

The API client that relays to this daemon with a per-request HMAC is
`apps/api/src/ezchain_api/services/vault_daemon.py`; it holds the API secret only. The
device signer in `ezchain_executor.device` (`DeviceSigner` + `HttpDeviceChannel`) attaches
to the same `SignerTransport` seam, not a second protocol.

### 2.2 Start-up guard: paper never points at mainnet

`ezchain_executor.startup.ExecutorStartup.from_env()` reads `EZCHAIN_EXECUTION_MODE` and
`SOLANA_RPC_URL` once, before anything is signed, and refuses the pair `paper` plus a
mainnet endpoint with `PAPER_MODE_MAINNET_ENDPOINT`. The cluster is classified from the
host name with no network call: a mainnet/devnet/testnet name, a loopback host, a custom
remote host or unknown. A devnet, testnet or loopback endpoint starts in paper; a mainnet
endpoint starts only when the mode is live, where the signed gate record is still the
separate requirement.

### 2.2 Rotation, revocation and the fill fingerprint

`ezchain_executor.rotation.KeyRotationRegistry` keeps the active handle per owner and the
handles that may no longer sign. A rotation replaces the key on the same chain and records
an audit line with both public fingerprints; the old handle is revoked in the same step, so
a signer object built before the rotation refuses when it next signs. A revocation stops the
key without a replacement. Both are Red actions: the executor refuses without a
`RedActionGrant`. The grant is caller-asserted at this head
(`for_authenticated_admin(admin=True)`); the API mints it only after the admin check, in
`POST /api/v1/vault/keys/rotate` and `/keys/revoke`.

Every fill the pipeline signs through a key handle carries `signer_fingerprint`, a SHA-256
of the public key. A venue cannot supply it: it is taken from the handle the signer carried,
and it is what lets the ledger answer which key signed which fill. A paper fill with no
custody boundary carries `None`.

## 3. Live pipeline

1. **Intent** (`live_intents` row): manual order or strategy decision with `mode=live`,
   wallet id, chain, token, side, `amount_usd`/`quantity`, `max_slippage_bps`,
   idempotency key. Unique by idempotency key. **There is no `live_intents` table**; the
   pipeline's `Intent` is the typed object in `ezchain_core.execution` and dedupe is on the
   idempotency key it carries, not on a row.
2. **RiskDecision**: the paper policy **plus** live limits from settings/DB:
   `live_max_order_minor`, `live_max_daily_notional_minor`, `live_max_daily_loss_minor`
   (all default 0, which refuses every live order; see §4.1), per-chain enable list, wallet
   policy, LIVE armed, kill switch off, strategy paper gate passed (strategies only). Any
   unknown → deny. A sell is re-bounded against the held quantity before submit
   and refuses a receipt larger than the order (`RECEIPT_EXCEEDS_ORDER`), which is the one
   place the two sides are treated differently.
3. **Quote/Build**: the venue adapter builds the unsigned transaction from the immutable
   `ApprovedIntent` for the wallet address — it is handed nothing else. Solana via Jupiter
   `/swap/v1/swap` (versioned tx); EVM via KyberSwap `/api/v1/route/build` (router
   calldata) with an exact ERC-20 `approve` for the amount when allowance is short (never
   unlimited). `min_out` comes from the quote and `max_slippage_bps`. The pipeline decodes
   the returned bytes and checks them against the approval before any signer runs (program
   id, cluster, mint, side, amount, minimum output, recipient, idempotency key); any
   difference is a `TRANSACTION_*` refusal with no signature. **Real chain-native decoders
   and builders now exist for five families** (§5): each builder takes the immutable
   approval and returns chain-native unsigned bytes, and each decoder reads those bytes
   into the field map the trust `decode_and_bind` boundary compares. The executor pipeline
   still uses the neutral envelope for its own signing-boundary tests; it does not call a
   chain-native adapter yet.
4. **Simulate**: the chain-adapter port exists (§0) but the stage is not wired. Solana
   `simulateTransaction` and EVM `eth_estimateGas` + `eth_call` are the intended transports.
   `ChainSimulator` decodes the built bytes, binds them to the approval, asks an injected
   read-only transport, and refuses a failed simulation (`SIMULATION_FAILED`), an ambiguous
   response (`TRANSACTION_UNDECODABLE`) or a changed chain or address
   (`TRANSACTION_CHAIN_MISMATCH` / `TRANSACTION_RECIPIENT_MISMATCH`) before any signature.
   Its result carries no amount, price, fee or fill. The executor pipeline now has the stage
   (`ExecutionPipeline.simulation`): the built bytes are simulated after the approval binding and
   before the signer, a refusal keeps its typed code and is appended to the durable refusal log,
   and the signer is never called. A live pipeline refuses to exist without the stage, so no
   live order is signed un-simulated; paper and testnet may leave it unset. The wallet flow
   records its own simulation refusal the same way.
5. **Sign + broadcast** in the executor. The pipeline decodes, binds, re-reads the kill
   switch, then signs — in that order, so an arm that lands during the build refuses before
   the key is touched. The boundary rejects a signature whose approval, bytes or digest are
   not the ones it bound, and the signed payload's digest is recorded as the transaction's
   identity. **Nonce serialisation and one-in-flight-transaction-per-wallet are not built**:
   there is no nonce manager, and the only in-flight guard is one per idempotency key, so
   two *different* intents for one wallet can be in flight together.
6. **Confirm**: poll receipt/signature status to finality (`confirmed` Solana, 1–3 blocks
   EVM per chain config) with a timeout (default 90 s). The receipt must echo the signed
   payload's digest; a different or missing digest is `TRANSACTION_DIGEST_MISMATCH` and
   nothing is journaled. A timeout returns `TIMEOUT` on an order whose status is `timeout`,
   and the outbox claim it left behind stays open for reconciliation. A persisted
   `UNCONFIRMED` state is not built; there is never a blind resend.
7. **Fill**: computed from the **receipt** (token balance deltas / Transfer logs), not
   from the quote. Gas/fees in USD from the receipt.
8. **Journal**: ledger entries in the same transaction as the order/fill rows, through the
   sink, and only from the receipt. Paper and live never share a number: each entry carries
   its `book` and every read filters to one book (ADR-0056). The live writer
   (`services/live_book.py`) stamps `live`; live execution is off in every build, so only the
   paper book is written today.

### 3.2a User-signed orders

The executor's `UserSignedOrderFlow` splits the sign step of §3 into two API round-trips,
because the wallet lives in the browser. `prepare` builds bytes from the immutable approval,
decodes and binds them, simulates them through an injected read-only port, reads the kill
switch, and returns the bytes with their payload and approval digests. When the chain's
wallet signs and sends the transaction itself, `prepare` also returns the transaction object
built from the same approved bytes; it may only describe the trade the approval names.

Two completion paths, chosen by the prepared data, never by a request field:

- **Solana** (`wallet-standard` `signMessage`) stays sign-then-submit. `complete` refuses
  unless the returned bytes, digest and approval are the ones it prepared, refuses an
  `Order` that does not name the approval's chain, token, idempotency key, side and actor,
  reads the kill switch again immediately before broadcast, and only then submits and
  builds a journal from the venue receipt through the same `journal_from_fill` and sink as
  the reference pipeline.
- **EVM** (`eth_sendTransaction`) is signed **and broadcast by the user's wallet**. MetaMask
  and Rabby do not expose `eth_signTransaction`, so the executor never asks them to sign in
  isolation. The browser returns the transaction hash; `complete_wallet_broadcast` reads the
  transaction back from the chain and refuses with `TRANSACTION_APPROVAL_MISMATCH` unless
  `from` is the order's recipient and `to`, `value` and `data` are exactly the transaction
  the executor built. An unconfirmed transaction refuses `TRANSACTION_WALLET_IN_FLIGHT`; an
  unreadable node refuses `VENUE_ERROR`. Only then does the venue receipt become a journal
  through the same `journal_from_fill` and sink, and its digest must still be the prepared
  payload digest.

A repeat call with the same prepared data and answer replays the first booking instead of
appending a second journal group. The answer is the signature and signed digest for a
Solana order, and the confirmed transaction hash for a wallet-broadcast order; a second,
different answer for an order this process has already booked is refused
`IDEMPOTENCY_CONFLICT`, never reported as a replay of the first. A submitted status is not
overwritten by that refusal, so it keeps naming the transaction the ledger booked. The
booking is not only process memory: the journal sink's own group check is consulted before
every append, so a restart or a second worker that re-prepares and re-submits the same
order cannot append `fill:{order_id}` twice — it is refused `IDEMPOTENCY_CONFLICT` because
the ledger already holds that order once. The browser never sees a key: the connectors
call the wallet's provider and return a signature or a hash. For browser wallets this is a
seam with routes and no composition: `prepare` and `submit` answer 503 because no
service is injected, no real simulation transport or wallet SDK is wired, and the
chain-native adapter and signing boundaries are completed in the chain field.

**No shipped adapter implements `WalletBroadcastAdapter`.** Nothing in `packages/` or
`services/` supplies `wallet_transaction`, so every `prepare` today returns
`transaction: null`; the web refuses that with `WALLET_REQUEST_UNSUPPORTED`. The EVM
description below is the seam's contract, not a path that runs end to end in this build.

**Unproven in this seam, stated rather than implied:** the Solana connector calls the
wallet-standard `signMessage`, which yields a *message* signature; a Solana transaction
needs `signTransaction` over the serialised message. No venue transport is wired here, so
nothing broadcasts today and the executor's own verification is what refuses a wrong
signature — but a signed Solana order cannot be completed end to end until a `signTransaction`
connector replaces this one. The Solana half is the gap, and the EVM half is unreachable
until an adapter implements `WalletBroadcastAdapter`.

### 3.3 Live gate wrapper and tagged read models

`LiveExecutionPipeline` wraps the one reference pipeline instead of forking it. In live mode
it requires a gate verifier at construction and calls it before `Intent → RiskDecision →
Quote → Order → Fill → Journal` runs; a missing or unverified signed record is a
`GATE_NOT_MET` refusal and no stage runs. An integrity check fails closed, so a verifier that
signals "not verified" by returning `None`, `False` or a record with an empty field refuses
exactly like one that raises; a pass is a record-shaped result carrying a build hash,
checklist version, approver, approval time and build fingerprint. Paper needs no gate. Both
modes return the pipeline's own result wrapped with the mode it was computed in, and
reconciliation rows are tagged the same way, so a UI that cannot say which book a number
belongs to does not render it. `Fill` has no identifier of its own, so the read model
publishes the order id and nothing under a `fill_id` name. The verifier is injected by the
caller that owns the build; this change creates, signs and stores no gate record, and
`LIVE_EXECUTOR_SHIPPED` remains false.

## 4. Modes and gates

- System mode is `PAPER` until an operator sets `EZCHAIN_EXECUTION_MODE=live` and a signed
  live-gate record verifies against `EZCHAIN_LIVE_GATE_RECORD` + `EZCHAIN_LIVE_GATE_KEY`.
  The mode is derived server-side and stamped on every number; the UI cannot hard-code it.
  A verified record is bounded in time: `approved_at` must be in the past and no older than
  `EZCHAIN_LIVE_GATE_MAX_AGE_SECONDS` (one day by default), and a record with no timezone
  is refused. An owner can revoke an approval sooner with a record signed by the same key
  and named by `EZCHAIN_LIVE_GATE_REVOCATION`: a configured revocation that is missing,
  malformed or unsigned refuses too, because ignoring it would turn a stop into a no-op.
  Both refusals keep the existing `GATE_NOT_MET` code and never show the record's path on a
  public probe. The in-app arming flow (1.2 s hold, TOTP, an expiry setting) is part of the
  unbuilt live surface, not a behaviour of this build.
- A strategy can trade live only if its **paper gate** passed and the owner promoted it
  (L4). The thresholds are configuration, and the defaults in code are ≥ 14 days,
  ≥ 100 intents, ≥ 20 fills, no invariant breach and the same-window backtest
  (`paper_gate_min_days`, `paper_gate_min_intents`, `paper_gate_min_fills`,
  `paper_gate_require_backtest` in `apps/api/src/ezchain_api/config.py`; ADR-0009). The
  gate is **computed on read** by `services/readiness.py` and reported per strategy; no
  gate record is persisted against a strategy version. A live intent that names a strategy
  is now refused unless the operator listed a passing version for it in
  `EZCHAIN_LIVE_STRATEGY_GATE_VERSIONS`; the computed readiness result is not yet written
  into that record. Manual live orders need LIVE armed and an L2 confirm with the quote.
- Live spend caps and per-chain enable gates (§4.1) refuse before an order exists.
- Kill switch: the executor refuses new **entries** while armed, and a re-read sits
  immediately before the signer call so an arm that lands mid-intent still refuses without
  spending the key. Exits are deliberately not recalled — a sell only reduces the held
  position. The "L3 explicit owner confirmation" for live exits is part of the unbuilt live
  surface; today the pipeline lets a reduce-only sell settle with no extra prompt. The
  persisted switch reports one settable `global` level, and `scopes` reads `["global"]`;
  the engine's strategy-attributed hold is a separate mechanism, and per-chain and
  per-wallet scopes are not built.

### 4.1 Live spend caps and enable gates

`ezchain_core.live_limits.LiveSpendLimits` is the live-only budget, and the pipeline asks
it before it creates an order. It holds a per-order cap, a daily notional cap, a daily
realized-loss cap, the chains enabled for live, and the strategy versions that passed the
paper gate. All money is in ledger minor units (1e-8 USD), so the comparison is the same
exact arithmetic the ledger uses.

The shipped defaults are the inert end: zero caps and no enabled chain. A live intent with
no budget, a partially configured budget, a disabled chain, a strategy version with no
passing record, or an unreadable daily usage is refused with its own `LIVE_*` code.
Unknown is never zero: a usage read that fails refuses rather than spending past a cap the
process cannot see. Chain enablement is checked before the budget, so a fresh install with
no settings refuses with `LIVE_CHAIN_NOT_ENABLED`; `LIVE_SPEND_NOT_CONFIGURED` appears once
a chain is enabled but the caps are not. Chain enablement applies to every live order,
because an unlisted chain has no live adapter. The daily budgets gate new risk only, and a
reduce-only exit is not charged against the per-order cap either: a stop larger than the
entry cap still reaches the venue, and a sell whose proceeds carry a fraction of a minor
unit is rounded for the comparison rather than refused. Paper and testnet do not read the
budget.

The daily usage is read, compared and submitted under one in-process lock per pipeline, so
two concurrent buys cannot both pass the same pre-submit reading. The lock does not span
processes: one process must own the wallet, as with the outbox.

The numbers come from one home, `apps/api/src/ezchain_api/config.py`
(`live_max_order_minor`, `live_max_daily_notional_minor`, `live_max_daily_loss_minor`,
`live_enabled_chains`, `live_strategy_gate_versions`), and `Settings.live_spend_limits()`
builds the object the pipeline enforces.

## 5. Chains in v1

**The live column is still the plan.** The *quote* clients (`JupiterClient`,
`KyberSwapClient`, and the other keyless providers) are unchanged and are reused; this
change does not duplicate quote parsing. What is now built, per `docs/CHAINS.md` §2.1, is a
real chain-native decoder and builder for Solana, EVM, TON, Sui and Cosmos, plus an
idempotent, time-bounded broadcast adapter. Each builder implements
`TransactionAdapter.prepare(approved)` and is handed only the immutable approval; each
decoder reads chain-native bytes into the field map `decode_and_bind` compares. Wire-layer
evidence comes from real public fixtures recorded with source URL, retrieval date, hash and
a no-secret rationale (§2.2 of `CHAINS.md`); negative cases are constructed and labelled as
such. Every request shape is answered by a mocked HTTP transport. There is no funded
address, no real transaction and no live venue contact.

Sui's reviewed request shape is implemented but is **not live-ready**. Official Sui docs
define the serialized signature as `flag || sig || pk`; `SignedTransaction` now carries one
optional public field for that assembly, and unsigned or keyless submissions refuse with a
typed error. Sui Foundation disabled legacy JSON-RPC on mainnet in July 2026 with full
decommission in October 2026, so a future live path must be reviewed against its gRPC or
GraphQL replacement. No Sui mainnet node was contacted.

**A submission receipt is not a fill.** A successful RPC call returns a `submitted`
receipt with the hash the RPC returned. It is not an executed trade, not a balance delta
and not a journal entry. Only Solana has the step that follows: `JupiterLiveVenue` sends the
same signed bytes until they settle, reads the confirmed receipt, and builds the `Fill` from
the wallet's own balance changes. The other families stop at the submitted receipt. Signing
stays behind `SignerTransport` in the executor; these adapters hold no key.

What the Solana venue signs and refuses:

- The signature covers the message, not the wire transaction, so the prepared bytes are the
  message. The signer process reads the same bytes again, offline, before it uses the key.
- A swap may call three programs: ComputeBudget, Associated Token and Jupiter. This is
  narrower than the list in ADR-0060. SOL trades as its token account and is never wrapped,
  so a top-level System or Token instruction is always a refusal.
- The source and destination must be the wallet's own derived token accounts. The amount and
  the floor are read from Jupiter's instruction. They sit after a route plan that is not
  parsed, so the simulated effect stays the authority on what moves.
- The simulation refuses a lost balance in any account the wallet holds, a new delegate or
  closer, a wallet that changes owner, and a wallet that changed while it was simulated.
- `max_priority_fee_lamports` is zero by default, and zero asks for no priority fee.
- A broadcast claim records the transaction signature and the last valid block height. An
  empty status answer settles nothing until that height has passed.
- A receipt that moved more than the approval leaves the claim open for an operator.

The message has no field for the cluster or the idempotency key. Both come from the
approval and prove nothing about the bytes.

| Family | Chains | Live in v1 | Test harness |
|---|---|---|---|
| svm (Solana) | `solana` | a venue exists (`live_execute: true`); switched off in this build | the whole pipeline against a chain in memory that checks the ed25519 signature; read-only quotes, builds, simulations and receipts from mainnet, with no key |
| evm | Ethereum, Base, Arbitrum, Polygon, BSC, Optimism, Avalanche, Linea and the other registered EVM chains | no (`live_execute: false`) | constructed RLP legacy bytes with each chain's real EIP-155 `v`; `MockTransport` for `eth_sendRawTransaction` |
| tvm (TON) | `ton` | no (`live_execute: false`) | real TL-B corpus BoC for framing; `MockTransport` for v2 `sendBocReturnHash` |
| move (Sui) | `sui` | no (`live_execute: false`) | real SDK BCS bytes for wire evidence; signed-shape `MockTransport`; keyless input refused |
| cosmos | `osmosis`, `cosmos` | no (`live_execute: false`) | real CometBFT `TxRaw` for hash identity; `MockTransport` for `broadcast_tx_sync` |

Solana also has a rehearsal on a local mainnet fork
([evidence](evidence/live-rehearsal/fork-2026-12-23.md)). The other families have none. A mocked submission test
is a different claim from a confirmed, forked-chain fill: it proves only that the bytes
were submitted and that an ambiguous answer fails closed.

RPC endpoints are the design's configuration story; there is no `chain_rpc` table and no RPC
URL setting in this build, and `/chains` renders registry data with no editable endpoint.
When that lands, secrets in RPC URLs are references, never logged.

## 6. Reconciliation

Built: an **outbox reconciler** for broadcasts this platform sent and did not journal. The
pipeline writes a claim to the attempt log and fsyncs it before the venue sees the order; a
claim older than the submit timeout is asked about once and resolved to `journaled` or
`failed`. A venue that answers `unknown`, a status read that raises, and a receipt that
cannot be booked all leave the claim **pending** — never resolved into money nobody
confirmed. The reconcile is safe beside a live fill (age window) and safe to run twice (the
group check). `FileAttemptLog` is the durable log; the in-memory default is not, and
production must inject the file one. The claim is bound to the intent payload: a key
reused for a changed order is a typed conflict, not a second broadcast.

The boot pass is now composed in `apps/api` (`services/executor_reconcile.py`): when the
deployment configures a durable outbox path and at least one chain endpoint, the API reads
the claims at startup, asks each configured chain what happened to its transaction, and
books a recovered receipt through the ledger's sealed write path exactly once. A claim the
chain proves dead is closed; a claim it cannot answer stays pending, so its wallet stays
quarantined rather than being released on a guess. An unconfigured deployment runs no pass.
`EZCHAIN_EXECUTOR_OUTBOX_PATH` and `EZCHAIN_CHAIN_RPC_URLS` (JSON, one URL per chain) are
the two settings. The live composition also needs `EZCHAIN_LIVE_SIGNER_HANDLE` and
`EZCHAIN_LIVE_SIGNER_OWNER`, the key it trades with and the principal that key belongs to.
`EZCHAIN_LIVE_MAX_PRIORITY_FEE_LAMPORTS` (default 0) is the highest priority fee it asks for.

A claim carries the settlement wallet and an age bound (`AttemptAgeBound`): younger than
the submit deadline is `in_flight`, past it is `unconfirmed`, and past the stuck bound is
`stuck`. The pipeline runs one order per wallet at a time, and any unresolved claim on a
wallet refuses the next order on it — `BROADCAST_UNRESOLVED` while it is still inside the
bound, `BROADCAST_UNKNOWN` once it is past it. The claim is the quarantine: it is never
resolved to make room and the order is never resent, because an unproven transaction may
have filled. A reconcile pass reports such a claim as `unknown` and leaves it open.

A reduce-only exit is exempt from that quarantine. It returns assets rather than reusing
the wallet's cash, so it cannot double-spend the unproven buy; `SAFETY.md` §4 says a stop
is never blocked by an entry gate, and a stop that waits on a quarantined wallet is not a
stop. A live pipeline also refuses to be constructed on a venue that implements no
`transaction_status` probe (`LIVE_VENUE_UNRECONCILABLE`): without that answer a timed-out
claim could never close, so the quarantine would have no exit and one lost submit would
brick the wallet. The wallet lock is an in-process `asyncio.Lock`: it serialises intents
inside one process, not across processes, so one process must own the durable outbox. Two
executor processes sharing a wallet are not supported until a cross-process lock exists.

Open claims are settled at start-up and again every 15 seconds while the API runs, so an order
left open by a crash does not wait for another restart. A key is spent once it was sent. When
the chain has proven that an exit's transaction traded nothing (it reverted, or its block
height passed), the next try goes out under a new numbered key; an unproven one keeps its key,
so it can never sell twice. The first retry is immediate and later ones wait longer, up to 15
minutes, because each failed transaction pays a network fee that the ledger does not book. An
exit that settled after its caller stopped waiting is recorded on its arm, as
`EXIT_SETTLED_LATE`, before the engine decides anything, so its spent key never answers for a position bought later.

A confirmation sends one order. It carries the least the person was told they receive, which
leaves 1% under the quoted minimum; an order whose signed minimum is lower is refused with
`QUOTE_EXPIRED`. A key that was already sent answers with that order, or conflicts when it names
a different trade. A sell that names no size reads the position first, so once the position is
closed it answers `INSUFFICIENT_POSITION`.

Only a person may arm, change or cancel an exit on the live account: arming approves a later sale
that nobody watches. An agent key is refused with `AUTOMATION_CONSENT_REQUIRED` in every
permission mode, and it cannot edit an exit profile that an armed live exit uses. A paired phone
is not a person here either. An alert never arms a live exit: creating one is refused, and an older
rule still fires but says that no exit was armed.

The chain check waits for orders in motion. While an order is out on a chain, or when a
difference does not read the same twice, it reports the position as unverified and opens no
quarantine.

A person may pass a finding of the choice class only after the quote showed it: the
confirmation token names each one. An integrity finding, and any finding on an unattended
order, still refuses.

An armed exit names the book it protects (`protection_arms.book`). The deployment's mode picks
it when the exit is armed, and the engine evaluates only the exits of the book it runs, so a
stop armed on paper never sells a live holding of the same token and a paper stop does not
block arming a live one. Exits of the other book stay armed and untouched until that mode runs
again; their expiry is checked then.

Added in this field: `ChainConfirmationVenue`, a read-only seam the outbox can call. A
failed chain transaction resolves an old claim as never filled; `confirmed`, `pending`,
`unknown` and an unreadable status all leave the claim pending, because no executed amount
is proven. No `Fill` is constructed from chain status and no journal entry follows from it.

Built: the chain-side verifier in `apps/api/src/ezchain_api/services/onchain.py`. It reads
a book's held positions from the ledger, asks the chain capability for each tracked account,
and compares exactly. A mismatch raises `RECONCILE_DRIFT`, opens a `ledger_quarantine` row
and shows in the alert feed; new buys on that chain are refused until an operator clears it.
`RECONCILE_UNVERIFIED` reports a chain that cannot answer. The verifier never writes a
ledger row: drift is evidence, not a correction.

Built since: `RpcChainBalanceReader` (packages/adapters) reads token balances over the
same documented JSON-RPC seam as simulation, by family capability: ERC-20 `decimals()` and
`balanceOf(address)` through `eth_call`, and `getTokenAccountsByOwner` summed over a
mint's token accounts on Solana. An unreadable answer, a missing decimals field, a
transport error or a chain with no endpoint is `None` (unverified), never zero. The
boot/periodic hook is `ChainVerifier` in `apps/api/src/ezchain_api/services/onchain_reconcile.py`:
it verifies the paper and live books once at startup and then every
`EZCHAIN_ONCHAIN_RECONCILE_INTERVAL_SECONDS`, logging a failed pass and keeping the last
quarantine state. Endpoints come from `EZCHAIN_CHAIN_RPC_URLS` (JSON, one per chain). Still
not built: a live writer that consumes the quarantine beyond the existing buy refusal.

## 7. What is never done

No unlimited approvals, no key export, no browser key entry, no auto-retry of a failed
broadcast with a new nonce, no live order without a successful simulation, no live
number shown without `LIVE`, no mixing of paper and live totals.

The fourth of those, "no live order without a successful simulation", is the obligation the
pre-sign stage serves (§0). The stage exists and refuses before the key, and a live pipeline
refuses to exist without it, exactly as it refuses a venue that cannot prove a broadcast or
the durable outbox it cannot claim in.


## 8. The live order API (routes only, gate still closed)

`apps/api/src/ezchain_api/routers/live_orders.py` exposes prepare, submit-signed-order and
status. The client supplies only what to trade, the amount and an idempotency key: the actor
is resolved from the authenticated principal, the cluster, recipient and program id come
from the composed order factory, and the quote and risk decision are the engine's. Every
write goes through `UserSignedOrderFlow`, whose journal reaches the ledger through the same
sink as a paper fill. The status read is a mode-tagged projection, never an accountant.

No route can switch live on. Each call re-derives the mode from the signed gate record and
refuses with `GATE_NOT_MET` when the mode is paper or the gate is absent. The service is
absent from a build that has no live executor composition; the routes then answer 503.

A local-vault order has its own pair of routes. `POST /api/v1/live/quote` prices the trade
and returns a confirm token that lasts 30 seconds and names the person, the trade and the
price. `POST /api/v1/live/orders` needs that token, the PIN when one is set, and a person:
an agent key is refused. The order trades at a fresh quote and refuses `QUOTE_EXPIRED` when
the price moved more than 1% against the person. `GET /api/v1/live/executions/{order_id}`
reads the ledger and the outbox, so it gives the same answer after a restart. Stops and
strategies use the same pipeline as unattended orders: the signer process signs them only
inside the scope that the operator set on the host. The
tests inject a fake mode and fake venue ports and sign with a `TEST_ONLY_KEY_` vector; they
never read a gate key, sign a gate record or contact a wallet or venue.

The browser can ask, and read why not. `GET /api/v1/vault/live-readiness` returns the
ordered checks -- a fresh quote source, transaction simulation, reconciliation, a reachable
kill switch, the signed gate record and the shipped executor -- each with its detail and
reason code, plus the effective live limits in dollars. `POST /api/v1/vault/live/switch`
acknowledges the risk notice and names the first failed check. A paper process asked for
paper stays as it is; a live one refuses, because it keeps running live until it restarts,
and names the kill switch as the stop that works at once. The shipped check is false in this build, so a request to go live always
refuses and names exactly that, and the route applies nothing: a live start stays a
deployment change with a signed gate record. Settings -> Trading renders the list.

The prepared order and its status live in the service process, keyed by idempotency key and
bound to the principal that prepared it; they are not persisted. A restart or a second
worker therefore answers `NOT_FOUND` for a prepared order, which is the safe direction: it
refuses a submit whose prepared bytes that process no longer holds rather than accepting
bytes it cannot bind to an approval.

## 9. The read-only simulation transport

`packages/adapters/src/ezchain_adapters/chains/rpc_simulate.py` puts a real, read-only
transport under `ChainSimulator`: EVM chains call `eth_estimateGas` then `eth_call` with the
transaction's own `to`, `value` and `data` as the call object — not the RLP as `data`, which
would ask the node to run the transaction envelope as contract code — and Solana calls
`simulateTransaction` with `sigVerify: false` and `replaceRecentBlockhash: true`. No call
signs, sends or funds anything, and no response is read as a balance, price or fill. Chain
selection is a registry capability lookup, so a family with no simulation spec refuses
instead of getting an invented one.

Two honest limits of an EVM pre-flight are stated rather than papered over. The call object
carries no `from`, because recovering a sender from a secp256k1 signature is code this
module deliberately does not hold and the built envelope is unsigned: the node simulates
from the zero address, so a pass proves the destination and calldata execute, not that this
sender's balance or allowance covers them. And `eth_call` answers `0x` for an address with
no code, so an empty result is a refusal; only a non-empty answer counts as a pass. For the
same reason `sigVerify: false` means the node does not check the Solana signature: a
successful `simulateTransaction` is "these instructions would execute", never "this
signature is valid".

The RPC endpoint is a resolver supplied by deployment configuration (a mapping or named
environment variables); no URL is bundled, and an unconfigured chain refuses before any
call. Hosted endpoints put the credential in the URL, so a non-2xx answer becomes a typed
refusal naming the status and never the endpoint, and a transport error names neither; no
error text or diagnostic ever includes a URL. The real HTTP client is an injected port and
the checked-in tests use a fake that records the method, URL and parameters, plus an
`httpx.MockTransport` for the refusal path; no unit test opens a socket. Local-fork tests
for a real EVM RPC and Solana `simulateTransaction` are **deferred to the TESTNET-E2E
bench** and are not claimed here.

## 12. Web signing requests

`apps/web/lib/wallet/signing-request.ts` builds the two requests the browser is allowed to
send: an EIP-1193 `eth_sendTransaction` carrying the transaction object the executor built
(`to`, `value`, `data`, `chainId` and the gas fields, from the account the wallet already
approved), and a Solana wallet-standard `signMessage` over those same opaque bytes. The EVM
request is a send, not a signature: MetaMask, Rabby and a WalletConnect session sign and
broadcast it, and return a transaction hash. The executor then reads the chain back and
compares it with the approved transaction before the journal books anything.

The module verifies the wallet's answer: a signature answer must echo the payload digest
and approval digest, and a broadcast answer must carry a 32-byte hash for the prepared
approval. An answer carrying a key-shaped field is a typed refusal, not something to be
silently dropped; the browser never receives, stores or forwards a private key. The module
has no imports so it runs in both the bundle and a plain Node test. The Node tests use fake
providers and base64 test vectors; no browser, wallet, RPC or key is involved.
## 11. Unattended orders and session-key scope

`services/executor/src/ezchain_executor/agent_scope.py` adds the scope check to the one
pipeline at stage 6.6, after the quote fixes the notional and before the venue sees the
order. An intent with `automation` or `strategy_id` has no person in the loop and must name
a session-key handle resolved server-side; a person's own order needs none. The guard reads
the key through `SessionKeyVault.reserve`, which records the spend in the same step, so
revocation, expiry, chain, token allow-list and both USD caps all bind on the next run:
with `max_per_trade_usd=100` and `max_per_day_usd=200`, a third $100 buy is refused with
`VAULT_APPROVAL_DENIED` because the day is spent. A refusal is recorded as a normal
pre-submit denial with the reason code. A sell charges no budget and passes the entry
bounds; the active key, owner and chain still bind. The tests use a fake signer and public
test handles.

## 10. The OS-keychain backend

`services/executor/src/ezchain_executor/keychain.py` is the secret half of the vault. A
`KeychainSecretStore` puts and reads bytes by opaque handle behind a keyring backend; a
`BoundKeychainSignerTransport` reads them at signing time and hands them to an injected
signer, so the vault receives only a signature and a public fingerprint. CEX API credentials
use the same backend under a venue-and-owner scoped service, and the public credential has
no secret field.

`OsKeyringBackend` imports the optional `keyring` extra lazily (pinned in
`requirements-keyring.lock`); importing the module does not import `keyring`. Tests inject
`InMemoryKeyringBackend` and a test-vector signer, so no test opens a system keyring, stores
a real key or signs a real transaction. A handle is bound to its owner before the transport
is built, and the vault has already checked that ownership, so guessing a handle id cannot
reach another user's secret.

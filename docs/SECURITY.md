# SECURITY — threat model and controls

Assets: private keys, exchange API keys, funds, strategy IP, user identity, order history.

Adversaries: internet attacker, malicious strategy plugin, compromised dependency,
insider/mistaken operator, stolen laptop, malicious RPC/venue, supply-chain attacker.

This document has two parts. Part I describes controls that run in the shipped build. Part II
records design targets; none of that path is part of the shipped API, and none of it protects
a deployment today. Where a passage is not under Part I, read it as a target and not as a
description of current behaviour.

## Part I — Current state

### 1. Deployment posture

A deployment is one paper workspace. The API and web build hold no private keys, expose no
signing route and have no path to a live venue, so no order in this build can move funds.
There is no login, no account system and no per-user identity: a mutation is attributed to
the credential that made it, not to a person. Operators share one deployment secret, and
anyone who holds it can mutate the workspace.

### 2. Credential model

Every mutation under `/api/` requires an `Authorization: Bearer <token>` header. Two kinds
of credential are accepted.

The deployment token (`EZCHAIN_API_TOKEN`) is a shared secret held only in the server
environment. It names the deployment, not an operator, and carries every scope. The API
compares it with a constant-time comparison. Production refuses to boot without a token of
at least 32 ASCII characters or with authentication disabled; development with no token
allows mutations after logging one warning, which must never be exposed.

Scoped keys are minted through `POST /api/v1/agent/keys`. Each token begins with `ezk_`, is
returned once at creation and stored only as a SHA-256 hash. An optional pepper
(`EZCHAIN_API_KEY_PEPPER`) makes a database-only leak insufficient, and production refuses
to mint a key without it. A row records the subject label, scopes, creation time, last use,
expiry (90 days by default) and revocation; revoking a key stops it immediately. The subject
is a label inside the one workspace, not an authenticated person.

There are three flat scopes and no hierarchy between them:

- `read` — read routes, including reads when authentication is required;
- `trade` — paper orders, strategies, runs and backtests;
- `admin` — key management, plugin reload and the operator kill switch. `admin` implies the
  other two scopes.

Paired devices are a third, narrower kind of credential for a remote surface such as a
phone. The owner mints a single-use code at `POST /api/v1/devices/pairing-codes`; the code
names the gateway origin, expires in five minutes and is stored only as a hash. Redeeming
it once at `POST /api/v1/devices/pair` issues a labelled credential beginning with `ezd_`,
shown once and stored as a hash, carrying exactly one device scope:

- `read` — read models and stream subscriptions;
- `trade-paper` — paper orders and read-only previews;
- `approve` — an approve or reject on a queued order.

A device is never a deployment token and never an account, it can never hold `admin`, and
its optional strategy or order bindings confine it further; a bound device is refused
outside them with `DEVICE_RESOURCE_NOT_BOUND`. The gateway lists devices and revokes any
one of them, and revocation is checked on the next request and the next stream connection.
A key can also carry `allowed_resources` (`strategy:<id>`, `token:<chain>:<address>`,
`chain:<name>`, or `<kind>:*`), its own `max_notional_usd` ceiling and an `owner`. Empty
resources and no ceiling are unrestricted, which is what an older key keeps. The order
routes check them before the order path runs: a key confined to one strategy cannot name
another, and the key's ceiling holds even when the deployment's caps are higher. Each
denial is its own code (`KEY_RESOURCE_DENIED`, `KEY_NOTIONAL_ABOVE_CEILING`).

The middleware checks every request before its route runs. A route's least scope follows its
path and method: reads need `read`, mutations need `trade`, and key management, system
controls and plugin reload need `admin`. A request with no usable credential gets a `401`
with `WWW-Authenticate: Bearer`; a credential that lacks the scope gets a `403`. Reads are
open by default so a self-hosted workspace works without a token; setting
`EZCHAIN_REQUIRE_AUTH_FOR_READS=true` closes them behind the `read` scope. Two reads are
special: `/api/v1/agent/state` always needs a principal, and `/api/v1/agent/buckets` resolves
a supplied credential so a scoped key sees only its own row.

### 3. Boundary controls

- The browser never holds a credential. It calls the Next server at `/api/[...path]`; that
  proxy discards any inbound `Authorization` header, injects the deployment token from its
  server environment and forwards the call. The token is never in a browser bundle or a page
  source.
- The proxy denies a cross-origin request using `Sec-Fetch-Site` and, when that header is
  absent, the `Origin` header. The API allows only configured CORS origins and does not allow
  credentialed cross-origin requests.
- The interactive schema (`/docs`, `/redoc`, `/openapi.json`) answers only to a loopback
  client. `/healthz` and `/readyz` are public orchestration probes; `/health` and `/metrics`
  answer to loopback or to a request carrying the deployment token. A remote client cannot
  claim loopback with a forwarded header: `X-Forwarded-For` is read only from a loopback or
  configured proxy peer, and `EZCHAIN_TRUSTED_PROXY_CIDRS` is empty by default.
- An unauthenticated read rate limit applies by default and must be greater than zero in
  production. Access logs redact bearer credentials and known secrets before writing them.

### 4. What protects a paper deployment

Live shares this pipeline as a first-class mode, off by default and enabled only by the owner's signed gate record.

- No key material, no signing route and no live venue access. This is the control that keeps
  funds still, whatever a caller can authenticate as.
- A bearer credential on every mutation, a production boot that refuses an incomplete token
  configuration, and a token that stays in the server environment.
- Three flat scopes that let an operator give an agent a `read` or `trade` key without giving
  it key management or the kill switch; keys are hashed, expiring and revocable.
- A web proxy that keeps the token out of the browser and rejects cross-origin calls.
- A persisted kill switch with one settable global level (the engine keeps a separate strategy-attributed hold), changed only by an authenticated
  mutation that records a reason, plus paper limits on order size, position size and daily
  loss.
- The plugin containment in section 5, which bounds a strategy process without isolating it.

These controls give no per-user attribution, second factor, session, role model or key
custody. Scoped keys divide capability, not identity.

The executor's custody code is built and the API now holds a client for it. `KeyHandle`,
the `SignerTransport` seam, the encrypted vault, scoped session keys, the vault
daemon and the per-chain identity list live in `services/executor`;
`apps/api/src/ezchain_api/services/vault_daemon.py` relays to the daemon over its unix
socket or loopback, authenticated with the per-start secret. The client can call only the
three daemon operations and receives a signature, a public address or a status — never a
key. The web app has no signing route and the API has no route that imports, reads or
signs with a key, so a deployment today still holds no key in the API or web process and
no order in this build can move funds.

### 5. Strategy plugin containment (shipped, bounded)

The v1 worker is containment, not a sandbox. It is documented that way so nobody mistakes a
timeout for an isolation boundary.

- Each plugin strategy runs in a separate interpreter (`services/engine/plugin_worker`),
  started with a scrubbed environment: no API token, signing secret, vault path or `HOME`.
  Only the SDK and the plugin's own dependencies are importable.
- `RLIMIT_AS` (default 512 MiB) and `RLIMIT_CPU` bound memory and CPU; a per-callback wall
  timeout (default 5 s) kills the process group.
- Plugin stdout is redirected to stderr; the JSON-lines protocol is the only thing read
  from stdout.
- Three failures in ten minutes quarantine the strategy. `POST /api/v1/plugins/reload`
  retires workers after an operator fixes the plugin.
- Manifest permissions are explicit: `read_market`, `read_account`, `submit_intent`.
  Unknown permissions fail discovery. Chains are declared and enforced before a tick.
- The SDK exposes no wallet, key, signing, HTTP, filesystem or subprocess API. This is a
  contract, not an OS boundary: a determined plugin can still open sockets and read files.
  Installs are trusted operator actions (`pip install` or a directory under
  `EZCHAIN_PLUGIN_PATHS`).
- A plugin's intent is clamped by the existing paper risk policy; a plugin cannot submit
  an order, choose a mode or reach the executor.

Not yet implemented: read-only FS, network namespace, seccomp/bwrap, signed packages and a
registry. Until they exist, do not describe the worker as a security sandbox.

### 6. Supply chain

- Lockfiles are committed for both ecosystems; the dependency-pins step of the gate
  (`tools/ci.sh` step 5) refuses a lock that is not exact, unhashed, or no longer satisfies
  the ranges it was compiled from. [DEPENDENCIES.md](DEPENDENCIES.md) is the procedure.
- Python: `pip-compile --generate-hashes` into `requirements*.lock`; both the dev setup and
  the API image install with `--require-hashes`. No `pip install <range>` path remains.
- Node: `pnpm-lock.yaml` with an `integrity` hash per resolution, installed
  `--frozen-lockfile`.
- `tools/audit_pins.py` fails the build on an advisory that is not allowlisted with a
  written reason; it exits 2, never 0, when the audit could not run.
- Dependabot/Renovate is not configured; a pin moves by the review ritual in
  [DEPENDENCIES §3](DEPENDENCIES.md).
- A secret scan runs in the gate (`tools/check-secrets.mjs`, step 4), and the pre-push hook
  runs the gate for main. No GitHub Actions workflows are configured, so there are no
  third-party actions to pin.
- Container hardening is a target, not a shipped control: distroless/non-root images,
  read-only root FS, no shell in production, pinned digests, an SBOM and a Trivy gate with no
  HIGH/CRITICAL finding without an accepted exception. The SBOM and Trivy gate are not built.

### 7. Data protection and privacy

- Self-hosted: data stays on the operator's machine. No telemetry by default; opt-in
  crash reports are explicit and documented.
- Access logs redact bearer credentials and known secrets before writing them (section 3).
- There is no login, account system or per-user identity, so this build collects no account
  data: no email address and no person-linked profile. Audit records attribute actions to a
  credential, not to a person (section 1).

## Part II — Target state (not implemented)

Nothing in this part is part of the shipped API or web build. It is recorded so the direction
is visible and so a plan is never read as a control that is running. Sections 9 and 10 name
executor modules that exist in this repository; none of them is wired to the API or the web
app, so none protects a deployment yet.

### 8. Authentication and identity

- Passkey (WebAuthn) sign-in would be preferred, with TOTP fallback and password plus
  Argon2id for simple self-hosted installs. This would replace the shared bearer token with
  a person's identity.
- Sessions would use `__Host-` cookies with `HttpOnly`, `Secure` and `SameSite=Lax`, a
  30-minute idle and 12-hour absolute lifetime, and a server-side revocation list.
- A second factor would be required for live mode, key operations, withdrawals, member
  changes and API key creation.
- Roles (`owner`, `trader`, `viewer`) would be enforced per route and per entity on the
  server; the interface would hide what the API denies.
- API keys would gain an optional IP allowlist. Rate limits would be tracked per IP, per
  session and per key, with login lockout and exponential backoff.
- State-changing form posts would use same-site cookies, an origin check and a double-submit
  token.
- An account model, if one is introduced, would collect email only and hash it for lookups
  where possible; deletion would be a documented administrative action, except ledger or
  audit records retained for financial integrity under pseudonymous ids.

None of these protects the current build. There is no passkey enrollment, TOTP, cookie
session, second factor, role hierarchy, IP allowlist, login lockout or CSRF token.

### 9. Key custody (adopted model)

The owner's decision of 2026-11-30 §5 makes custody the user's: **ezCHAIN holds no seed**.
On-chain orders are non-custodial — ezCHAIN builds and simulates the transaction, and the
user's own wallet signs it (a browser extension, WalletConnect, or a hardware wallet
through them). What ezCHAIN may keep is narrower:

- **Unattended automation (Auto, Bypass, strategies):** an optional local **session key**
  the user creates. It is scoped by chain, token allow-list, per-trade and per-day USD
  caps and an expiry, and it is revocable in one step. It lives in the OS keychain through
  the vault process and nothing leaves the device.
- **CEX venues:** the user's API key in the OS keychain through the vault process, and it
  must be trade-only. A key that can withdraw is accepted at setup with a warning that
  says why; only a withdrawal operation is refused.
- **A local key the user chooses to keep:** an import path only. The platform does not
  create wallets, generate seeds or produce a recovery kit; losing the passphrase or the
  encrypted file loses the key.

Every key is addressed by a `KeyHandle`: an opaque id, its owner, its custody tier, the
chain and public address, and a SHA-256 fingerprint of the public key. There is no field in
which a seed, a private key or a passphrase could be stored, and the ledger records the
fingerprint, never a key. A wallet may hold several signing identities on one chain, each
with its own policy, and the wallet screen names which one signs.

| Tier | Where the key lives | Signing | Use |
|---|---|---|---|
| `external_wallet` | the user's own wallet; ezCHAIN never sees it | the wallet, after the user approves | non-custodial default for on-chain orders |
| `session_key` | OS keychain through the vault process; scoped and expiring | executor process, within the scope | unattended automation |
| `local_vault` | encrypted file (0600), Argon2id KEK and AES-256-GCM; import or first-run creation | executor process, after unlock | a user who chooses to keep a local key |
| `hardware` | Ledger/Trezor or another device | the device; the executor builds the unsigned transaction | one option, not the only one |
| `watch` | none | — | portfolio and signals; never signs |
| `cex_key` | OS keychain; trade-only | exchange API | trade scope; withdrawals refused |

A session key is a `KeyHandle` whose custody literal is `local_vault`; the OS keychain, not
the encrypted file, holds its secret, and the scope is what makes it narrower than a normal
local key. An external wallet has no handle here because ezCHAIN holds no key for it. A
`cex_key` is a venue credential, not a transaction signer.

What is **built** in `services/executor`: the `KeyHandle` and `SignerTransport` seam, the
import-only encrypted vault, `SessionScope`/`SessionKey` and the session-key vault, the
vault daemon with its two per-start secrets, the per-chain identity list, the
rotation and revocation registry (rotation records an audit line carrying both public
fingerprints), and the OS-keychain transport (`OsKeyringBackend`, `KeychainSecretStore`,
`BoundKeychainSignerTransport`). The authenticated rotation and revocation routes are
built (`POST /api/v1/vault/keys/rotate`, `POST /api/v1/vault/keys/revoke`): both need an
`admin` principal, both mint the Red-action grant at the API edge, and both append a
durable audit line before the key moves. What is **not built**: the API client that relays
to the daemon, the product route for importing a key, and the live route that would use
encrypted vault (import, or creation at first run from an operator-supplied seed),
`SessionScope`/`SessionKey` and the session-key vault, the vault daemon
with its two per-start secrets, the per-chain identity list, the rotation and revocation
registry (rotation records an audit line carrying both public fingerprints), and the
OS-keychain transport (`OsKeyringBackend`, `KeychainSecretStore`,
`BoundKeychainSignerTransport`). The API's client for the daemon is built in
`apps/api/src/ezchain_api/services/vault_daemon.py`: it signs through the daemon and
receives a signature or public metadata. The owner's per-chain identity list is readable at
`GET /api/v1/vault/identities` (public handles and policies only; `EZCHAIN_IDENTITY_STORE_PATH`
names the executor's identity file), and the custody page renders which key signs what.
What is **not built**: the authenticated product routes for importing a key, rotating it or
revoking it, and the live route that would use the signing client. Nothing in the shipped
API or web build can import or sign with a key.

- The signer sits behind a vendor-agnostic `SignerTransport`, so a USB device, a local
  signer daemon on a unix socket and a remote signer are interchangeable and no vendor SDK
  is a dependency.
- Every non-answer is one stable code (`VAULT_UNREACHABLE`, `VAULT_APPROVAL_DENIED`,
  `VAULT_UNKNOWN_HANDLE`, `VAULT_LOCKED`, `VAULT_WATCH_ONLY`, `VAULT_SIGN_FAILED`) and no
  signature. Another user's handle refuses exactly like an unknown one.
- Key material reaches no log, export, fixture or screenshot. The audit is
  `tests/executor/test_key_material_audit.py`: it imports a test-only key into a vault,
  registers an identity, then searches every encoding of the secret in the flow's logs,
  the serialized public exports, the vault and identity files, and the committed fixtures
  and web assets. The scanner is checked against a planted sentinel first.
- There is no `EZCHAIN_VAULT_KEY` master key in the environment. The local file's KEK is
  derived from the owner's passphrase with Argon2id, and a session key's secret is the OS
  keychain's to hold. A key never appears in the repo, the web bundle, an error or a log.
- The executor runs with the minimum privileges it can; signing and broadcasting are its
  only outbound calls apart from RPC. Key material never enters a strategy process, and
  the SDK has no signing API.
- A non-paper pipeline needs a boundary whose signer carries a signable per-user handle; a
  bare in-memory signer refuses with `VAULT_BOUNDARY_REQUIRED` before the venue. A signer
  whose `handle` exists but is not a `KeyHandle` is refused the same way rather than
  dereferenced.
- The order's principal and the handle's owner are compared before any signer runs and
  again before the vault is called. The principal comes from the order's attribution (the
  authenticated caller, the agent key or the strategy), never from a value the executor
  asserts about itself, so one executor instance cannot sign user B's order with user A's
  key (`CUSTODY_OWNER_MISMATCH`).
- An unattended intent needs the opt-in consent record for that same user and rule. With no
  matching `AutomationSetting` the run refuses with `AUTOMATION_CONSENT_REQUIRED` before an
  order exists.
- A session key's scope is checked before the signer is touched: unknown, revoked, expired,
  another owner, another chain, a token outside the allow-list or a notional past either cap
  all refuse. On the interactive path spend is recorded only after a signature, so a refused
  order does not consume the cap; on the unattended path `reserve` records the buy's spend
  during authorization, before the pipeline signs, so an order that fails after authorization
  still counts against the day.
- An agent's money is bounded separately from its approval: the agent can deploy only the
  net cash its owner capped for it (`agent_buckets.cap_usd`), replayed from the ledger's
  attributed cash legs. An order past the cap refuses with `AGENT_BUCKET_EXCEEDED` before a
  quote. Only the agent's owner, and only a person, can move that cap; an agent key gets
  `AGENT_BUCKET_REQUIRES_PERSON`, and the cap is per key.

### 10. Executor signing boundary (built seam, unshipped client)

- The vault daemon is the process boundary. It exposes a fixed set of operations
  (`address_for_account`, `sign_approved_transaction`, `status`, `lock`, `unlock` and the two
  that set or revoke a session scope) and no generic "sign arbitrary transaction" operation. It listens on a unix socket (0600 in a 0700
  directory) or loopback, and refuses to start without two different per-start
  secrets of at least 32 bytes, one for the API and one for the host operator. Each request
  carries an HMAC-SHA-256 of its body. Only the operator's secret unlocks or changes a scope.
- `sign_approved_transaction` decodes the prepared bytes and compares every bound field
  with the approval before the signer is touched, so it cannot be used to sign a payload
  the approval did not produce. No operation returns a key, seed or passphrase.
- The API's client (`ezchain_api.services.vault_daemon`) relays to the daemon with a
  per-request HMAC over the body, the API's per-start secret and a fresh nonce. With that
  secret it cannot unlock the vault or change a session scope. Its signing path re-checks the intent binding and the
  handle's owner before the request, and keeps only the signature.
- The executor checks the intent against the risk decision it receives: amount, venue,
  wallet, mode and expiry; it decodes and binds the transaction before any signer runs.
- Replay protection uses a unique intent id, nonce tracking per chain and account, and
  expiry. Inside the vault daemon, every signing request must carry a fresh single-use
  nonce, so a captured request cannot be replayed during the same daemon run; the
  per-start secret already makes one from an earlier run useless.
- A local vault counts consecutive wrong passphrases per owner and refuses every unlock
  for a cooldown once the limit is reached, even with the right passphrase. A success
  clears the count, the cooldown starts a fresh budget, and locking the vault does not
  clear a lockout. The budget holds owner strings, counts and timestamps only.
- A watch-only identity is a first-class handle with no signing key: it answers its public
  address and refuses every signing request before the signer is touched.
- The executor refuses a new intent when the kill switch is on, even if the API were
  compromised; the switch is read from the database on every decision and fails closed
  when unreadable. A reduce-only exit still settles.
- Rotation and revocation are Red actions. The rotation registry is built: it refuses
  without a grant minted from an authenticated admin path, revokes the old handle in the
  same step as a rotation, appends an audit line with both public fingerprints, and records
  the signer fingerprint on each fill through a key handle, never a key. The product routes
  that drive it are built under `/api/v1/vault/keys`; they require `admin`, confine a
  scoped key to its own subject, and write an append-only `key_rotation_audit` row in the
  database before the key moves, so a revocation survives a restart.

### 11. API and web hardening (design)

- Content security policy would set `default-src 'self'`, no inline scripts, `connect-src`
  limited to the API origin and `frame-ancestors 'none'`; HSTS would be sent in public mode.
- WebSockets would check origin and session, scope each channel to a user, heartbeat and cap
  message size.

Neither is in the shipped build: no such response headers are configured and no WebSocket
route is registered.

### 12. Threat table

The table records the intended control for each threat. An item marked "shipped" is in
Part I and protects a deployment today; every other item is a target and does not.

| Threat | Intended control | Residual |
|---|---|---|
| Stolen laptop | non-custodial default means the laptop holds no key for on-chain orders; a session key is scoped by chain, token, caps and expiry and is revocable; a local imported key needs the passphrase and the file, and repeated guesses lock the vault out | a stolen unlocked laptop can use a session key within its caps until it is revoked; the paper build holds only simulated funds |
| Compromised session key | scope checked before the signer (chain, allow-list, per-trade and per-day caps, expiry), one-step revocation, audit line per rotation/revocation | the key can spend inside its caps until revoked; caps limit the loss |
| Malicious plugin | (shipped) containment (section 5), no keys, intent caps | a plugin can still lose its allocation via allowed intents; OS isolation is a target |
| Malicious same-user local process | unix socket 0600 in a 0700 directory, per-start HMAC secret, single-use nonce per signing request, a fixed set of operations, binding checked before signing | a process that can read the daemon's memory or the start secret can ask for signatures the binding allows |
| Compromised RPC | multi-provider, response sanity checks, quote divergence, simulation; paper refuses a mainnet endpoint at start | a coordinated lie can still misprice; caps limit loss |
| Malicious venue/aggregator | sell-quote requirement, route identity, min-out, simulation | exotic tokens may be unsellable — shown honestly |
| Credential leak | (shipped) three flat scopes, hashing, revocation, audit | `trade` or `admin` can still act until revoked; no per-user identity |
| Supply chain | pinned digests, SBOM, scan, review | zero-day in a dependency |
| Insider | audit log, approval threshold, no key export, rotation with an audit line | the deployment token is shared; per-user roles are a target |
| Replay/double-spend | intent idempotency, nonce tracking, receipt checks | chain reorg can reorder; adapter handles confirmation depth |
| DoS | read rate limit (shipped); bounded queues, timeouts and backpressure (remaining items are targets) | a public instance needs a reverse proxy or WAF |
| Data loss | verified backups, restore drill, forward-only migrations | losing the vault passphrase or file is unrecoverable by design; non-custodial orders are recoverable from the wallet |
| Prompt injection into an agent | scoped key, no approve/arm/mint tool, automation gate would queue every agent order, hard budgets, no key in the loop, bucket reads scoped to the calling key | a compromised model that only lies in its prose: no structural control catches prose, so read the platform record — see [PROMPT-INJECTION.md](PROMPT-INJECTION.md) |

## Reporting

The root `SECURITY.md` defines the disclosure process (private advisory, 90-day window).
Never open a public issue with a working exploit or key material.

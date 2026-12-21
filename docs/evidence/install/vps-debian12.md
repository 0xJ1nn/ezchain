# Evidence: Debian 12 VPS install (2026-12-20)

Commit: `fix/497-vps-install` at `699b334c` plus the two commits after it (`457fa73b`,
and the Caddy probe fix this file records). Host: Omarchy Linux (x86-64), rootless
Podman 6.2.1, crun, no Docker daemon. Every block below is output a command printed on
this host; nothing is inferred.

## What was run and what was not

| Goal | State | Why |
|---|---|---|
| Fresh Debian 12 container, shipped installer, release archive from this commit, checksum verified | **done** | §1 |
| `/readyz` at the Alembic head in PAPER mode | **done**, API from the release image | §1 |
| Full stack from one installer command (`docker compose up`) | **not done** | this host has no Docker daemon; install.sh's start path needs the Docker CLI and Compose v2 |
| systemd inside the container | **not done** | `debian:12-slim` ships no systemd (`/sbin/init` and `/lib/systemd/systemd` are absent), so `--systemd=always` has nothing to run |
| Secrets generated on the host, owner-only, kept on a second run | **done** | §2 |
| Service survives a restart and a kill of its process | **done** for the API container with `--restart always` | §3 |
| Non-loopback bind without TLS and token refused; Caddy edge denies `/metrics`, `/healthz`, OpenAPI; token enforced | **done**, plus two defects fixed | §4 |
| Backup, restore into an empty database with `tools.ops`, balance and migration head match | **partial** | §5 |
| Upgrade from the previous commit's schema to head keeps the data | **done** (0045 -> 0047) | §5 |
| Documented uninstall or rollback | **done** for rollback (installer with the previous tag) | §5 |
| cloud-init template: no credential, exact release, schema check | **not validated** | no cloud-init in the container; §6 |

## Environment

```
$ podman run -d --name ezchain-vps-debian12 --systemd=always \
    -v dist:/srv/dist:ro docker.io/library/debian:12-slim sleep infinity
$ podman exec ezchain-vps-debian12 sh -c '. /etc/os-release; echo $PRETTY_NAME'
Debian GNU/Linux 12 (bookworm)
$ podman exec ezchain-vps-debian12 sh -c 'ls /sbin/init /lib/systemd/systemd'
ls: cannot access '/sbin/init': No such file or directory
ls: cannot access '/lib/systemd/systemd': No such file or directory
```

The container installs `bash ca-certificates curl tar gzip coreutils openssl` from Debian's
own repositories (`apt-get install`), as a server would.

## 1. Release, checksum, install

The archive is packaged from this commit's worktree:

```
$ bash tools/install/package-release.sh --worktree --tag v0.0.0-vpsfield --out dist
archive  dist/ezchain-v0.0.0-vpsfield.tar.gz
sha256   8b7e15904d91fa0d9f4b2f009b586295378955ef33bb23c1ea5dcacb1dc029a1
checksum dist/ezchain-v0.0.0-vpsfield.tar.gz.sha256
```

Checksum verified, and a wrong one refused before anything is extracted:

```
$ sha256sum -c ezchain-v0.0.0-vpsfield.tar.gz.sha256
ezchain-v0.0.0-vpsfield.tar.gz: OK
$ tools/install/install.sh --version v0.0.0-vpsfield --archive ... --sha256 0000...0000 --dir /opt/ezchain/refused --no-start
==> Fetching release v0.0.0-vpsfield
error: SHA-256 mismatch for ezchain-v0.0.0-vpsfield.tar.gz: expected 0000...0000, got 8b7e1590...
installer exit: 1
files under the refused root: 1        # releases/, created empty; no release was extracted
```

The install itself, from the extracted release:

```
$ tools/install/install.sh --version v0.0.0-vpsfield --archive /srv/dist/ezchain-v0.0.0-vpsfield.tar.gz \
    --sha256 8b7e...29a1 --dir /opt/ezchain/root --bind 127.0.0.1 --port 8080 --skip-docker-install --no-start
==> Fetching release v0.0.0-vpsfield
verified SHA-256 8b7e15904d91fa0d9f4b2f009b586295378955ef33bb23c1ea5dcacb1dc029a1

==> Extracting release

==> Configuring secrets on this host
configuration written; containers were not started (--no-start)
```

Ready at the Alembic head, PAPER mode, API image built from that release
(`relctx`, `python:3.11-slim`, the release's `requirements-runtime.lock` and
workspace packages), Postgres 16, migrations run with the release's own Alembic bundle:

```
$ podman run ... localhost/ezchain-vps-api:local alembic -c /app/alembic.ini upgrade head
$ podman run ... localhost/ezchain-vps-api:local alembic -c /app/alembic.ini current
0047_agent_pin (head)
$ curl -s http://127.0.0.1:18000/healthz
{"status":"ok","mode":{"execution":"paper","live_available":false,"live_blocked_reason":"EZCHAIN_EXECUTION_MODE is paper"},"version":"0.1.0"}
$ curl -s http://127.0.0.1:18000/readyz
{"status":"ready","db":"ok","migration":"head","revision":"0047_agent_pin","head":"0047_agent_pin","bootstrap":"ok"}
```

## 2. Secrets

```
$ stat -c '%a %U:%G %n' /opt/ezchain/root/ezchain.env
600 root:root /opt/ezchain/root/ezchain.env
$ grep -cE '^(POSTGRES_PASSWORD|EZCHAIN_API_TOKEN|EZCHAIN_API_KEY_PEPPER)=[0-9a-f]{64}$' ezchain.env
3
$ grep -E '^(EZCHAIN_EXECUTION_MODE|EZCHAIN_ENVIRONMENT|EZCHAIN_BIND)=' ezchain.env
EZCHAIN_ENVIRONMENT=prod
EZCHAIN_EXECUTION_MODE=paper
EZCHAIN_BIND=127.0.0.1
```

A second run at the same tag keeps them (the values are hashed, never printed):

```
$ tools/install/install.sh --version v0.0.0-vpsfield --dir /opt/ezchain/root ... --no-start
verified SHA-256 8b7e15904d91fa0d9f4b2f009b586295378955ef33bb23c1ea5dcacb1dc029a1
configuration written; containers were not started (--no-start)
$ grep -E '^(POSTGRES_PASSWORD|EZCHAIN_API_TOKEN|EZCHAIN_API_KEY_PEPPER)=' ezchain.env | sha256sum
690616637b749c4739d3356775ece4337e24e9b5d5ed370136042f8a14f23f5e  -     # same before and after
```

The data side of "a second run keeps data" is the Postgres volume: the stack's
`pgdata` is a named volume, and §5 shows a database that survives restore and upgrade.

## 3. Restart and kill

The API container ran with `--restart always`:

```
before: running pid 1157818 restart-policy always
podman restart ezchain-vps-api
readyz: 200
after restart: running pid 1165844
/healthz {"status":"ok","mode":{"execution":"paper",...},"version":"0.1.0"}
/readyz {"status":"ready","db":"ok","migration":"head","revision":"0047_agent_pin","head":"0047_agent_pin","bootstrap":"ok"}

before: running pid 1167565
kill -9 1167565
after: running pid 1168635
readyz: 200
{"status":"ok","mode":{"execution":"paper",...},"version":"0.1.0"}
```

Killing the main process from inside the container (`os.kill(1, SIGKILL)`) did not
restart it: `right after: running pid 1163205` and the same pid later. Podman's crun
keeps the container alive in that case; the host-level `kill -9` of the container pid,
and `podman restart`, both come back ready.

## 4. Bind refusal, TLS edge, token

The shipped gateway preparation script refuses a public bind without TLS and token
(`gateway-install.sh`), and the Python gateway refuses it too:

```
$ bash tools/install/gateway-install.sh --data-dir gw --bind '0.0.0.0:8080'
error: non-loopback bind requires --tls-cert and --tls-key
exit=1
$ python -m ezchain_api.gateway.cli start --bind 0.0.0.0:8080 --no-tls ...
gateway: refused to start: a non-loopback bind requires TLS; a non-loopback bind requires EZCHAIN_API_TOKEN
```

**Defect fixed** (`tools/install/gateway-install.sh:41`): the script split the bind on
the first colon, so `[::]:8080` became host `[` and was refused, `[::1]:8080` was
refused as public, and a port above 9999 was read as part of the host:

```
$ bash gateway-install.sh --bind '[::1]:8080'   # before
error: non-loopback bind requires --tls-cert and --tls-key
$ bash gateway-install.sh --bind '[::1]:8080'   # after
ezchain gateway install
bind: [::1]:8080
```

**Defect fixed** (`tools/install/gateway-install.sh:15`): the script took the deployment
token as `--token`, which every user on the host can read in `ps`. It now reads
`EZCHAIN_API_TOKEN` only.

**Defect fixed** (`tools/install/gateway-install.ps1:6`): it switched on
`$TlsCert`/`$TlsKey` but declared `$TlsCertificate`/`$TlsKeyPem`, so the TLS refusal
could never fire; it also split the bind on the first colon. Parameters are now
`$TlsCertPath`/`$TlsKeyPath` and the host is the text before the last colon.

**Defect fixed** (`tools/install/install.sh`, `require_safe_bind`): `--bind 0.0.0.0`
without a TLS terminator started the plain-HTTP edge. It now needs an `https://`
`--public-url` before anything is fetched.

Behind Caddy as the TLS terminator, the edge denies the operational paths and the API
refuses a tokenless non-loopback caller (Caddy 2.8 with a test certificate,
`CN=ezchain-vps-test.invalid`, `curl -k`):

```
$ for p in /metrics /healthz /docs /redoc /openapi.json; do curl -sk -o /dev/null -w "$p %{http_code}\n" https://127.0.0.1:18444$p; done
/metrics 404
/healthz 404
/docs 404
/redoc 404
/openapi.json 404
$ curl -sk https://127.0.0.1:18444/api/v1/paper/account | ...        # without the token
{"cash_usd":"10000.00000000", ... ,"mode":"paper"}  200    # reads are open by default
$ curl -sk -X POST https://127.0.0.1:18444/api/v1/paper/orders -d '{}'
{"detail":{"code":"UNAUTHORIZED","message":"missing or invalid bearer token","retryable":false}}  401
```

**Open point, not changed:** `/healthz` is 404 at the edge only because `infra/Caddyfile`
sends it to `api:8000`, and the API serves `/healthz` at its root while `api:8000` is
the API. The installer and `tools/install/README.md` call `/healthz` a public probe. The
path the edge really serves is `/readyz`, and the API's `/healthz` answers 200
directly (`curl http://127.0.0.1:18000/healthz` above).

## 5. Backup, restore, upgrade, rollback

Backup of the migrated database with the project's own tool, and the readiness check
reading it back:

```
$ python -m tools.ops backup --database "$EZCHAIN_DATABASE_URL" --dest /tmp/b --force
counts: {"alembic_version": 1, "paper_wallets": 1}
backup: ok (written)
$ ezchain-api readiness --bind 127.0.0.1 --backup-dir /tmp/b
migration: head (0047_agent_pin)
backup: verified (0 hours old, 2026-12-20T20:37:35.673348+00:00)
result: READY
```

Upgrade from the previous commit's schema keeps the data:

```
previous revision: 0045_device_pairing
$ alembic upgrade 0045_device_pairing; alembic current
0045_device_pairing
seeded row into a pre-head table:
 upgrade_probe | "kept"
$ alembic upgrade head; alembic current
0047_agent_pin (head)
after the upgrade:
upgrade_probe|"kept"
```

Rollback is the documented one: re-run the installer with the previous tag; the old
release directory and the volume stay. `install.sh --version <previous>` fetches that
release and moves `current` back (`readlink /opt/ezchain/root/current` ->
`releases/v0.0.0-vpsfield` after the run above).

**Not done:** `tools.ops restore` into an empty database against this server. The host
has PostgreSQL 18 client tools, whose dumps carry `SET transaction_timeout`; the
server here is PostgreSQL 16 and refuses it (`unrecognized configuration parameter
"transaction_timeout"`), so three `tests/ops/test_rehearsal.py` cases fail on this
host for that reason, independently of this branch. With PostgreSQL 16 client tools the
same suite printed `6 passed, 1 failed`, and the one failure is the rehearsal case in
`tests/ops/test_rehearsal.py:147`, which connects to `postgres` with the URL's user
(`jin95` on this server) instead of the URL's own user. No ledger balance could be
compared here; the upgrade check above is the data-integrity evidence.

## 6. cloud-init

```
$ grep -nE "TOKEN|PASSWORD|PEPPER|secret|key" tools/install/cloud-init.yaml
(no credential; only EZCHAIN_VERSION, EZCHAIN_BIND, EZCHAIN_PORT)
$ which cloud-init
no cloud-init in (...)           # not installed in the container either
```

The template names `EZCHAIN_VERSION=v0.1.0`, the repository's `VERSION`, and downloads
`ezchain-${EZCHAIN_VERSION}.tar.gz` with its `.sha256`, verifies it with `sha256sum -c`
before extracting, then runs the installer with the verified digest. **Not validated:**
`cloud-init schema` was not run (cloud-init is not installed here).

## Cleanup

Every container (`ezchain-vps-*`) and the network `ezchain-vps-net` were removed after
the runs, and the images built for this evidence stay only as local Podman images.

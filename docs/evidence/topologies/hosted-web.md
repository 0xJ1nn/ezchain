# Topology evidence - hosted web

Issue #500. Topology: the workstation served from one host - Postgres, the migration job,
the API, the Next.js web app and Caddy as the only published port
([docs/SELF-HOSTING.md](../../SELF-HOSTING.md), [docs/INFRA.md](../../INFRA.md) §1-3).
Recorded 2026-12-07 at `origin/main` commit
`a9ee113a06180c6c650429e43279626f836760e3`, on macOS (Darwin, arm64), Apple M3, 8 GB RAM,
Python 3.11.18. This record supersedes the `8ef56e5d` record of the same day: the earlier
one could not prove a backup/restore, and this one can.

Every result below is the output of the command shown next to it in the worktree
`.worktrees/w7/500b` at that commit (the publication audit reads the live tracker).
Nothing is inferred. `P` is the worktree-prefixed `PYTHONPATH` from BRIEF-COMMON. No
performance claim is made anywhere in this record.

## Runs at this commit

```bash
ezchain-heavyq run --name "w7 500 topology proofs" -- env -u PYTHONPATH PYTHONPATH="$P" \
  .venv/bin/pytest tests/api/test_paper_orders.py tests/api/test_config.py \
  tests/api/test_gateway.py tests/api/test_api_keys.py tests/api/test_agent_permissions.py \
  tests/api/test_approvals_api.py tests/api/test_stream.py \
  tests/api/test_protection_survival.py tests/api/test_cli_readiness.py \
  tests/api/test_reconciliation.py -q
# 141 passed, 1 warning in 100.68s (0:01:40)
```

First-run readiness of the API, against a scratch Postgres migrated to head and backed up
with `tools.ops.backup` (scratch database dropped afterwards):

```bash
EZCHAIN_DATABASE_URL="$DB" EZCHAIN_BACKUP_DIR="$D/backups" \
  .venv/bin/ezchain-api readiness --bind 127.0.0.1 --backup-dir "$D/backups"
# ezchain first-run readiness
# listener: 127.0.0.1 (loopback)
# deployment token: unset
# read authentication: open
# migration: head (0044_discovery_filter_presets)
# backup: verified (0 hours old, 2026-12-07T10:34:02.562416+00:00)
# result: READY
# exit=0
```

The language map on this worktree at the same commit: `language-map: ok - 28 declared
layers and crates, no undeclared edge` (exit 0).

The publication audit over the 150 open issues: **exit 1**, 81 findings, **33 blocking**
on 21 issues (19 `no-acceptance`, 10 `internal-id`, 4 `assistant-name`), plus 48 review
findings (32 `board-vocabulary`, 16 `no-labels`) - **red**. The issue texts are the
owner's; cleanup is #488.

The backup/restore rehearsal at this head **passes**:

```bash
ezchain-heavyq run --name "w7 500 restore rehearsal" -- env -u PYTHONPATH PYTHONPATH="$P" \
  .venv/bin/python -m tools.ops rehearse --admin-database "postgresql+psycopg://0xj1n@/postgres?host=/tmp" \
  --dest "$D" --pg-dump /opt/homebrew/opt/postgresql@16/bin/pg_dump \
  --pg-restore /opt/homebrew/opt/postgresql@16/bin/pg_restore
# seed: {"fills": 7, "orders": 7, "replayed": 1}
# backup: {"alembic_version": "0044_discovery_filter_presets", "bytes": 86759,
#   "counts": {"alembic_version": 1, "ledger_entries": 33, "market_snapshots": 2,
#     "paper_fills": 7, "paper_orders": 7, "paper_wallets": 26}, ...}
# timings: {..., "recovery_seconds": 0.24122283299220726, "recovery_seconds_rounded": 0.241, ...}
# restore: {"differences": [], "ok": true,
#   "reconciliation": {"detail": "13 checks pass", "ok": true,
#     "totals": {"cash_usd": "9847.09", ..., "genesis_usd": "10000", ...}}, ...}
# rehearse: ok - recovery 0.241s, reconciliation ok
```

Long JSON lines are elided only with `...`; every value shown is verbatim. The earlier
record's failure was the seed's paper buy rejected `SAFETY_UNVERIFIED`; an unattributed
caller may now pass the token-safety warning (`a0adfeaf`, #691), so the seed fills and the
drill runs.

## Exit criteria

| Criterion | State | Evidence |
|---|---|---|
| First-run and readiness probes | **proven** (API) / **unverified** (web first open) | `ezchain-api readiness` -> `result: READY` at head `0044_discovery_filter_presets`; `tests/api/test_cli_readiness.py`. The Next.js first-open screen was not exercised |
| A real paper buy and sell through the edge | **partial** | `tests/api/test_paper_orders.py` passes through the API edge at router level; Caddy -> Next -> API was not started, so the browser path is unverified |
| Binding and TLS refusal | **proven** (refusal logic) / **unverified** (Caddy TLS) | `tests/api/test_gateway.py` and `tests/api/test_config.py` in the 141; Caddy's TLS termination was not run |
| Pairing expiry and revocation | **partial** | no pairing protocol exists; scoped-key expiry and revocation are proven by `test_api_keys.py::test_revoked_and_expired_keys_are_denied` |
| A read-only attach | **proven** (API) / **unverified** (the `/m` phone view) | `tests/api/test_agent_permissions.py`; `apps/web/app/m/page.tsx` is the read-only view and was not opened in a browser |
| A phone approval | **partial** | `tests/api/test_approvals_api.py` proves the person approval over REST; there is no native phone app (`docs/REMOTE-SURFACES.md` §1) |
| The stream's security controls | **proven** | `tests/api/test_stream.py` - read key refused on a trade stream, cross-origin upgrade refused, 401 without a credential, principal isolation |
| The custody path chosen for remote keys | **documented + tested** | `docs/REMOTE-SURFACES.md` §2: remote surfaces hold scoped keys only and never a venue key or the vault; scope boundary tested in `test_agent_permissions.py` |
| Client-disconnect and restart drills | **proven** (paper ledger) / **unverified** (web client) | `test_protection_survival.py::test_an_armed_exit_survives_a_disconnect_and_a_restart` - one order, one fill, balanced group. A browser disconnect/reconnect was not run |
| Backup restore at the migration head | **proven** | `tools.ops rehearse` -> `rehearse: ok - recovery 0.241s, reconciliation ok` at head `0044_discovery_filter_presets`: the source was dropped, the restore matched row-for-row (`differences: []`) and 13 reconciliation checks pass |
| Signed installers where promised | **unverified - OWNER** | owner decision (7 Dec): desktop ships macOS (signed + notarised) and Linux; the macOS artifacts are owner-held, the Linux record predates this commit, Windows is later. The web container images were not built here either |
| A clean language-map and publication gate | **partial** | language map ok; publication audit red (33 blocking matches on 21 issues) |

## What is missing

- The Compose stack (or any live Caddy -> web -> API edge) at this commit: the Edge
  paper buy and sell, TLS, and the `/m` read-only view in a browser.
- Signed installer artifacts from the owner.
- Issue texts fixed or reclassified until the publication audit is clean (#488).
- Multi-user / team scaling is untested by the project's own statement
  ([docs/INFRA.md](../../INFRA.md) §1) and is not claimed here.

An unproven criterion blocks the release; none of the rows above is waived in prose.

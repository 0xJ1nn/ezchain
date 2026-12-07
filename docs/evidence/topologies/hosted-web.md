# Topology evidence - hosted web

Issue #500. Topology: the workstation served from one host - Postgres, the migration job,
the API, the Next.js web app and Caddy as the only published port
([docs/SELF-HOSTING.md](../../SELF-HOSTING.md), [docs/INFRA.md](../../INFRA.md) §1-3).
Recorded 2026-12-07 at `origin/main` commit
`8ef56e5dfdcf633b600c5b8738b0cee9921a2d31`, on macOS (Darwin, arm64), Apple M3, 8 GB RAM,
Python 3.11.18.

Every result below is the output of the command shown next to it in the worktree
`.worktrees/w7/500` at that commit. Nothing is inferred. `P` is the worktree-prefixed
`PYTHONPATH` from BRIEF-COMMON. No performance claim is made anywhere in this record.

## Runs at this commit

```bash
ezchain-heavyq run --name "w7 500 topology proofs" -- env -u PYTHONPATH PYTHONPATH="$P" \
  .venv/bin/pytest tests/api/test_paper_orders.py tests/api/test_config.py \
  tests/api/test_gateway.py tests/api/test_api_keys.py tests/api/test_agent_permissions.py \
  tests/api/test_approvals_api.py tests/api/test_stream.py \
  tests/api/test_protection_survival.py tests/api/test_cli_readiness.py \
  tests/api/test_reconciliation.py -q
# 138 passed, 1 warning in 30.26s
```

First-run readiness, against a scratch Postgres migrated to head and backed up with
`tools.ops.backup`:

```bash
EZCHAIN_DATABASE_URL="$DB" EZCHAIN_BACKUP_DIR="$D/backups" \
  .venv/bin/ezchain-api readiness --bind 127.0.0.1 --backup-dir "$D/backups"
# ezchain first-run readiness
# listener: 127.0.0.1 (loopback)
# deployment token: unset
# read authentication: open
# migration: head (0041_alert_rules)
# backup: verified (0 hours old, …)
# result: READY
# exit=0
```

Language map on a clean clone at the same commit: `language-map: ok - 28 declared layers
and crates, no undeclared edge` (exit 0).

Publication audit over 149 open issues: **exit 1**, 32 blocking matches (18
`no-acceptance`, 10 `internal-id`, 4 `assistant-name`) on 20 issues - **red**.

The backup/restore rehearsal at this head **fails** before the dump:

```bash
.venv/bin/python -m tools.ops rehearse --admin-database "postgresql+psycopg://…/postgres" --dest "$D"
# RuntimeError: rehearsal order 'rehearsal-buy-a-1' did not fill:
#   rejected SAFETY_UNVERIFIED
```

## Exit criteria

| Criterion | State | Evidence |
|---|---|---|
| First-run and readiness probes | **proven** (API) / **unverified** (web first open) | `ezchain-api readiness` → `result: READY`; `tests/api/test_cli_readiness.py`. The Next.js first-open screen was not exercised |
| A real paper buy and sell through the edge | **partial** | `tests/api/test_paper_orders.py` passes through the API edge at router level; Caddy → Next → API was not started, so the browser path is unverified |
| Binding and TLS refusal | **proven** (refusal logic) / **unverified** (Caddy TLS) | `tests/api/test_gateway.py` and `tests/api/test_config.py` in the 138; Caddy's TLS termination was not run |
| Pairing expiry and revocation | **partial** | no pairing protocol exists; scoped-key expiry and revocation are proven by `test_api_keys.py::test_revoked_and_expired_keys_are_denied` |
| A read-only attach | **proven** (API) / **unverified** (the `/m` phone view) | `tests/api/test_agent_permissions.py`; `apps/web/app/m/page.tsx` is the read-only view and was not opened in a browser |
| A phone approval | **partial** | `tests/api/test_approvals_api.py` proves the person approval over REST; there is no native phone app (`docs/REMOTE-SURFACES.md` §1) |
| The stream's security controls | **proven** | `tests/api/test_stream.py` - read key refused on a trade stream, cross-origin upgrade refused, 401 without a credential, principal isolation |
| The custody path chosen for remote keys | **documented + tested** | `docs/REMOTE-SURFACES.md` §2: remote surfaces hold scoped keys only and never a venue key or the vault; scope boundary tested in `test_agent_permissions.py` |
| Client-disconnect and restart drills | **proven** (paper ledger) / **unverified** (web client) | `test_protection_survival.py::test_an_armed_exit_survives_a_disconnect_and_a_restart` - one order, one fill, balanced group. A browser disconnect/reconnect was not run |
| Backup restore at the migration head | **unverified - blocked** | `tools.ops rehearse` refuses at the seed step (`SAFETY_UNVERIFIED`) |
| Signed installers where promised | **unverified** | owner decision (7 Dec): desktop ships macOS (signed + notarised) and Linux; the macOS artifacts are owner-held, the Linux record predates this commit, Windows is later. The web container images were not built here either |
| A clean language-map and publication gate | **partial** | language map ok; publication audit red (32 blocking matches) |

## What is missing

- The Compose stack (or any live Caddy → web → API edge) at this commit: the Edge
  paper buy and sell, TLS, and the `/m` read-only view in a browser.
- A working backup/restore rehearsal at this head.
- Signed installer artifacts from the owner.
- Issue texts fixed or reclassified until the publication audit is clean.
- Multi-user / team scaling is untested by the project's own statement
  ([docs/INFRA.md](../../INFRA.md) §1) and is not claimed here.

An unproven criterion blocks the release; none of the rows above is waived in prose.

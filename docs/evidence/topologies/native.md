# Topology evidence - native install

Issue #500. Topology: a native install on a host the operator owns - the API and web
server as systemd user services, no container runtime, no root
([docs/SELF-HOSTING-NATIVE.md](../../SELF-HOSTING-NATIVE.md); the desktop first-run setup
is [docs/DESKTOP.md](../../DESKTOP.md)). Recorded 2026-12-07 at `origin/main` commit
`8ef56e5dfdcf633b600c5b8738b0cee9921a2d31`, on macOS (Darwin, arm64), Apple M3, 8 GB RAM,
Python 3.11.18.

Every result below is the output of the command shown next to it, run in the worktree
`.worktrees/w7/500` at that commit. Nothing is inferred. `P` is the worktree-prefixed
`PYTHONPATH` from BRIEF-COMMON.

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
`tools.ops.backup` (scratch database dropped afterwards):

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

The language map on a clean clone at the same commit: `language-map: ok - 28 declared
layers and crates, no undeclared edge` (exit 0).

The publication audit over 149 open issues: **exit 1**, 32 blocking matches (18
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
| First-run and readiness probes | **proven** (API) / **unverified** (desktop first-run screen) | `ezchain-api readiness` → `result: READY` at head 0041_alert_rules; `tests/api/test_cli_readiness.py` in the 138; the desktop first-run screen was not exercised on this host |
| A real paper buy and sell through the edge | **partial** | `tests/api/test_paper_orders.py` passes through the API edge at router level; no live web/Caddy edge was started, so the browser path is unverified |
| Binding and TLS refusal | **proven** | `tests/api/test_gateway.py` (`test_non_loopback_without_tls_and_token_is_refused`, `test_tls_without_certificate_and_key_is_refused`) and `tests/api/test_config.py` in the 138 |
| Pairing expiry and revocation | **partial** | there is no "pairing" concept in this build; scoped-key expiry and revocation are proven by `test_api_keys.py::test_revoked_and_expired_keys_are_denied` |
| A read-only attach | **proven** (API) | `tests/api/test_agent_permissions.py` - a read-scoped key cannot use trade/admin routes |
| A phone approval | **partial** | `tests/api/test_approvals_api.py` proves the person approval over REST; there is no native phone app (`docs/REMOTE-SURFACES.md` §1), so a real phone approval is unverified |
| The stream's security controls | **proven** | `tests/api/test_stream.py` - read key refused on a trade stream, cross-origin upgrade refused, 401 without a credential, principal isolation |
| The custody path chosen for remote keys | **documented + tested** | `docs/REMOTE-SURFACES.md` §2: remote surfaces hold scoped keys only and never a venue key or the vault; the scope boundary is tested in `test_agent_permissions.py`. No custody path ran on a real remote host |
| Client-disconnect and restart drills | **proven** (paper ledger) | `tests/api/test_protection_survival.py::test_an_armed_exit_survives_a_disconnect_and_a_restart` - one order, one fill, balanced ledger group across the restart |
| Backup restore at the migration head | **unverified - blocked** | `tools.ops rehearse` refuses at the seed step (`SAFETY_UNVERIFIED`); no restore was proven at this commit |
| Signed installers where promised | **unverified** | owner decision (7 Dec): desktop ships macOS (signed + notarised) and Linux; the macOS artifacts are owner-held and the committed Linux evidence predates this commit. Nothing signed was produced or verified here |
| A clean language-map and publication gate | **partial** | language map ok; publication audit red (32 blocking matches) |

## What is missing

- A fix to the rehearsal seed so a backup/restore can be proven at this head (the seed's
  snapshot lacks verified safety evidence after the fail-closed rule).
- A live native install on a host: systemd units started, web first-run screen walked,
  a browser buy and sell through the edge.
- The owner's signing identity for the macOS installer (and a fresh Linux build record).
- Issue texts fixed or reclassified until the publication audit has no blocking finding.

An unproven criterion blocks the release; none of the rows above is waived in prose.

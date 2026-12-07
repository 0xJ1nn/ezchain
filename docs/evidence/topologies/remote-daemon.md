# Topology evidence - remote daemon

Issue #500. Topology: the workstation daemon runs on the operator's machine and a remote
surface (phone-sized web view, chat client or agent) attaches to it with a scoped key,
never with a venue key ([docs/REMOTE-SURFACES.md](../../REMOTE-SURFACES.md)). Recorded
2026-12-07 at `origin/main` commit `8ef56e5dfdcf633b600c5b8738b0cee9921a2d31`, on macOS
(Darwin, arm64), Apple M3, 8 GB RAM, Python 3.11.18.

Every result below is the output of the command shown next to it in the worktree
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

First-run readiness of the daemon's API, against a scratch Postgres migrated to head and
backed up with `tools.ops.backup`:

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
| First-run and readiness probes | **proven** (daemon API) / **unverified** (remote client) | `ezchain-api readiness` → `result: READY`; `tests/api/test_cli_readiness.py`; no remote client attached |
| A real paper buy and sell through the edge | **partial** | `tests/api/test_paper_orders.py` passes through the API edge at router level; the remote surface's own request path was not exercised |
| Binding and TLS refusal | **proven** (refusal logic) / **unverified** (real TLS listener) | `tests/api/test_gateway.py` and `tests/api/test_config.py` in the 138; a non-loopback TLS listener was never started |
| Pairing expiry and revocation | **partial** | no pairing protocol exists; scoped-key expiry and revocation are proven by `test_api_keys.py::test_revoked_and_expired_keys_are_denied` |
| A read-only attach | **partial** | `tests/api/test_agent_permissions.py` proves a read-scoped key cannot trade or administer; no real remote client attached |
| A phone approval | **partial** | `tests/api/test_approvals_api.py` proves the person approval over REST; no native phone app exists (`docs/REMOTE-SURFACES.md` §1), so a real phone approval is unverified |
| The stream's security controls | **proven** | `tests/api/test_stream.py` - read key refused on a trade stream, cross-origin upgrade refused, 401 without a credential, principal isolation |
| The custody path chosen for remote keys | **documented + tested** | `docs/REMOTE-SURFACES.md` §2: the remote surface holds a scoped key and never a venue key, `KeyHandle`, admin token or the vault; the scope boundary is tested in `test_agent_permissions.py` |
| Client-disconnect and restart drills | **proven** (paper ledger) / **unverified** (remote client) | `test_protection_survival.py` closes the client session and restarts the daemon's sessions: one order, one fill, balanced group. A stream reconnect from a real remote client was not run |
| Backup restore at the migration head | **unverified - blocked** | `tools.ops rehearse` refuses at the seed step (`SAFETY_UNVERIFIED`) |
| Signed installers where promised | **unverified** | the remote surface has no installer; the daemon/desktop artifacts are owner-held (macOS signed + notarised, Linux). Nothing signed was produced or verified here |
| A clean language-map and publication gate | **partial** | language map ok; publication audit red (32 blocking matches) |

## What is missing

- A real remote client (phone or chat) attaching with a scoped key, including a phone
  approval and a reconnect after a dropped stream.
- A non-loopback listener with TLS, and a client that verifies it.
- A pairing protocol, if one is intended: today the mechanism is scoped API keys with
  expiry and revocation.
- A working backup/restore rehearsal at this head.
- The owner's signing identity for the shipped desktop artifacts.
- Issue texts fixed or reclassified until the publication audit is clean.

An unproven criterion blocks the release; none of the rows above is waived in prose.

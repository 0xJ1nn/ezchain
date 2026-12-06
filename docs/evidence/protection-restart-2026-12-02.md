# Evidence — armed exits survive a disconnect and a restart (#495), 2026-12-02

Branch `feat/495-protection-survival-drill`, based on `origin/main` at `5a16e3a9`.
Every result below is the output of the command shown next to it, run in that worktree
with the worktree's own sources on `PYTHONPATH` (not the shared editable install).

## What the drill covers

- An arm is created through the HTTP route and is a durable row, not a connection. No
  stream subscriber exists for the tick; closing the reader session and reading the row
  from a fresh session leaves it `armed`.
- A first daemon sees a safe mark, holds, and places nothing.
- A second daemon — a new session factory, a new mark source, a new executor — sees the
  stop crossed and sells once.
- A third daemon sees the triggered row and holds (`NOT_ARMED`); no second order or fill.
- The ledger has three balanced groups (genesis, the buy, the exit), one sell fill, the
  position at zero and cash derived from the persisted fills, not assumed.
- Separately, a broadcast claim written before a crash is booked exactly once by a new
  process, and a second reconcile pass adds nothing.

## Commands and observed output

```
env -u PYTHONPATH PYTHONPATH="$P" pytest tests/api/test_protection_survival.py \
  tests/executor/test_outbox_restart.py -q
# 2 passed
```

```
env -u PYTHONPATH PYTHONPATH="$P" pytest tests/api/test_protection*.py \
  tests/engine/test_protection*.py -q
# see the batch report for the printed count
```

## What is not verified here

The drift half of #495 — "an altered balance pauses the wallet with a typed reason" — is
owned by #460 (on-chain verification, open PR #661). `RECONCILE_DRIFT` is not in the
taxonomy on this branch, so there is nothing to pause the wallet with, and this drill does
not invent one. No funded address, node or Docker daemon was used; every mark and receipt
is a test double.

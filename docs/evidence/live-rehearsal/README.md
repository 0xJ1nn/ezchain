# Live-path rehearsal record - venue adapter, simulation and reconciliation

Scope: issue #602. This record covers the parts of the live path that can be rehearsed
without a key, funds or a live venue: the venue's chain `TransactionAdapter`, the
pre-broadcast simulation of the bytes it builds, and reconciliation of a crashed claim.
Everything below is the output of the command shown, run on this host in the worktree for
the branch; nothing is inferred from an earlier session.

No key is created, imported or read. The rehearsal's chain is Solana's devnet cluster id,
the RPC answer is a recorded fake, and the venue receipt is a recorded fake fill.

## Environment

- macOS (Darwin, arm64), 8 GB RAM, Python 3.11 in the project `.venv`.
- `P` is the worktree-prefixed `PYTHONPATH` from BRIEF-COMMON, so the worktree's own
  sources are imported, not the main checkout's.

## The rehearsal

```bash
ezchain-heavyq run --name "w7 602 rehearsal focused" -- \
  env -u PYTHONPATH PYTHONPATH="$P" \
  .venv/bin/pytest -q tests/executor/test_live_rehearsal.py
# 5 passed in 0.35s
```

The five cases, and what each one proves:

| Case | What it proves |
|---|---|
| `test_the_venue_adapter_builds_bytes_the_chain_decoder_binds_and_simulates` | `venue_adapter("solana")` builds through the chain registry; the chain's own decoder binds every approved field; `simulator_for("solana", transport)` simulates the exact built bytes and returns no money facts |
| `test_the_rehearsed_simulation_refuses_a_recorded_revert` | a recorded revert refuses with `SIMULATION_FAILED` before any signature could be asked for |
| `test_the_venue_adapter_refuses_a_chain_no_reviewed_builder_covers` | an unregistered chain is a typed `TRANSACTION_BUILD_FAILED`, never a generic builder |
| `test_the_venue_adapter_refuses_an_approval_for_another_chain` | an approval for another chain cannot be built by this chain's adapter |
| `test_reconciliation_rehearses_a_crashed_claim_exactly_once` | a claim in a file-backed outbox is booked from the venue's receipt exactly once; a second pass is inert and never asks the venue again |

## What is rehearsed, and what is not

- **Venue `TransactionAdapter`**: rehearsed. `ezchain_adapters.chains.registry.RegistryTransactionAdapter`
  is the one adapter a venue injects per chain; selection stays in the registry table.
- **Simulation stage**: the simulator port is rehearsed here with a recorded transport.
  The executor pipeline's own simulation stage is not on `main` in this branch's base; the
  wallet flow already simulates before asking for a signature, and its cases are in
  `tests/executor/test_wallet_flow.py`.
- **Reconciliation**: the outbox reconciler is rehearsed across a simulated restart. The
  chain-side verifier and the `RECONCILE_DRIFT` quarantine are covered by
  `tests/api/test_onchain_reconcile.py` and `tests/api/test_onchain_verification.py`
  (issue #460).
- **Not rehearsed**: a forked Solana validator or anvil, a real devnet key, a funded
  address, a real venue fill, and a live mode switch. Each needs an owner-held key,
  funds or the live gate, and is listed as an owner item in the pull request.

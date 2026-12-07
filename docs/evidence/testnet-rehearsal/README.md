# Rehearsal record - Binance Spot Testnet and Solana devnet (2026-12-07)

Scope: issue #473, at `origin/main` commit `8ef56e5d` in a worktree under
`.worktrees/w7/473`. Every result below is the output of the command shown next to it,
run on this host on 2026-12-07. Nothing is inferred, and no run is quoted from an
earlier session.

Owner decision (7 Dec 2026): the rehearsal covers **Solana devnet (airdrop)** and the
**Binance Spot Testnet** only; no EVM testnet. The EVM live path is therefore **not
rehearsed in 0.1.0** and stays **paper-only in 0.1.0**.

The Binance testnet credentials are read at runtime from the operator's
`~/.config/ezchain/testnet.env` by `tools/testbench/binance.py`; no key value appears in
this record, in a command, or in the output below.

## Environment

- macOS (Darwin, arm64), Apple M3, 8 GB RAM.
- Python 3.11.18 in the project `.venv`.
- `solana-cli 4.4.2 (src:742c456d; feat:9fd5a0b5, client:Agave)`.
- `P` is the worktree-prefixed `PYTHONPATH` from BRIEF-COMMON, so the worktree's own
  sources are imported, not the main checkout's.

## Cases

### 1. Binance Spot Testnet - the keyed suite

```bash
ezchain-heavyq run --name "w7 473 binance testnet" -- \
  env -u PYTHONPATH PYTHONPATH="$P" \
  EZCHAIN_TESTNET_ENV="$HOME/.config/ezchain/testnet.env" \
  .venv/bin/pytest tests/e2e_live/test_binance_testnet.py -q
# 14 passed, 3 skipped in 4.09s
```

17 cases collected. The 14 passes include every `testnetkeys` case - the credentials
were present and the calls went to `https://testnet.binance.vision`:

| Case | What it proves |
|---|---|
| `test_account_read` | the testnet account answers with balances and trading flags |
| `test_limit_order_far_from_market_then_cancel` | a real limit order rests on the testnet book and is cancelled |
| `test_market_order_on_liquid_pair_through_executor` | `Intent` through `ExecutionPipeline` into the journal on BTCUSDT |
| `test_refused_order_bad_symbol_has_reason_code` | a bad symbol is a typed refusal, not a crash |
| `test_refused_order_below_min_notional_has_reason_code` | below-minimum size is refused with `SIZE_BELOW_MIN` |
| `test_kill_switch_blocks_new_orders_but_allows_reduce_only` | the kill switch denies the buy and never blocks the reduce-only sell |
| `test_a_listed_trading_pair_is_verified_with_listing_evidence` and the five listing/host-refusal cases | venue listing evidence and the testnet-host allow-list |

The 3 skips are the declared gaps in the same file: the CEX trade-only key check
(#583), the warn|stop choice policy (RISK-POLICY), and the Bybit testnet suite (no key).

### 2. Pipeline and fixture suites (no bench, no real venue)

```bash
ezchain-heavyq run --name "w7 473 fixtures" -- \
  env -u PYTHONPATH PYTHONPATH="$P" EZCHAIN_TESTNET_ENV=/nonexistent \
  .venv/bin/pytest tests/e2e_live/test_integrity_refusals.py \
    tests/e2e_live/test_paper_parity.py tests/e2e_live/test_warnings.py \
    tests/e2e_live/test_agent_modes.py tests/e2e_live/test_live_gate.py \
    tests/e2e_live/test_bench_config.py -q
# 38 passed, 21 skipped, 1 xfailed in 12.92s
```

This is the transaction-binding, simulation-fixture, refusal, warning, paper-parity and
live-gate set. The skips are the bench-dependent cases (no local validator/forks were
started) and the surfaces another field still owns; the xfail is declared in the suite.

### 3. Restart drill on the paper ledger

```bash
ezchain-heavyq run --name "w7 473 restart survival" -- \
  env -u PYTHONPATH PYTHONPATH="$P" .venv/bin/pytest tests/api/test_protection_survival.py -q
# 1 passed, 1 warning in 0.26s
```

`test_an_armed_exit_survives_a_disconnect_and_a_restart` closes the client session, runs
the engine tick in separate sessions standing in for restarted daemons, and asserts one
sell order, one fill and a balanced ledger group across the gap. Reconciliation of the
paper ledger after the restart is the survival of the durable arm and the balanced
journal, not an in-memory retry.

### 4. Solana devnet

A devnet-only keypair was generated for this rehearsal and stored **outside the
checkout** in the operator's key store, file mode `600`. Its public key is
`HhN4qX2ztA6aJqsurpZbBHBuBHTR8tCby31bpsrrHewx`. The key file is devnet-only and its
contents were never read into a command or printed. The lead has been told where it is;
the path is deliberately not committed.

Funding by airdrop was **attempted and refused by the devnet faucet**:

```bash
solana airdrop 2 HhN4qX2ztA6aJqsurpZbBHBuBHTR8tCby31bpsrrHewx --url https://api.devnet.solana.com
# Error: airdrop request failed. This can happen when the rate limit is reached.
solana airdrop 1 ...   # same refusal
solana airdrop 0.5 ... # same refusal
solana balance HhN4... --url https://api.devnet.solana.com
# 0 SOL
```

So the funded-address part of the devnet rehearsal is **not proven**: the address exists
but holds no SOL, and no devnet transfer was sent. This needs faucet access (or an
owner-funded devnet address); it is commented on the issue.

The devnet RPC itself was exercised read-only with the published signed devnet fixture
(`tests/adapters/fixtures/chains/solana-wiresdk-sendtransaction.json`) through
`RpcSimulationTransport`:

```bash
# simulateTransaction, https://api.devnet.solana.com, fixture bytes (expired blockhash)
# HTTP 200, result.value.err = "BlockhashNotFound" (apiVersion 4.5.0-rc.1, slot 530222897)
# the repository parser raised SimulationDecodeError:
#   "the simulation answer has no readable outcome"
```

**Mismatch recorded at `8ef56e5d`, fixed since:** `packages/adapters/src/ezchain_adapters/chains/rpc_simulate.py`
`_solana` read `result["err"]`, but the JSON-RPC answer nests it as
`result["value"]["err"]` (the unit tests in `tests/adapters/test_chain_rpc_simulate.py`
faked the flat shape). The RPC round trip was real; the parser could not read a real
answer.

## Update - the Solana simulation parser reads a real answer

Same published fixture, same read-only `simulateTransaction` against
`https://api.devnet.solana.com`, after the fix:

```bash
# raw answer: context = {apiVersion: "4.5.0-rc.1", slot: 530429243}
# value keys: accounts, err, fee, innerInstructions, loadedAccountsDataSize,
#   loadedAddresses, logs, postBalances, postTokenBalances, preBalances,
#   preTokenBalances, replacementBlockhash, returnData, unitsConsumed
# value.err = "InvalidAccountForFee", logs = []
# RpcSimulationTransport.simulate("solana", fixture bytes)
# -> {"ok": false, "error": "SIMULATION_FAILED"}
```

The outcome is a failed simulation (the devnet account has no SOL for the fee), not a
decode error: the parser now reads the nested answer. `tests/adapters/test_chain_rpc_simulate.py`
pins the real shape (a success with logs, a nested error, the recorded devnet answer) and
refuses the old flat fake shape. The funded-address gap remains separately below.


### 5. EVM testnet

Not rehearsed, by the owner decision above. No EVM testnet was started and no EVM key was
used. The EVM live path stays paper-only in 0.1.0.

## What this record does not prove

| Item | State | What is needed |
|---|---|---|
| Solana devnet airdrop and a funded devnet transaction | **unverified** - the address still holds 0 SOL (`solana balance` on 2026-12-07) | OWNER: faucet access or an owner-funded devnet address; the devnet keypair is ready |
| Solana `simulateTransaction` through the repository parser | **proven** - reads `result.value.err`; the real devnet answer decodes to a failed simulation | nothing; `tests/adapters/test_chain_rpc_simulate.py` (22 passed) |
| API-level reconciliation across a process restart on a real deployment | **not run** - needs the Compose stack | the release-candidate Compose drill (#231, owner decision: run once at the RC) |
| EVM live path | **not rehearsed in 0.1.0** | owner decision: stays paper-only in 0.1.0 |

No case in this record enables live mode or creates a wallet key in the repository.

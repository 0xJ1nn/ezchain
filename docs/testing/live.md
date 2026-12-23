# Live rehearsal bench

This bench proves real-mode behaviour with fake money. It runs local forks of Ethereum,
Base, BNB Chain and Arbitrum, a local Solana validator, and browser wallets that sign with
published test vectors. It never enables live execution and never holds a user key.

## Safety before start

`python3 -m tools.testbench check` reads `tools/testbench/pins.json` and refuses to start
when a configured endpoint is on the denylist of known mainnet write endpoints, carries a
credential in its URL, is not TLS, or names a chain outside the allow-list. Fork endpoints
are read-only sources for Anvil; no code here sends a write to them. Fork heights are
pinned in the file, not read as "latest". Solana clones are read from the public cluster
into a validator bound to loopback.

Install the tools with Homebrew only:

    brew install foundry
    brew install solana

If a tool is absent, that chain is skipped with a reason. Exchange testnet suites need
test keys in `~/.config/ezchain/testnet.env`; when they are missing those suites are
skipped, never faked.

## Commands

    pnpm testbench:up       # or: make testbench-up
    pnpm testbench:down     # or: make testbench-down
    make testbench-status
    make testbench-check
    make e2e-live           # bench + API + Python suites + browser wallet suite

`up` prints the environment the suites expect. A single chain can be selected for a
narrow run with `EZCHAIN_TESTBENCH_CHAINS=ethereum`. Logs and per-run pids live in
`~/.cache/ezchain-testbench/`; the Solana signing key is generated afresh on each run and
never leaves that directory.

## Suites

- `tests/e2e_live/test_bench_config.py` — the no-real-money gate and the pinned blocks.
- `test_live_gate.py` — a missing, foreign or wrongly signed live gate record refuses.
- `test_chain_bench.py` — pinned forks, funded test account, impersonated transfer,
  validator funding and a verifiable wallet signature. Needs a running bench.
- `test_integrity_refusals.py` — reason codes for stale marks, missing quotes, unknown
  balances, reverts, wrong chains, tampered transactions and idempotency conflicts; the
  pipeline cases that exist are driven with the fake venue.
- `test_warnings.py` — registered choice codes, a person passing a size warning with the
  normal 650 ms hold, and reduce-only exits that entry gates never block.
- `test_agent_modes.py` — the scoped-key boundary that exists today.
- `test_fork_rehearsal.py` — live orders on a local Solana fork through the real signer process.
  It needs `surfpool` and the network, so it runs only with `EZCHAIN_FORK_REHEARSAL=1`
  (`EZCHAIN_SURFPOOL` names the binary). Run it serially: the public endpoints throttle.
- `test_paper_parity.py` — paper mode reporting, the kill switch before a venue call,
  and paper/live separation.
- `apps/web/e2e/live/wallet.spec.ts` — the injected EIP-1193 and wallet-standard stubs in
  sign, reject, tamper and timeout modes.

Run the browser suite with the config in `apps/web/e2e/live/playwright.config.ts`. It is
not picked up by either existing Playwright config.

## Honest gaps

Tests that need a surface another field has not merged skip with the owning field named
in the skip reason. The live order route, the Solana transaction and simulation stages and the
receipt reader exist, switched off. They are tested against a scripted chain, and
`test_fork_rehearsal.py` runs them on a local fork of Solana mainnet when asked to
([evidence](../evidence/live-rehearsal/fork-2026-12-23.md)). No case has run them on a test
network or on mainnet; a skip here is not a pass there. CI is declared in
`.github/workflows/e2e-live.yml` but this account has no Actions, so the evidence is the
local command and its printed counts.

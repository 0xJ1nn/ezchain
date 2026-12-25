# Changelog

Every release lists each change with its issue/PR and the evidence that it was checked on the release build. Baseline for each release diff: the previous release tag.

## [Unreleased]

| Change | Issue/PR | Verified on (evidence) |
|---|---|---|
| A narrow window shows the full page again after the agent panel was closed, and so does the strategy builder; before, the page was squeezed into a thin strip. A position without an exit plan no longer says "Sell is unavailable". Wallets and Security say the key vault runs from the host's command line and live execution is off, instead of "not built". The equity chart says that past points use current prices. Portfolio dates its header numbers and marks them PAPER, no longer calls all-time totals "30d", and its order and fill lists name the token instead of the chain. When the account or its exits cannot be read, Home says the stops are unknown and Portfolio says the positions were not read; before, they said every position had a stop and none were open | app walk-through | `apps/web/e2e/brand-shell.spec.ts`, `dashboard-history.spec.ts`, `dashboard.spec.ts` (`@live`) |
| Paper no longer books a gain a real order would not get: a quote more than 1% better than a fresh market price fills at the market price, and the order says so. The ticket shows the same price. Live orders are unchanged | ADR-0063 | `tests/paper/test_paper_price_cap.py`: 16 passed; `test_accounting.py`: the capped sale balances |
| Live orders were rehearsed on a local fork of Solana mainnet, still off in every build, and five faults were fixed: every buy was refused because a shown warning could not be accepted; the live wallet was never checked against the chain; an order left open by a crash waited for a second restart; a stop whose transaction failed never tried again; and on PostgreSQL a settled order was not booked, because its id was longer than the column (migration `0051`) | #898 | `docs/evidence/live-rehearsal/fork-2026-12-23.md`; `tests/api/test_live_execution.py`: 39 passed on SQLite and on PostgreSQL 16 |
| A stop or target that was refused once sells on a later try. Before, each try reused the first one's key with a new price, so it could only conflict and the position stayed unprotected. An exit that filled just before a crash is recorded as fired instead of answering for a later position | independent review | `tests/paper/test_protection_replay.py`: two new cases, both fail on the code before |
| A stop, target or trailing exit set at an exact price is no longer refused because a saved exit profile with a percentage applies to the chain. The same refusal was silent for an alert that arms an exit: the alert fired and nothing was armed | independent review | `tests/api/test_protection_api.py`: `test_a_saved_profile_never_refuses_the_threshold_a_person_named`, three cases that fail on the code before |
| Live orders, still off in every build, are stricter: one confirmation sends one order, a fill never goes below the minimum shown, a reused key for another trade conflicts, only a person may set or cancel a live exit or edit a profile that one uses, an alert never arms a live exit, a trade in motion is not mistaken for a ledger drift, Exits counts real-money exits apart from paper, and the exits list on Strategies names each exit's account | independent review | `tests/api/test_live_execution.py`, `test_protection_api.py`, `test_metadata_alerts.py`, `test_onchain_reconcile.py` |
| The optional Rust node uses `serde_json` 1.0.157, which closes three advisories in the release before it | RUSTSEC-2026-0649, -0650, -0659 | `cargo test --workspace --locked`: 61 test binaries passed |
| A stop or target belongs to the account it was armed on. Before, a live run would have evaluated a stop armed on paper against the live position and sold it, and a live position could not be protected at all; live execution is off in every build, so no order was affected | #923 | `tests/engine/test_protection.py`, `tests/api/test_protection_api.py`, `tests/api/test_migrations.py` |
| The web app has the live screens, unused while live execution is off: a ticket that shows the quote, the least you receive and the fees before a hold, a Live view of Portfolio and Home that never mixes with paper, and the signer's public state in Settings. An order whose answer is lost is looked up, never offered again | #897 | `apps/web/e2e/live-book.spec.ts` |
| Paper orders run through the same execution pipeline as live orders, and both books are written by one function. Routes, answers and reason codes are unchanged | #889 | 419 tests that book rows were recorded before and after: 4,830 ledger, fill and order rows identical; `tests/e2e_live/test_paper_parity.py` compares paper and live on six scenarios |
| Live execution has a composition at start-up, still off: one pipeline with the signer process, the durable outbox, the spend limits, the kill switch and the live book, built only when every precondition holds and otherwise named in the live readiness report. A person confirms the quote they saw, an agent key is refused, and a stop is signed only inside the scope set on the host | #896 | `tests/api/test_live_execution.py`: 22 passed with a real key behind a real signer socket; one test proves the shipped build composes nothing |
| A stop whose token has no price is still signed inside its scope, and a receipt that shows a loss outside the trade is not booked as a clean fill | #923 | `tests/executor/test_solana_live_path.py`: 5 new cases |
| A live Solana order can now be built, bound, simulated, signed, sent and booked by the one pipeline, against real Jupiter bytes instead of a test envelope: the amount, floor and accounts are read from the message to be signed, a simulation of the wallet decides what may move, a claim keeps its signature and expiry height, and the booked numbers come from the receipt. Live execution stays off | #894 | `tests/executor/test_solana_live_path.py`: 36 passed against a chain in memory that checks the signature; read-only mainnet run: a sell and a buy built, bound and simulated, a frozen account refused |
| `ezchain-vault serve` starts the signer process over the encrypted vault; before, no command could, so an imported key could never sign. The import help names the formats the tool accepts | #895 | `tests/executor/test_vault_serve.py`: 6 passed with a real process, socket and stop signal |
| A stop, a strategy run, a strategy delete, a backtest or an on-chain check that waits for the database's write lock no longer stops the API answering: their writes run on a worker with the same checks, order and transactions as before | #915 | `tests/engine/test_event_loop.py` 3 passed and 3 failed on the previous code; with the write lock held 4 s against a running API, the longest `/healthz` silence fell from 4.1 s to 0.05 s |
| Approving an agent's order works again when a PIN is set: the web app asks for the PIN and passes it to the API. Before, the web proxy dropped it, so every approval was refused | #604 (follow-up) | `apps/web/e2e/agent-page.spec.ts`, `proxy.spec.ts`: 13 passed |
| Home and Markets answer at once: the market list is served from the last scan with its own observation time (at most five minutes old, marked stale past one) while one shared scan refreshes it, trend lines load as their rows come into view, and Home's account figures no longer wait for markets; the default read budget is 600 a minute, so moving through pages no longer reaches it; `/settings/chains`, `/settings/integrations`, `/settings/developer`, `/settings/operations` and `/settings/workspace` open their pages instead of a 404 | — | `tests/api/test_market_browse.py` 10 passed; live-data run on a loaded machine: Markets complete in 0.23 s and Home in 0.47 s (was over 50 s and 7 s), ten page views with no refused read, five addresses 200 |
| The Linux AppImage carries its own FUSE library, so it starts by a double click on systems without FUSE 2 and stops completely when it is quit; the launch check waits for the whole connection screen instead of its title | #916 | `apps/desktop/e2e/launch-check.mjs`: 10 of 10 launches through FUSE reached the connection screen and none left a process (`docs/evidence/desktop/linux-package.md`) |
| The Trade screen reads the served token metadata: the activity strip switches 5m/1h/6h/24h and shows transactions, volume, makers and BSR with a source and age (or an em dash and the reason), the Market card carries cap, FDV, liquidity, LP, holders, top 10, dev holdings and pair age, the Safety card is the served checks with a Clear/Risk/Unknown verdict rather than a score, the dock reads positions, open orders and fills, and the phone keys switch Buy/Sell | #512 | `e2e/trade-port.spec.ts` 3 passed; lint 0 errors; `tsc --noEmit` clean; production build ok; `node tools/check-contrast.mjs` ok |
| The exit-profile model carries partial take-profit targets, the auto-profile tags it matches, a move-stop-to-entry flag and a where-used count; the API serves the built-in smart table (Fast meme, Majors swing, Stablecoin, Standard) and resolves the effective profile with the person's choice first, profiles can be patched and deleted through authenticated routes, and the Trade exits panel starts with the picker | #357 | `tests/core/test_protection_profile.py` 74 passed; `tests/api/test_protection_api.py` + `test_auth.py` 49 passed; `e2e/protection.spec.ts` 4 passed; lint 0 errors (2 pre-existing warnings); `tsc --noEmit` clean; production build ok; `mypy --strict` on the touched files clean |
| An agent's exit-profile request is a draft with one recorded decision: Ask holds it as an approval card, Auto saves it only under the exit-profile policy, Read only refuses it, and only the person can approve or reject it - which creates the profile. Nothing arms from a draft | #358 | `tests/api/test_profile_drafts_api.py` 8 passed; `tests/mcp/test_protection_draft_tool.py` 3 passed; `tests/api/test_auth.py` passed |
| The Exits screen is the board's two tabs: Profiles carries the smart mapping from auto profile to exit profile (with the one policy switch) and the profile table with stop, targets and shares, trailing, stop-to-entry and where used; New profile carries the editor with the held save and the agent hint. An agent's draft appears as an approval card with every value and is saved only when a person approves it, and the Trade exits save is now a held key | #515 | `e2e/exits.spec.ts` and `e2e/protection.spec.ts` (queued); lint 0 errors; `tsc --noEmit` clean |
| The trade ticket and the web README name only the brand's Geist and Geist Mono stacks; no superseded font family remains in the app, and a token test keeps it that way | #589 | `packages/ui` token test 6 passed; `ticket` + `brand-shell` + `redirects` Playwright 20 passed / 9 skipped; web build, lint and tsc green |
| Two follow-ups from the strategy-arming review: the open-positions count replays only the run's own ledger book, so a paper lot can no longer count as a live position (or the reverse), and a test pins that an agent key may pause a strategy - the risk-reducing halt named in AGENT-INTEGRATION - while resume stays the person's | #786 | `tests/engine/test_strategy_arming_gate.py::test_open_positions_reads_only_the_runs_book` fails before (live read counted the paper lot) and passes after; `tests/api/test_strategy_arming.py::test_an_agent_may_pause_but_not_resume` passes; the arming gate, arming API, performance, MCP read and profile suites 71 passed; `tools/check_contracts.py` ok at 0.20.2 |
| A money-path PR merges with the owner's approval plus one declared independent machine review on the exact head commit, written by a model other than the author; the owner's delegated approval counts as the human approver, the machine review counts only on a money-path diff and never as the only approval, and an owner-only change (this gate, the decision record, the live spend defaults, the shipped line) merges only on 0xJ1nn's own approval | #527 (ADR-0061) | `tests/ops/test_reviews.py` 60 passed: machine-review accept and every refusal (alone, stale sha, same model, missing author line, open findings, non-maintainer, non-money diff), train checks including a part that flips the shipped line, owner-only guard (the owner's own approval merges; a delegated or another login's does not); `node tools/check-links.mjs`, `node tools/check-secrets.mjs` |
| The host-only `ezchain-vault` CLI (import with no-echo stdin, unlock, lock, status, session-scope set/revoke) and a vault daemon that starts locked, authorises only the handle an unlock authenticated, auto-locks when idle (`EZCHAIN_VAULT_IDLE_MINUTES`, default 30), slows repeated wrong passphrases, holds unattended orders to the wallet's session scope and writes public-field audit lines. The API's secret cannot unlock it or change a scope | #895 (ADR-0055) | `tests/executor/test_vault_cli.py`, `tests/executor/test_vault_custody.py` and `tests/api/test_vault_daemon_client.py`: 125 passed |
| The native bridge build has a Windows path in the same script: under Git Bash it uses the venv's `Scripts` interpreter, installs the cdylib `ezchain_bridge.dll` as `ezchain_bridge.pyd`, and `build-desktop.sh` finds PyInstaller and the frozen `ezchain-api.exe` there; the macOS and Linux names are unchanged | #485 | `tests/install/test_install.py -k bridge` 2 passed; `bash -n` on both scripts; the Windows branch was driven on this host by a stand-in `uname` (it selects `Scripts` and refuses a missing venv). No Windows build ran |
| The cross-process file locks of the local vault and the strategy outbox come from one `ezchain_core.filelock` helper, and the agent trace log keeps its own (the runtime imports no platform package); on Windows both use `msvcrt` instead of importing `fcntl`, which does not exist there, and write nothing into the file to lock it; an owner-only file is refused on Windows rather than written with a mode Windows ignores | #485 | `tests/core/test_filelock.py` and `tests/core/test_owner_only.py` 5 passed; `tests/executor/test_vault_local.py` + `test_vault_encryption.py` 82 passed; `tests/agent_runtime/test_trace_append_only.py` + `test_trace_store.py` 17 passed; `tests/executor/test_outbox_restart.py` + `test_transaction_binding.py` 63 passed |
| A manually started `desktop-windows` workflow (read-only permissions, SHA-pinned actions) builds the bridge, freezes the sidecar, smoke-tests its bridge import and builds the unsigned NSIS/zip installer on `windows-latest`; it has never run, so no Windows support is claimed | #485 | Workflow YAML parsed (one `workflow_dispatch` trigger, `contents: read`, `windows-latest`, four pinned actions); not run on GitHub Actions, so its first run is still to be seen |
| The gate imports the repository's own `tools` package through pytest's `pythonpath`, so the local test bench suite loads in a clean shell; before, it loaded only when the caller had exported `PYTHONPATH` | #471 | `.venv/bin/pytest -q tests/e2e_live` in a clean shell: import error before, 58 passed and 26 skipped after |
| The web setup script looks for `tsc` and Playwright in `apps/web`, where pnpm links them, so a clean clone no longer ends its install with a false "missing tsc" error | #471 | `bash tools/setup-web.sh` on a clean Linux checkout: exit 1 before, exit 0 after |
| The docs name only the global level of the operator switch that callers can actually set: the `strategy` scope was removed from the API's type and response schema, and RUNBOOK (its scope table and the `scopes` sentence), SECURITY, LIVE-EXECUTION, API and the ADR-0034 entry no longer promise the strategy level, chain scopes or wallet scopes | #590 | `node tools/check-links.mjs`, `node tools/check-secrets.mjs` and `tools/check-docs.py` ok; `python tools/gen-api-doc.py` reports the route index up to date; `pytest tests/api/test_kill_switch.py -q` 9 passed |
| A `ci` workflow can run the local gate (`bash tools/ci.sh`) on GitHub Actions when started by hand, with read-only permissions and SHA-pinned actions; the job installs the audit tool at the version pinned in `tools/setup-python.sh`, and the Python audit reads the hashed locks as written instead of resolving them, so the gate gets both live advisory verdicts on a Linux runner; it gets automatic triggers once Actions can start on this account | #906 | Workflow YAML parsed; `bash tools/setup-python.sh --help`; `pip-audit` 2.10.1 audited the three locks (51, 37 and 9 pins, no advisory); `tests/install/test_dependency_pins.py` 36 passed, 1 skipped; not yet run on GitHub Actions (the account's Actions are locked), so the first green run is still to be seen |
| Repository setup: a Dependabot config (weekly GitHub Actions updates; security updates only, grouped, for pip, npm, Cargo and Docker), an issue-chooser link that sends vulnerability reports to private reporting, and README badges for the licence, alpha status and security policy | #907 | `dependabot.yml` and the issue config parsed; `node tools/check-links.mjs`, `node tools/check-secrets.mjs` and `tools/check-docs.py` passed |
| The agent orb lives in `@ezchain/ui`: the board's twelve frames in both skins in the board's own palette (sky/violet/pink agent tokens and the board's approval/budget ambers, kept at their dark values in light), the panel's streaming and blocked states mapped to the drawn speaking and kill frames instead of a thirteenth, the board's voice bars on listening/speaking, reduced motion that stops the loops but keeps the state, and a fourteen-state gallery | #507 | `packages/ui` orb node tests 5 passed; lint, tsc and production build ok; `e2e/orb.spec.ts` reduced-motion passed, the other two timed out at 240 s under machine load (train reruns) |
| The market table, its 7-day sparkline and the home movers are shared UI components: a generic column-driven table shell (sticky scoped headers, sort buttons, a focusable scroll region, the starred-only note) fed by the app adapter's typed row contexts, so the board's section column sets from #850 (launches, trending, watchlist) render through the one shared table; source and age on every value, and an em dash with its reason for every unknown | #504 | `e2e/markets.spec.ts` + `e2e/shared-ui-market.spec.ts` + `e2e/shared-ui-market-aa.spec.ts`: 14 passed (AA in both skins with measured board floors); `packages/ui` token test 6 passed; eslint on changed files, `tsc --noEmit` and the production build clean; same-list (Launches) board-vs-build crops in `sbs-832-v2` |
| The quick-trade bar and its pre-trade cost sheet are shared UI components in the board ticket's control order (side, amount, Quick buy presets, quote rows, confirm): browser-local presets, an explicit preview, the browser idempotency key, every submit/reject/error state, and a typed cost view where an unreported value is an em dash with its reason | #505 | `e2e/quick-trade.spec.ts` 5 passed (unchanged) + `e2e/shared-ui-trade-aa.spec.ts` 1 passed (AA in both skins for bar, cost sheet and paper ticket); `packages/ui` token test 6 passed; eslint on changed files, `tsc --noEmit` and the production build clean; board-vs-build ticket crops in `sbs-834-v2` |
| The web app's manifest declares `next` 15.5.29, the release the root override already installs, so the three Next.js advisories Dependabot reported against the manifest (GHSA-pc58-hwjq-p385, GHSA-f3mh-rxg3-f5g2, GHSA-7qx7-33qx-rqx2) close; the lockfile is unchanged | #911, #908 | `pnpm install --frozen-lockfile` ok with the lock unchanged, installed next 15.5.29; `tools/check_pins.py --fast` ok |
| The Solana decoder reads versioned (v0) messages with address lookup tables: the tables are resolved from caller-supplied contents (no I/O in the decoder), and structural binding refuses a second required signer, a fee payer that is not the approved wallet, or a program outside the configured allow-list, including programs reached through a table | #886 (ADR-0060 §2) | `tests/adapters/test_solana_v0.py` 14 passed / 1 skipped (the real-fixture test skips with a reason until one is recorded), `tests/adapters` 664 passed / 4 skipped |
| A confirmed Solana transaction becomes a Fill from its own balance deltas: the wallet owner's raw integer token amounts (never the float UI amount), native SOL from lamports plus fee and ATA rent, and a typed refusal when a field is missing (unknown, never zero) or the receipt exceeds the approval. The Fill is the traded asset on both sides -- quantity is the output for a buy and the input for a sell, notional is the trade's USD value, price is USD per traded unit -- a native-SOL input excludes the network fee and ATA rent, the fee is priced at the caller's SOL price on both sides, and a receipt whose fee payer is not the wallet is refused | #887 (ADR-0060 §5) | `tests/adapters/test_solana_receipt.py` 19 passed |
| A simulated swap's effect on the wallet is bound to the approval before signing: the input token decreases by at most the approved amount, the output rises by at least `min_out`, no other wallet-owned account decreases, and SOL falls by at most fee + the priority-fee cap + ATA rent; a float, a missing amount or a wrong-direction move refuses (never zero). A native-SOL input is the swap amount alone (the fee, priority fee and ATA rent are excluded), the priority fee is an explicit input so a positive SOL output cannot hide it, and a native-SOL output adds both fees back to the proceeds | #892 (ADR-0060 §2) | `tests/adapters/test_solana_effect.py` 18 passed |
| A Solana broadcaster re-sends the same signed bytes every 2 s and never re-signs, and the outbox settles a claim as failed when its recorded blockhash expiry height has passed at finalized with no chain status (the one case where no answer is proof); every other unknown stays pending and quarantined | #893 (ADR-0060 §3-4) | `tests/adapters/test_solana_resend.py` 9 passed; `tests/executor/test_outbox_expiry.py` 8 passed; executor + reconcile regressions 37 passed |
| The live book gets its own writer: a receipt-derived Fill is booked as sealed ledger rows with `book=live`, in one transaction with its position legs, idempotent on the broadcast claim id, and with its own genesis journal. A paper read never sees a live row; a sell must carry its cost basis, and the claim check runs under the seal lock (ADR-0056) | #888 (ADR-0060 §6) | `tests/api/test_live_book.py` 8 passed (sell without a cost basis refused, sell booked at its basis, claim check before the append under the seal lock); `tests/e2e_live/test_paper_parity.py::test_paper_and_live_numbers_never_mix` un-skipped and passing; 8 passed, 2 skipped |
| The lockfile's node-semver pins are lifted to their patched releases (5.7.3, 6.3.2, 7.8.6) so no dependency sits in GHSA-rfgr-cjwv-66j6, the range-parsing denial of service | #883 | `tools/audit_pins.py --node` reports no unallowlisted advisory for pnpm-lock.yaml; the advisory audit is a blocking step of the release gate |
| Brand completion: app styles read the one palette by token - no stylesheet keeps a second copy of a brand colour and no app CSS sets its own theme - so light and dark come only from the token sheet | #344 | `packages/ui` `web-colour` audit 2 passed (2 failed on main); ticket + risk-alerts + position-tile + quick-trade + brand-shell + redirects Playwright 29 passed / 9 skipped; `ticket.spec.ts:48` is a pre-existing webfont-timing wrap assertion, reported in the PR |
| The real-mode readiness rollup records every checklist item as proven by a committed artifact or owned by an open task, and names the three gates that keep live off | #472 | `docs/PRODUCTION-READINESS.md` measured at `579f902f` on 2026-12-15; cited tests 575 passed, 2 skipped in one pytest call |
| A capped live pilot is defined with hard caps, staged scope, abort conditions, required evidence and an explicit owner activation gate; nothing in the release enables it | #474 | `docs/CANARY.md`; `node tools/check-links.mjs` |
| Fixture data sits behind an explicit build-time boundary: `EZCHAIN_WEB_MODE=fixture` is refused unless the web bundle was built with `EZCHAIN_WEB_FIXTURES=1`, so a live build has no runtime switch that selects sample data. One mode selector (`resolveWebMode`) is shared by the API client, the runtime helpers and the paper client, the e2e gate builds with the flag, and every fixture-rendered number now carries `data-mode=fixture` beside its fixture origin | #593 | `apps/web/e2e/fixture-boundary.spec.ts` (boundary matrix plus the compiled gate build) and `apps/web/e2e/fixture-origin.spec.ts` (mode on every number) passed; `tools/ci.sh` builds the web app with the boundary for the browser suite |
| Sourced numbers in the web app go through one shared provenance badge: it prints the mode, source and observation age, keeps an unknown age unknown with its taxonomy reason instead of an em dash presented as an age, and never turns an unknown mark into zero; the positions views, markets table, launches, signals, ticket, cost sheet, quick-trade bar, token chart, data-mode banner and the brand value cells all use it | #469 | `apps/web/e2e/provenance.spec.ts` (route sweep over 27 routes, per-row coverage, unknown mark), `positions.spec.ts`, `launches.spec.ts`, `markets.spec.ts`, `signals.spec.ts`, `cost-sheet.spec.ts`, `quick-trade.spec.ts`, `brand-shell.spec.ts`, `redirects.spec.ts`, `fixture-origin.spec.ts`, `watchlist.spec.ts` passed |
| The plugin host returns within its limit even when a plugin leaves a detached child holding the output pipe: the reader polls the pipe and can be stopped, so a 1.5 s limit returns in about 2 s instead of waiting for the pipe to close | #874 | `tests/sdk/test_sdk_plugin_host.py` 16 passed on the fixed host; the new timeout test fails on the old host (9.5 s against a 1.5 s limit) and passes in 1.8 s on the fixed one |
| A quote's price impact is converted to basis points by the one exact helper instead of a bare multiplication under the ambient decimal context, so a ratio a lead digit above the slippage ceiling can no longer round back onto it and be accepted | #463 | `tests/api/test_quotes.py` (the same impact gives 500.00000000000000000000000000040000 bps at precision 7, 28 and 60, where the old multiply gave 500.0000 and 500.0000000000000000000000000) and `tests/api/test_markets_router.py`; 24 passed |
| Home's summary row now carries the API's 24h portfolio change - the book's latest equity against its last observed value at or before 24h ago, unknown when there is no baseline or a mark - and Allocation repeats its stacked bar as the board's list, with each segment's value and server share and a dashed row for an unpriced holding that is counted but never added to a total | #351 | `tests/api/test_performance_series.py` 8 passed; `tests/api/test_account_read.py` + `tests/api/test_strategy_performance.py` 38 passed; `tests/contract/test_contract_snapshots.py` 6 passed; `e2e/dashboard.spec.ts` 26 passed, 5 skipped (live-only) |
| Automate is one board-shaped surface: the strategies table carries type, market, status, P&L, trades and last action with an em dash for what the API does not return, backtests use the board's columns, and the alerts tab has a plain-language rule editor over the alert API that says "Saved · not evaluated yet" instead of implying a fired alert; a new strategy is created paused until it is armed | #516 | `e2e/automate.spec.ts` 3 passed on the merged head; tsc and eslint clean; sbs-845-v2 board/build element captures at 1440 and 390, light and dark, computed styles matching the board except the font-family naming line |
| The performance page ports the board's performance frame: the equity card carries the 1M/3M/1Y/All range segment and four stat cards (Return · range, Max drawdown, Best trade, Worst trade) that print "insufficient data" instead of a number the ledger cannot define, over a chain filter and per-strategy rows from each strategy's own fills | #697 | `tests/property/test_performance_stats_properties.py` 24 passed; `e2e/performance.spec.ts` passed |
| The alerts page ports the board's Automate → Alerts frame: a sentence builder (asset, field, direction, amount, window) over the alert-rule API, create/edit/delete, an On/Paused toggle, and each rule's in-app delivery state with its reason code in the row's mono status line | #698 | `e2e/alert-rules.spec.ts` 5 passed; `e2e/risk-alerts.spec.ts` passed |
| New strategy offers the board's six types (Chart rules, ML model, AI agent, Code, Copy, DCA) first, as icon-free tiles with the title and one-line description at the bottom in the board's 480px sheet, and the first-use consent is the board's amber sentence-only box with the hold key separate underneath, held and recorded with its version and time before anything is created | #362 | `e2e/strategies.spec.ts` 8 passed; tsc and eslint clean; sbs-824-v3 whole-sheet captures next to the board sheet |
| Launches lives in the `/markets?tab=launches` tab (frame 10): the discovery new-pairs feed with board filter chips, saved preset cards with held save and delete, compact money, chain marks, bonding progress and the Migrated badge where the source provides them, checks counted with unknown as unknown, and an em dash wherever the source did not answer | #699 | `e2e/launches.spec.ts` 9 passed (incl. the tab, CHAIN_NOT_FOUND and no-live-claim pins); lint 0 errors; `tsc --noEmit` clean; production build ok; side-by-side `runs/wave7/sbs-840-v2/` |
| The token detail page shows frame 7's safety strip, Informatics card and Safety card from the token endpoint's evidence and the metadata read: mint and freeze authority, LP, taxes, top-10 share, dev holding, bundlers, snipers, insiders and socials, market, volume, txns, holders and pair age, each formatted as the board formats it with its source and age, and every check the source did not answer as an em dash counted unknown, never a pass | #694 | `e2e/token.spec.ts` 12 passed; lint 0 errors; `tsc --noEmit` clean; production build ok; side-by-side `runs/wave7/sbs-839-v2/` |
| One disclaimer source: `DISCLAIMER.md` is canonical, `tools/build-disclaimer.mjs` generates the app's notices, and the Risk, first-run, strategy and Bypass dialogs render the board's sentences verbatim; the maintainer/lawyer review marker stays in the document and is never shown to a user, and the strategy consent is recorded with its version and time before its dialog closes | #363 | `docs-check: ok`; generator `--check` ok; `e2e/disclaimer.spec.ts` 3 passed; tsc and eslint clean; sbs-810-v2 board/build dialog captures, light and dark |
| A board-vs-build parity gate pairs each ported route with its brand board screen, captures both at 1440×900 and 390×844 in both skins, and asserts shell landmarks, mode and kill controls, the fixture label, scoped table headers, self-hosted fonts, an axe scan and a rendered contrast scan; the 18 sub-AA pairs it finds are recorded with reasons pending an owner decision | #520 | `pnpm exec playwright test --config playwright.parity.config.ts` (queued): 61 passed, 0 failed; captures in `sbs-520` |
| Public copy states paper and live as two first-class modes with the owner's gate (a signed gate record, then switching live on) across the README, the API/SDK/self-hosting/security docs, the MCP and integration packs and the web surfaces; no page claims live is built or enabled | #588 | `docs-check: ok`; links ok; secrets ok; web lint/typecheck ok; build + 13 focused Playwright specs 125 passed, 9 skipped |
| A position tile or a realized token row opens the board's P&L share card - 340 px, PAPER printed, the server's P&L and no address, balance or wallet label - and copies it as a PNG image | #366 | `e2e/pnl-card.spec.ts` (counts in the PR) |
| Both impact ceilings in the risk gate compare the exact magnitude of the ratio - basis points for `max_slippage_bps`, the ratio for `max_price_impact_pct` - so a narrow ambient precision can no longer round an impact onto a limit it exceeds; the conversion is `ratio_to_bps` and the magnitude is the new exact helper, never a bare `abs` or multiply | #463 | `tests/paper/test_risk.py::test_the_impact_ceiling_is_measured_in_the_same_units_at_any_precision` fails before (impact a last digit above 0.05 accepted at precision 7) and passes after; `tests/paper/test_risk.py` + `tests/core` + `tests/property/test_ledger_properties.py` 259 passed; `tests/api/test_execution_mode.py` + `tests/api/test_quotes.py` + `tests/paper/test_cost_preview.py` + `tests/api/test_markets_router.py` 58 passed |
| Test change only (no product fix): the plugin timeout test checks that the plugin's child process is dead instead of racing a 0.4 s timer, so a busy machine cannot fail it | #873 | `tests/sdk/test_sdk_plugin_host.py` passes; the test fails when only the parent process is killed |
| The ticket previews the server's choice warnings above the hold and the approval card shows the same reason-coded rows apart from the agent's words; passing either is the one 650 ms hold, and a warning never widens the order | #609 | `e2e/ticket-warnings.spec.ts` 1 passed; `e2e/a11y-hold.spec.ts` 3 passed; lint, tsc and production build ok |
| The trade chart is a shared UI component with typed props: injected candle shape, exit lines and price formatter, the board's symbol/interval and O/H/L/C + EMA read-out, level pills with grips and a last-price tag, a text summary and a collapsible captioned table of the bars so the drawing is never the only way to its numbers | #506 | `e2e/shared-ui-chart.spec.ts` 3 passed (second renderer, trade-screen pills/grips, AA in both skins on gallery and trade charts); `packages/ui` token test 6 passed; eslint on changed files, `tsc --noEmit` and the production build clean; board-vs-build element crops in `sbs-833-v2` |
| The position tile, its eleven-state view model and the badge and live-dot primitives are shared UI components with typed props: the tile computes nothing, and an unknown mark stays an em dash with its source and age, never a zero | #503 | `e2e/position-tile.spec.ts` + `e2e/shared-ui-tile.spec.ts` + `e2e/brand-shell.spec.ts` + `e2e/redirects.spec.ts` (focused, queued); lint, `tsc --noEmit` and the production build clean |
| Test change only (no product fix): the plugin timeout test checks that the plugin's child process is dead instead of racing a 0.4 s timer, so a busy machine cannot fail it | #873 | `tests/sdk/test_sdk_plugin_host.py` passes; the test fails when only the parent process is killed |
| The release gate runs the real paper-trade browser flow against a disposable PAPER stack it starts and stops itself (embedded SQLite, live web mode, production build) and fails when a buy cannot preview, fill, appear as a position or reconcile | #487 | `bash tools/paper-trade-check.sh` (queued): 4 passed in 19.3 s, PASS (`docs/evidence/release-gate/paper-trade.md`) |
| A filled paper order records the amount that executed, so a sell whose proceeds differ from the requested USD (the venue's price, clamping to the held position, or rounding to the money quantum) reconciles with its fill; the requested amount stays in the order's policy evidence and unfilled orders keep it | #860 | `tests/paper/test_reconciliation.py` 8 new cases (partial sell, clamped oversell, full exit, rounding sizes) failed before, pass after; focused queued batches 73 passed and 60 passed |
| Test change only (no product fix): every hold and double-tap spec drives its press on Playwright's page clock through one helper, so machine load cannot stretch a short press past the hold time, shrink a full hold or let the 2 s second tap lapse; two blocked-page guards (pointer and Space) send a real short press whose release the page sees only after the hold time, and count only a press the browser measured as short; the confirm component is unchanged | #867 | On a loaded Mac the earlier guards failed because the recorded presses really lasted over 650 ms (train #869 traces); the confirm, approval, ticket, token and candles specs run once on the train |
| The Trade screen reads the served token metadata: an activity strip with 5m/1h/6h/24h windows, each showing its own change and, for the chosen window, txns with a buy/sell split, volume, makers and BSR; Market and Safety cards with source and age on every value and unknown checks as unknown, never a pass; Launches and Trending gain the board's metadata columns behind Customize | #350 | `e2e/metadata-columns.spec.ts` + `e2e/markets.spec.ts` + `e2e/launches.spec.ts` + `e2e/a11y-tables.spec.ts` 33 passed; `tsc --noEmit` clean; eslint 0 errors (2 pre-existing warnings) |
| The Watchlist is a real board table: every metadata field sits behind Customize, any column sorts, filter chips are enforced, and each row opens an alert (through the token alert API) and Trade | #361 | `e2e/watchlist.spec.ts` + `e2e/watchlist-surfaces.spec.ts` + `e2e/watchlist-controls.spec.ts` 29 passed, 9 skipped; `tsc --noEmit` clean; eslint 0 errors (2 pre-existing warnings) |
| Watchlist field, sort and filter choices persist per section, and a new Settings → Display lists every section's shown fields with a reset per section and a reset for all | #511 | `e2e/display-settings.spec.ts` 2 passed + `e2e/watchlist-aa.spec.ts` 2 passed; `tsc --noEmit` clean; eslint 0 errors; production build ok |
| Watchlist alerts save under the field names the server serves, its search and Customize sit in the page header, and its filter chips print values as their columns do | #361 | `e2e/watchlist-controls.spec.ts` + `e2e/watchlist.spec.ts` 19 passed (the served-names contract test rerun alone after a parser fix); `tsc --noEmit` clean; eslint 0 errors; production build ok |
| Customize now reads one field registry across Holdings, position tiles, Launches, Trending, the Trade activity strip and the Watchlist, and Settings → Display lists every section | #353 | `e2e/customize-sections.spec.ts` 3 passed on main's board tile (its market cells carry source and age as their title and the liquidity change as their sub); `tsc --noEmit` clean; eslint 0 errors; production build ok |
| Watchlist alerts map each column to its one served field (the rule's window stays beside the name, never inside it), the table carries no title bar, footnote or summary row and opens with Asset, its Liquidity cell prints the change with its arrow, and its Liquidity chip drops a trailing ".0" | #361 | `e2e/watchlist-controls.spec.ts` + `e2e/watchlist.spec.ts` + `e2e/five-routes.spec.ts` 21 passed, 3 failed on load timeouts under contention (unrelated cases, for the train to rerun); `tsc --noEmit` clean; eslint 0 errors; production build ok |
| The trade ticket and the web README name only the brand's Geist and Geist Mono stacks; no superseded font family remains in the app, and a token test keeps it that way | #589 | `packages/ui` token test 6 passed; `ticket` + `brand-shell` + `redirects` Playwright 20 passed / 9 skipped; web build, lint and tsc green |
| The approval card lives in `@ezchain/ui`: all eight states from the server's state, server facts, reason codes and the expiry kept visibly apart from the agent's labelled words, a reject reason, a visible focus ring and a live announcement; the app injects its one ConfirmButton so the 650 ms hold and the Confirm-with setting are unchanged, and the card has no field that could widen the stored order | #508 | `e2e/a11y-hold.spec.ts` 7 passed; `e2e/confirm-with.spec.ts` 19 passed, 1 failed on the 2 s double-tap arm window under load and passed on rerun; lint, tsc and production build ok |
| The Donate popover reads one funding config that the README, `docs/FUNDING.md` and `.github/FUNDING.yml` share; an empty entry shows "Not set yet" with copy and QR disabled, and nothing invents an address | #347 | `apps/web/e2e/funding.nodetest.ts` 6 passed; web build, lint, tsc and `e2e/brand-shell.spec.ts` + `e2e/redirects.spec.ts` green |
| The clean-container install is proven end to end: a fresh host reaches `/readyz` at the Alembic head in PAPER, a non-loopback gateway start without TLS and a token is refused, a same-tag rerun keeps the secrets, and an upgrade keeps the secrets and the data. The worktree release archive no longer carries macOS AppleDouble members, the web image excludes the live Playwright config, and the web healthcheck polls the static liveness route instead of rendering the dashboard | #497 | `tests/install/test_container_install.sh` passed in a privileged Docker-in-Docker container; `tests/install/test_install.py` 24 passed; `docs/evidence/install/clean-container-install.md` |
| A strategy is persisted paused and schedules orders only after a person arms the exact version (parameter hash and template version) with its limits - notional cap, maximum positions, daily loss limit and approval mode - and links a backtest and a completed paper-forward window; an edit makes the arming stale, an exit is never blocked, and an agent key can neither arm, resume nor disarm; a forced manual run still passes the same limits, and confirm mode is refused with a reason code | #479 | `tests/api/test_strategy_arming.py` + `tests/engine/test_strategy_arming_gate.py` + the migration pins 80 passed, 3 skipped; contract gate at API 0.18.0 |
| Agent permission modes gain Bypass, and an optional hashed PIN gates approving a held order, turning Bypass on and preparing or submitting a live order; a person sets, replaces (proving the current one) and clears the PIN, failed attempts have their own budget, it is stored as a salted scrypt hash, and it is never returned or logged | #604 | `tests/api/test_agent_permissions.py`, `tests/api/test_live_orders.py`, `tests/api/test_approvals_api.py`, `tests/api/test_auth.py`, `tests/api/test_paper_orders.py`, `tests/test_reason_codes.py` and `tests/api/test_migrations.py` (focused, queued): 129 passed |
| The eight choice limits owner decision 3 names each have a reason code and a check: concentration, single-asset share, priority fee, honeypot/rug signals, new or illiquid tokens, high-risk tags, missing stops and unusual hours; a person is warned and may pass with the normal hold while an agent is refused, and each threshold stays off until a deployment sets it | #603 | `tests/e2e_live/test_warnings.py`, `tests/test_reason_codes.py` and `tests/core/test_risk_safety.py` (focused, queued): 43 passed, 1 skipped |
| A limit buy or sell rests open until the market crosses its price, then fills through the one write path at the limit or better; a resting order can be cancelled, a clamped reduce-only exit is recorded as partially filled, a fill attempt that no longer has a position is rejected, and a crossed reduce-only exit is never blocked by a choice check | #702 | `tests/paper/test_limit_orders.py` 8 passed; `tests/api/test_limit_orders_api.py` 2 passed; `tests/contract/test_contract_snapshots.py` 6 passed |
| An order submit claims its idempotency key as a pending order before the venue read, answers within the configured budget or returns 202 with the pending id and a reason-coded timeout while the server finishes it and the client polls, and a retry with the same key resumes that order instead of submitting twice | #701 | `tests/api/test_order_budget_api.py` 3 passed; `tests/paper/test_idempotency_reuse.py` 1 passed; `tests/contract/test_contract_snapshots.py` 6 passed |
| A buy can be sized by a fixed USD amount, a share of equity or a risk budget against the stop, validated on the server, and the policy preview returns the computed size with the reason codes it would raise without placing anything | #700 | `tests/core/test_sizing_modes.py` 7 passed; `tests/api/test_sizing_modes_api.py` 6 passed; `tests/api/test_trade_policy.py` 27 passed |
| A buy can set a stop loss, a take-profit ladder of up to three targets and a trailing stop in one flow; the arms are stored with the fill, linked to the entry order and the position, and fire as reduce-only exits | #693 | `tests/paper/test_protection_at_entry.py` and `tests/paper/test_protection_replay.py`: 8 passed; `tests/api/test_paper_orders.py`: 20 passed |
| Sell 25/50/75/100% and sell-initials are sized by the server from the live position, and every such sell is a reduce-only exit | #692 | `tests/paper/test_sell_percent.py` and `tests/api/test_sell_percent_api.py`: 14 passed |
| Pair a remote surface with a one-time code and a revocable device credential, scoped to read, paper trade or one approval and confined to optional strategy or order bindings; no device ever holds an admin verb | #493, #494 | `tests/api/test_device_pairing.py` + `test_device_scopes.py` 18 passed; `test_device_pairing_migration.py`; `tests/api` auth/approvals/migrations/stream + `tests/test_reason_codes.py` 160 passed |
| The trade screen's Exits header carries the board's right-aligned mono position line (side, compact size, symbol, entry), with the entry at the board's three significant digits and no currency sign, and its raw decimal kept on `data-value` for the breakeven check | #783 | `e2e/protection.spec.ts` 3 passed; the seven trade specs 67 passed / 9 skipped; `e2e/format.nodetest.ts` 2 passed; lint 0 errors (2 pre-existing warnings); `tsc --noEmit` clean; production build ok; licences ok |
| Saving exits on the Trade page stores one laddered take-profit and a trailing stop the server accepts, in a single transaction that replaces the sets that screen armed before and leaves exits armed elsewhere reported untouched; one armed exit of each kind per position is a partial unique index, so a save can never add a second stop, the set source is a schema's closed list rather than a caller-supplied string, and a save whose armed set is not the one the panel read is refused (`PROTECTION_CONFLICT`, "reopen the panel") — the engine raising a stop to entry in place is exactly such a change; an armed exit never fails an entry (a kind already armed is skipped and reported `ARM_ALREADY_ARMED` on the order), the panel is seeded from the armed exits so a reload shows the price the engine holds, and a save whose stop sits below an armed stop is refused (`ARM_BELOW_ARMED_STOP`); a trailing stop may carry an activation price below which it never triggers (`ACTIVATION_NOT_REACHED`), and fixture mode refuses the same unknown arm parameters the server refuses | #870 | `tests/api` + `tests/core` + `tests/engine` + `tests/paper` + `tests/test_reason_codes.py`: 1782 passed, 14 skipped; `e2e/trade-exits.nodetest.ts` 7 passed; `tsc --noEmit` clean; `eslint` 0 errors (6 pre-existing warnings); `mypy --strict` on touched Python clean; `ruff` clean; contract snapshots at API 0.23.0; Playwright `protection.spec.ts` not rerun on this head (shared lane held; 4 passed on the previous head) |
| An armed exit keeps its exit profile's promises: a take-profit armed from a ladder profile carries the ladder as `levels` (a single-target profile's percent is not merged beside it), a profile naming both `take_profit_pct` and a ladder is refused (`PROFILE_TAKE_PROFIT_CONFLICT`), and after the first target sells, the engine moves that profile's armed stop up to entry — persisted in the arm's own params, audit-evented (`STOP_MOVED_TO_ENTRY`), committed with the rung or the single target that promises it so a crash cannot advance the ladder and lose the move, and never down | #871 | `tests/api` + `tests/core` + `tests/engine` + `tests/paper` + `tests/test_reason_codes.py`: 1791 passed, 14 skipped; `mypy --strict` on touched Python clean; `ruff` clean; contract snapshots at API 0.23.0; Rust reason-code oracle mirrored (274 codes) — not compiled, cargo is absent |
| The clean-clone release-gate record is re-measured at `a9ee113a`: the clone checks and the stress self-test are green, the publication audit is red (33 blocking matches on 21 issues), and the paper suite and the stress harness are recorded as lead-owned at the RC | #471 | `docs/evidence/release-gate/clean-clone-gate.md`; `node tools/check-links.mjs` ok |
| The Solana `simulateTransaction` parser reads the real nested `result.value.err` (the flat shape existed only in fakes), so a devnet answer decodes to a typed simulation result instead of "no readable outcome" | #473 | `tests/adapters/test_chain_rpc_simulate.py` 22 passed; the real devnet read is recorded in `docs/evidence/testnet-rehearsal/README.md` |
| The native, remote-daemon and hosted-web topology records are re-measured at `a9ee113a`: the backup/restore rehearsal now passes at the migration head (the dropped source restores row-for-row with 13 reconciliation checks), and every unproven criterion is an explicit release block rather than a prose waiver | #500 | `docs/evidence/topologies/*.md`; `python -m tools.ops rehearse` -> `rehearse: ok - recovery 0.241s, reconciliation ok`; `tests/api` topology set 141 passed |
| The agent supervisor now draws every fixed role from one run-owned team cap, so a child stops with a typed `TEAM_*` reason when the run is spent, and records one billed identifier per role through the injected billing ledger while each child's trace names the model it is billed for | #484 | `tests/agent_runtime/test_supervisor.py` + `test_team_budget.py` + `tests/harness/test_billing_identifiers.py` + `test_provider_registry.py` 36 passed |
| An operator can now arm or release the agent control plane over `GET`/`POST /api/v1/system/agent-control`: the signal persists in `system_flags` in one atomic write so a running `ezchain-harness` session reads it before its next model turn and tool call, the arm is attributed to the operator's subject, and a scoped agent key - even an `admin` one - is refused | #483 | `tests/api/test_agent_control.py` + `tests/agent_runtime/test_control_plane.py` + `tests/api/test_auth.py` + `tests/harness/test_cli.py` 76 passed; `mypy --strict` on the touched packages clean |
| The kill-switch shortcut browser test waits for the keydown listener to re-bind after the dialog closes instead of racing the effect, so an unrelated change can no longer turn it red | #541 | `e2e/kill-switch-topbar.spec.ts --repeat-each=20 --workers=1`: 120 passed, 40 skipped, no retries |
| The web server sends a per-response nonce Content Security Policy with no inline-script allowance and no eval, Next.js stamps that nonce on the scripts it emits, and the desktop shell carries a byte-identical copy of the same policy | #489 | `e2e/csp-hydration.spec.ts` 26 routes: 26 passed, no CSP violations, every script nonce matches the header; full web e2e 337 passed (1 load flake passed alone); `tests/test_csp_policy.py` 2 passed |
| The launches feed now reads `/v1/discovery/new-pairs`: Safety is the safety source's own aggregate with its taxonomy reason and check time, LP custody is the named `lp_custody` check with its observed locked share, and the permanent Dev-history column is removed because no API field exists for it (documented in the feed's own legend as `SAFETY_NOT_IMPLEMENTED`). The markets table drops its always-unknown Safety column with the same documented gap | #591 | `apps/web/e2e/launches.spec.ts`, `apps/web/e2e/markets.spec.ts` and `apps/web/e2e/fixtures.spec.ts` (new-pair fixtures keep unknown safety unknown, never a pass) passed |
| The chat panel shows a set-up-your-model state when the model catalogue has no usable model, links to the server-side provider-key instructions, and never collects the key in the web app | #695 | `e2e/agent-model-setup.spec.ts` 3 passed (missing key, free model, unread catalogue); `brand-shell` + `redirects` passed |
| The web app wears the approved Liquid Glass brand: self-hosted Geist and Geist Mono, glass surfaces and motion, and the board's tokens in both themes | #344 | The full local gate that merged #924 |
| Market rows identify a token with its exported logo or letter disc, its chain badge and its chain chip; coin and asset-label components exported | #354 | The full local gate that merged #924 |
| The markets table follows the board's row: the chain stays in the asset subtitle (no separate Chain column) and a 7-day spark column reads closed daily candles, printing an em dash when a token has no series | #354 | `e2e/markets.spec.ts`, `e2e/chain-identity.spec.ts` and `e2e/a11y-tables.spec.ts` passed; production side-by-side captured |
| A separate dev-ops MCP surface (`--surface devops`) launches the local interface and declares no order, ledger or strategy tool; it serves no API resource either, so the ledger, account and positions are unreachable from it, and a devops server without a launcher refuses to start; the trading surface never lists it, so the two agents never share a tool set or a process | #481 | `tests/mcp/test_devops_surface.py` 11 passed; `tests/mcp` 281 passed |
| The desktop app checks the project's GitHub Releases for a newer build, verifies its sha512 before offering install, refuses a tampered package, and installs only after the operator confirms; the rollback path is documented | #486 | `apps/desktop/installer/updater.test.cjs` 4 passed (version, tamper, state machine, first-party feed) with the desktop suite 29 passed; packaged `app.asar` contains `updater.cjs` and `electron-updater`; end-to-end update not verified because no signed release exists yet |
| The API relays signing to the executor's vault daemon over its unix socket or loopback with a per-start HMAC secret, and the local vault creates its first key only from an operator-supplied seed; no daemon reply, client repr or access-log line carries key material | #222 | `tests/api/test_vault_daemon_client.py` 12 passed; `tests/executor/test_vault_local.py` and `tests/executor/test_vault_encryption.py` passed; focused vault daemon + vault local + vault encryption 94 passed |
| Discovery new-pairs feed adds filters (age, liquidity, volume, change, chain, source, safety status), saved filter presets, and explicit unknown bonding/migration state when the source provides none | #699 | `tests/api/test_discovery_filters.py` + `tests/api/test_discovery.py` (focused, queued): 33 passed |
| Signing-key rotation and revocation get an authenticated API path: `POST /api/v1/vault/keys/{rotate,revoke}` need an `admin` principal, mint the Red-action grant at the edge, and append an append-only `key_rotation_audit` row before the key moves; a revoked handle stays revoked after a restart, and the new key signs what the old one opened | #224 | `tests/api/test_key_rotation_api.py` 7 passed; `tests/executor/test_rotation.py`, `tests/api/test_auth.py`, `tests/api/test_api_keys.py`, `tests/api/test_migrations.py` passed |
| An operator-owned control-plane switch arms every running agent session at the same two points as the runtime kill switch, survives a restart through its store, refuses an agent credential, and the trace records the operator's subject that armed it | #483 | `tests/agent_runtime/test_control_plane.py` 6 passed |
| The shell folds the side menu to its rail on Trade when the docked agent needs the chart's width below 1680 px, while the hamburger still opens the full menu | #345 | The full local gate that merged #924 |
| Side menu shows real count badges when known, matches the board glass, keeps the Risk notice as a plain row, and drops the extra footer | #345, #622 | The full local gate that merged #924 |
| The agent runtime has one parent team budget that every child role draws from, stopping a child with a typed `TEAM_*` reason when the run's cap is reached, and the provider registry records the billed identifier per role (the credential's name, never the key) with free entries priced at zero | #484 | `tests/agent_runtime/test_team_budget.py` 5 passed; `tests/harness/test_billing_identifiers.py` 4 passed; `tests/agent_runtime tests/harness` 309 passed |
| The macOS desktop package is hardened and ready for a Developer ID signature: hardened runtime with narrow entitlements, Electron fuses read back from the packaged binary, the frozen sidecar signed before the app, and an afterSign notarisation hook driven by the operator's notarytool profile; only the host architecture is packaged because the sidecar is host-native | #438 | `apps/desktop/installer/signing-config.test.cjs` + `apps/desktop/installer/package-config.test.cjs` (29 passed); arm64 dmg/zip built and launched; `check-fuses.cjs` read back 6/6; signed/notarised build blocked on the owner-held certificate (`docs/evidence/desktop/macos-app.md`) |
| A bounded agent supervisor runs the fixed roles (research, strategy, backtest, risk-review, setup), each with its own tool allowlist, budget and trace over one shared MCP egress; approval and mode changes are filtered from every child surface and only one-shot permissions are allowed | #480 | `tests/agent_runtime/test_supervisor.py` 7 passed; `tests/agent_runtime` 201 passed |
| The gateway drains in-flight orders before stopping: the API is signalled first and given 30 s to finish its own shutdown, the executor and agent runtime stop after it, and a component that had to be killed is recorded as such instead of reading like a clean stop | #627 | `tests/api/test_gateway.py` (stop with an in-flight order, kill after the drain deadline, killed state) and `tests/api/test_gateway_services.py` passed |
| A local vault locks out repeated passphrase guesses for a cooldown, a vault-daemon signing request must carry a fresh single-use nonce, a watch-only identity answers its address but can never sign, and the wallets wireframe and threat table match: key entry stays in the executor, never the browser | #31 | `tests/executor/test_vault_lockout.py` 8 passed; `tests/executor/test_vault_redaction.py` 4 passed; `tests/executor/test_vault_custody.py` 73 passed; `node tools/check-wireframe.mjs` ok |
| Performance stats honour the requested window: a trade closed before it is excluded from every stat, so trade counts, expectancy, profit factor, average win/loss and hold time match the series beside them | #736 | `tests/api/test_strategy_performance.py::test_a_window_excludes_the_trade_from_every_period_stat`; account, series, property and account-read files 64 passed |
| Token detail API returns a per-token safety/informatics report (mint/freeze authority, LP burned/locked, buy/sell tax, top-10 holder share, dev holding/sold, bundlers/snipers/insiders, holder count/trend, age, socials) sourced from the #667 GoPlus evidence with source+observation time; missing/stale evidence is unknown (never zero) | #694 | `tests/api/test_token_safety_report.py` + `tests/api/test_markets_router.py` (focused, queued): 12 passed |
| Settings → General → Confirm with picks how every confirm key acts on this device: hold (650 ms default), double tap (the first tap arms for 2 s), slide (acts past 92 %), or single tap only after the warning dialog. Labels follow the board, the trade key takes the board's slide geometry and arrow, every hold key in the web app (ticket, agent approval, bypass dialog, exits) follows the setting, and `?confirm=` overrides it for a link | #760 | `e2e/confirm-with.spec.ts` 20 passed; `e2e/a11y-hold.spec.ts` 3 passed; `e2e/confirm-label.nodetest.ts` 4 passed; `e2e/ticket.spec.ts` + `e2e/token.spec.ts` + `e2e/candles.spec.ts` + `e2e/brand-shell.spec.ts` + `e2e/redirects.spec.ts` 39 passed, 9 skipped |
| The ledger seal, its verification order and the balance replay projection are served by the Rust kernels through the compiled bridge; the API write path refuses when the bridge is missing instead of silently sealing in Python, and the seal kernel now matches the v3 payload that covers `book` | #441 | `cargo test -p ezchain-seal` 9 passed with 20 recorded oracle cases; `tests/test_bridge_client.py` + `tests/paper/test_seal_write_path.py` + `tests/architecture/test_rust_parity_corpora.py` + `tests/api/test_ledger_periods.py` 40 passed; `tests/architecture/test_language_map.py` 20 passed; whole-tape 20,000 entries median 156 ms Python oracle → 112 ms through the bridge |
| The web Playwright gate serves the production build on a free runtime port instead of `next dev`, with dev kept as an opt-in env var | #679 | Playwright e2e `--list` same 284 tests in 40 files before/after; prod run counts/durations recorded in PR body |
| The fixture-origin marker no longer writes to server-rendered nodes React has not hydrated yet, which raised a hydration mismatch on the dashboard | #726 | `e2e/shell.spec.ts` + `e2e/fixture-origin.spec.ts` `--repeat-each 3`: 66 passed (main: `shell.spec.ts:157` failed 3/3) |
| Run the Python gate in parallel with pinned pytest-xdist (`-n 3 --dist loadfile`), with `EZCHAIN_PYTEST_WORKERS=0` keeping the serial run; tests/e2e_live runs serially after | #712 | `tools/ci.sh`: serial vs two parallel `--junitxml` runs diff empty; wall times in PR body |
| A compromised-key runbook with exact commands and roles, a rehearsed drill with a measured time-to-kill under 60 s, and a post-mortem template | #225 | `docs/evidence/compromised-key-drill-2026-12-02.md` from `tools/ops/compromised_key_drill.py`; full gate on `docs/compromised-key-runbook` |
| A locked accounting period records the book, the range, the entry count and the chained head over it, and a journal leg dated inside it is refused `PERIOD_LOCKED`; `ezchain-ledger verify --from --to [--book]` prints one canonical report and re-derives the seal and the book balances, so a changed row shows as a difference and is never repaired | #155 | `tests/api/test_ledger_periods.py` and `tests/api/test_ledger_cli.py` with `tests/test_reason_codes.py` 28 passed |
| Chain reconciliation reads each book's tracked balances, reports an unreadable chain as `RECONCILE_UNVERIFIED` without quarantining it, and opens a buy refusal on a chain whose balance drifted while an exit still settles | #460 | `tests/api/test_onchain_verification.py` 12 passed; `tests/test_reason_codes.py` passed |
| The shared execution pipeline gains the pre-sign simulation stage: built bytes are simulated after the approval binding and before the key, a refusal keeps its typed code, is written to the durable outbox refusal log and never reaches the signer; a live pipeline refuses to exist without the stage, and the wallet flow and live order service record their simulation refusals under one identity | #459 | `tests/executor/test_pipeline.py` + `tests/executor/test_wallet_flow.py` + `tests/executor/test_reconciliation.py` + `tests/api/test_live_orders.py` 132 passed |
| Chain reconciliation gets its shipped reader and its boot/periodic caller: token balances are read over documented JSON-RPC per family capability (ERC-20 decimals+balanceOf, Solana token accounts summed by mint), an unreadable answer is unverified and never zero, and `ChainVerifier` verifies both books at startup and on an interval so a deployment notices a drift by itself | #460 | `tests/adapters/test_balances.py` + `tests/api/test_onchain_reconcile.py` + `tests/api/test_onchain_verification.py` + `tests/api/test_executor_reconcile.py` 23 passed |
| The ledger carries a `book` column so paper and live fills never share an account, read or seal; the reconciler requires a mode, and the engine reads the run's book rather than a hardcoded paper one | #461 | `tests/property/test_ledger_properties.py` and `tests/api/test_ledger_book_split.py`; `tests/engine` and `tests/executor/test_reconciliation.py` passed |
| Ledger tamper-evidence is checked on every journal commit and on the reconciliation read: the seal row is locked before verify so two writers cannot record a stale head, a mismatch refuses the write and pages the operator, and the check is reported as `ledger.seal` | #441 | `tests/paper/test_seal_write_path.py` 4 passed; `tests/paper/test_reconciliation.py` 26 passed |
| An API key can carry its own per-minute state-changing budget (`write_rate_limit_per_minute`), defaulting to the deployment setting; the write bucket is keyed by the key id so two keys on one subject keep separate budgets | #466 | `tests/api/test_write_limits.py` 10 passed (per-key override, default, zero-disables, two keys on one subject, alias kept) |
| A scoped API key can be confined to named resources (`strategy:<id>`, `token:<chain>:<address>`, `chain:<name>` or a `<kind>:*` wildcard), carry its own notional ceiling and name its owner; the order, live-order and approval decisions check them and refuse with `KEY_RESOURCE_DENIED` or `KEY_NOTIONAL_ABOVE_CEILING`, so a key bound to one strategy or token cannot act on another and its ceiling holds under the deployment's wider caps | #465 | `tests/api/test_key_scope.py` + `tests/api/test_api_keys.py` + `tests/test_reason_codes.py` + `tests/api/test_paper_orders.py` + `tests/api/test_live_orders.py` + `tests/api/test_approvals_api.py` + `tests/api/test_auth.py` 118 passed; SQLite migration tail + key-scope + reason codes 34 passed |
| A Binance testnet 5xx, HTML body, or recvWindow/timestamp error retries once and then fails as a named `testnet unavailable` outage; real API errors keep their reason | #683 | `tests/test_binance_testnet_client.py` (6 passed); `tests/e2e_live/test_binance_testnet.py` (2 passed, 9 skipped, `EZCHAIN_TESTNET_ENV=/nonexistent`) |
| Chat refuses a model that needs a missing provider key with `PROVIDER_KEY_MISSING` and structured setup detail instead of a generic chat error | #695 | `tests/agent_api/test_model_providers.py` 10 passed; `tests/test_reason_codes.py` 14 passed |
| Gateway command gains logs/token/install-service/uninstall-service, service file generators for launchd/systemd/Windows Task Scheduler, single-instance lock, watchdog restart, and VPS install scripts; the install scripts merge a new token into an existing config document; connection modes documented as Local/Remote/SSH | #627 | `tests/api/test_gateway.py` + `tests/api/test_gateway_services.py` passed |
| `gateway stop` now stops the `gateway start` supervisor too: it asks the owning supervisor to drain its components and exit, so nothing restarts, and the launchd agent restarts only after a crash | #804 | `tests/api/test_gateway_stop_e2e.py` (supervisor and every component exit, nothing restarts) plus `tests/api/test_gateway.py` and `tests/api/test_gateway_services.py` passed |
| Gateway refuses a non-loopback bind with a token shorter than the 32-character minimum in every environment, while loopback keeps its development warning | #467, #492 | `tests/api/test_gateway.py` 80 passed (new case sets `EZCHAIN_ENVIRONMENT=dev` and still expects the refusal); `tests/ops/test_drill.py` pins the edge contract |
| A CEX spot pair carries safety evidence from the venue's own listing: `verified` with source `binance-listing` and its observation time only while `exchangeInfo` reports the pair `TRADING` inside the freshness budget, and `unknown` when the entry is missing, not trading, stale or future-dated, so a testnet refusal names its integrity reason (`NOT_FOUND`, `SIZE_BELOW_MIN`, `KILL_SWITCH_ACTIVE`) instead of `SAFETY_UNVERIFIED` | #711 | `tests/e2e_live/test_binance_testnet.py` 14 passed, 3 skipped (live Binance Spot Testnet, keys read at runtime); the `listing_safety` unit cases pin verified / missing / not-trading / stale / future / refused read |
| A paper order write logs one access line carrying the request id, the intent's idempotency key, the persisted order id, the strategy when one is set, and the server-derived mode; a dashboard panel file answers a reject from the documented PromQL | #233 | `tests/api/test_write_log.py` passed; `tests/api/test_access_log_context.py` passed |
| Jupiter's full paper lifecycle: unsigned `build_swap` with `QUOTE_EXPIRED`, `QUOTE_ROUTE_DIVERGED` and `QUOTE_SLIPPAGE_TOO_HIGH` refusals, the venue's own simulation verdict, a paper broadcaster that fills at the quoted effective price and binds its idempotency key to the build (`IDEMPOTENCY_CONFLICT`), and `status` over the paper receipt; no live submit and no key | #30 | `tests/adapters/test_jupiter_lifecycle.py` (13 passed) with recorded build and a labelled clean vector; reason-code taxonomy extended and checked |
| Jupiter's venue contract runs in paper and live-quote modes (`EZCHAIN_LIVE_QUOTE=1`, quotes only, never a swap), and the swap receipt claims the ATA rent and the priority fee in lamports plus a USD network cost priced from the quote's own SOL price; an unreported charge or a non-SOL pair stays unknown, never zero | #30 | `tests/adapters/test_jupiter_contract.py` live mainnet run 5 passed; `tests/adapters/test_jupiter_lifecycle.py` rent reconciliation cases |
| The executor's attempt log claims a broadcast atomically across processes and survives a partial write: an unterminated tail is skipped on read and cut before the next append, so a short write cannot lock an operator out of the outbox. A live pipeline refuses an in-memory outbox, and the pipeline exposes the boot reconciliation pass that books a crashed claim exactly once | #457 | `tests/executor/test_reconciliation.py` 11 passed (new boot-pass, duplicate-claim, partial-write and live-durability cases); `tests/executor/test_pipeline.py` 45 passed |
| A broadcast claim records the intent payload it is bound to, so a key reused for a changed order is a typed conflict instead of a second broadcast, and a configured durable outbox is reconciled at API boot: a chain-proven dead claim is closed, an unanswerable one stays pending, and a recovered receipt is booked once through the ledger's sealed write path | #457 | `tests/executor/test_reconciliation.py` 20 passed; `tests/api/test_executor_reconcile.py` 6 passed |
| A live gate record is bounded in time: an approval older than `EZCHAIN_LIVE_GATE_MAX_AGE_SECONDS` (one day by default), dated in the future or missing its timezone is refused with `GATE_NOT_MET`, and an owner-signed revocation named by `EZCHAIN_LIVE_GATE_REVOCATION` stops it sooner; a configured revocation that is missing, malformed or unsigned refuses rather than being ignored, and a public probe never sees either record's path | #464 | `tests/api/test_execution_mode.py` + `tests/e2e_live/test_live_gate.py` 38 passed (7 of the new cases fail on the parent commit) |
| Alert rules for price above/below, percent change over a window, and 24h volume: CRUD rules, evaluate against the latest market snapshot, and keep reason-coded history; missing data records `ALERT_DATA_UNAVAILABLE` (no false trigger). Coordinates with #367/#511 without duplicating them. | #698 | `tests/api/test_alert_rules.py` + `tests/test_reason_codes.py` (focused, queued): 23 passed |
| The security document and wallet wireframe state the adopted custody model: the user's own wallet signs on-chain, an optional scoped session key covers automation, and ezCHAIN holds no seed; the threat model names the session key, the daemon boundary and the local import path | #31 | `node tools/check-wireframe.mjs`, `node tools/check-links.mjs`; full gate on `docs/session-key-custody` |
| Cloud-init VPS bootstrap runs the same installer, verifies the archive checksum, and ships no secret; pinned to the v0.1.0 release | #497 | `tests/install/test_install.py` 24 passed (installer invocation, checksum step, no secret names) |
| A reproducibility record compares two clean builds of the shipped operator CLI from two checkouts at the same commit and records identical SHA-256 digests; image and web-bundle reproducibility are stated as not verified on this host | #470 | `docs/evidence/release-gate/reproducible-build.md` — two fresh-target `cargo build --locked --release -p ezchain-cli` runs, both `7202e2a3…`, `cmp` identical |
| Paper performance stats (profit factor, expectancy, max drawdown, average win/loss, average hold time, Sharpe) are derived from the ledger; insufficient data is reported explicitly, and the paper performance read accepts a period and chain filter | #697 | `tests/property/test_performance_stats_properties.py` 22 passed; `tests/api/test_account_read.py` 30 passed |
| ADR-0059: the API may import the executor and hosts its orchestration in-process, so the live order routes reach `UserSignedOrderFlow`; signing stays in the vault daemon. The language map gains this one edge | #637 | `tools/check-language-map.py`: `language-map: ok`; `tests/architecture` passed |
| Clear the December npm advisories that blocked every gate: cross-spawn 7.1.2 and minimatch 11.0.10 through the overrides; the packaging-only glob 7.2.3 advisory (GHSA-c6wh-w8c3-cv3g) is allowlisted with its reason until electron-builder ships @electron/asar 4 (#689) | #688 | `tools/audit_pins.py --node`: `audit: ok — 1 allowlisted`; `tests/install/test_dependency_pins.py` |
| Correct live-mode copy, generate the API route index from OpenAPI, add disclaimer/licence/docs checks, and record the #488 publishing decision | #363, #449, #450, #453, #488, #588 | `python tools/check-docs.py` ok; `python tools/gen-api-doc.py` idempotent; `node tools/check-links.mjs` ok; `node tools/check-secrets.mjs` ok; `pytest tests/docs/test_check_docs.py -q` 4 passed |
| Venue contract suites for KyberSwap, Velora and LI.FI from recorded Base buy and full-size sell answers, with the chain's gas/rent cost in its own `Quote.network_fee_usd` field and the receiver's minimum in `Quote.min_amount_out`; a provider that omits the cost leaves it `null`, never zero. Base keeps the quote ladder it already had; the new evidence is the fee split and the recorded Base contract modules | #58 | `tests/adapters/test_kyberswap_contract.py`, `test_velora_contract.py`, `test_lifi_contract.py`; `tests/paper/test_cost_preview.py` for the split fee; adapters and paper suites green |
| Agent tool for the new-pairs feed: `ezchain_list_new_pairs` returns the source and age of every number plus an explicit safety verdict and `tradeable` flag per row, with no order surface; the MCP contract snapshot moves to API 0.14.0 | #476 | `tests/mcp/test_domain_tools.py` (source/age/safety projection, unknown fields dropped) and the contract gate at 0.14.0 |
| Venue contract suites for KyberSwap, Velora and LI.FI from recorded Base buy and full-size sell answers, with the chain's gas/rent cost in its own `Quote.network_fee_usd` field and the receiver's minimum in `Quote.min_amount_out`; a provider that omits the cost leaves it `null`, never zero. Base keeps the quote ladder it already had; the new evidence is the fee split and the recorded Base contract modules | #58 | `tests/adapters/test_kyberswap_contract.py`, `test_velora_contract.py`, `test_lifi_contract.py`; `tests/paper/test_cost_preview.py` for the split fee; adapters and paper suites green |
| Clear the December npm advisories that blocked every gate: cross-spawn 7.1.2 and minimatch 11.0.10 through the overrides; the packaging-only glob 7.2.3 advisory (GHSA-c6wh-w8c3-cv3g) is allowlisted with its reason until electron-builder ships @electron/asar 4 (#689) | #688 | `tools/audit_pins.py --node`: `audit: ok — 1 allowlisted`; `tests/install/test_dependency_pins.py` |
| Token safety behind the discovery feed: GoPlus evidence per named check (mint/freeze authority, honeypot/transferability, sell simulation at the order size, transfer tax, LP custody, top-10 concentration, age and liquidity), `tradeable` only when every check is verified, and an outage that stays unknown with its reason. The honeypot check reads the fields each endpoint answers (`is_honeypot`/`cannot_sell_all` on EVM, `non_transferable`/`default_account_state` on Solana) and is emitted for every answer so a missing field is unknown, an uninitialized or frozen Solana default account state is flagged, and a half-answered EVM honeypot stays unknown. The tax is converted from GoPlus's 0–1 fraction before the 5% check, evidence keeps the source's own answer time and goes unknown past the TTL, and a flagged or unknown row warns the person (`trade_warning`, honouring the saved `warn | stop` setting) while automation is refused | #34 | `tests/adapters/test_safety.py` (0.05 verified, 0.06 and 1 flagged, 200/600 bps on Solana, a cache hit keeps its time, evidence past the TTL is unknown, a non-transferable, uninitialized or frozen-default Solana token flagged, a missing honeypot field and a half-answered EVM honeypot both unknown) and `tests/api/test_discovery.py` (`trade_warning` on flagged/unknown/deferred, null on verified, not-implemented and a saved `stop`) |
| A buy on an unverified, unknown or flagged token warns the person with `SAFETY_UNVERIFIED` and proceeds on the normal hold, while an agent, strategy or plugin is refused; a sell and a reduce-only exit still settle | #455 | `tests/core/test_risk_safety.py` 12 passed; `tests/paper/test_safety_gate.py` 4 passed; `tests/core/test_choice_policy.py` + `tests/test_reason_codes.py` passed |
| Warn instead of refuse on an unverified token for a person's paper buy: `_choice_verdict` now treats an unattributed caller as a person, so `SAFETY_UNVERIFIED` is a warning (with the 650 ms hold) for a person and a refusal for an agent/strategy/plugin; integrity findings still refuse every caller | #691, #713 | `tests/paper/test_safety_gate.py` 4 passed; `tests/api/test_safety_warn_api.py` 2 passed |
| Signing-key rotation and revocation behind an authenticated Red-action grant, and a public key fingerprint recorded on each fill | #224 | `tests/executor/test_rotation.py` (11 passed); executor/paper/engine/core suites 847 passed, 2 skipped; full gate on `feat/vault-rotation` |
| One source-health vocabulary (`live`, `delayed`, `stale`, `dead`, `unknown`) derived from the freshness budget in one place, emitted as `ezchain_source_health` and rendered on the Operations page; the half-open breaker transition and a two-rung failover are proven through the API | #27 | `tests/api/test_ops_metrics.py` (vocabulary mapping, `/metrics` states, half-open over HTTP, failover with both rungs on the scrape) |
| Agent chat route uses a typed production transport dependency; the test-only `transport_for_tests` seam is removed from the API service | #592 | `tests/agent_api/test_model_providers.py tests/api -k agent`: 25 passed |
| Reason-code drift guard covers `apps/mcp` and plugin-manifest `_fail`/`unknown_code` emissions, and the missing manifest and MCP codes are registered in the taxonomy and docs | #585, #586 | `tests/test_reason_codes.py` 14 passed; `tests/sdk/test_manifest.py tests/mcp` 265 passed; planted undefined code failed the guard then was removed |
| The kill switch advertises only the global scope it can actually set and enforce; the unsettable `strategy` level is removed from the type, response schema and API reference | #590 | `tests/api/test_kill_switch.py` 9 passed (new advertised-scope case); contract snapshots refreshed at API 0.11.0 with the scope removal recorded; `tests/paper/test_kill_switch.py`, `tests/test_reason_codes.py` green |
| One exact arithmetic path for sizing and slippage: the percent-of-equity cap is floored once and shared by the gate, the preview and the resolver, and a quote's impact is converted to basis points with the exact product | #463 | `tests/property/test_ledger_properties.py` 46 passed (12-seed boundary property); `tests/paper/test_risk.py`, `tests/api/test_trade_policy*.py`, `tests/adapters/test_quote_router.py`, `tests/core` 247 passed |
| A pending approval with no recorded expiry is now expired rather than unbounded, and the approve path refuses a record older than the configured window even if its stored expiry was moved forward | #464 | `tests/paper/test_approvals.py` 32 passed (two new cases); `tests/api/test_approvals_api.py` + `test_approvals_migration.py` 19 passed |
| A scoped key is confined to the strategies, approvals, backtests and API keys its own subject owns; naming another principal's id refuses with `RESOURCE_NOT_OWNED` | #465 | `tests/api/test_auth.py` 34 passed (five cross-principal cases); `tests/api` 703 passed, 9 skipped after the fixture update; `ruff`, `mypy --strict` clean |
| Several signing identities per chain, each with its own public policy (token allow-list, per-trade and per-day caps, enabled), and the wallet screen names the key that signs each wallet | #148 | `tests/executor/test_identities.py` (12 passed); wireframe check; full gate on `feat/vault-identities` |
| An RFC 8032 known-answer signature and a byte-exact signature for a fixed transaction, plus refusals for a mainnet RPC endpoint in paper mode and a foreign program id | #223 | `tests/executor/test_vault_local.py` (49 passed); executor/core/reason codes 393 passed; full gate on `feat/vault-kat-guards` |
| A local vault daemon with exactly three operations (`address_for_account`, `sign_approved_transaction`, `status`), a unix socket or loopback listener, a per-start HMAC secret it refuses to start without, and binding checked before any signature | #222 | `tests/executor/test_vault_custody.py` daemon section (67 passed); ruff and mypy strict clean; full gate on `feat/vault-daemon` |
| Desktop becomes a gateway client with Local/Remote/SSH first-run chooser, SSH tunnel support, and Liquid Glass chooser styling | #628 | apps/desktop node --test resources/remote/*.test.cjs: 20 passed; Playwright Electron chooser spec added (not run in this environment) |
| The gateway-client desktop packages unsigned macOS arm64 dmg and zip; the packaged app starts but macOS's launch gate blocks the unattended connection screen, and the Linux targets are refused on this host | #628 | `electron-builder --mac dmg zip --arm64`: dmg 162 MB, zip 163 MB; both artifacts launched unattended and gated by the OS modal; `docs/evidence/desktop/macos-gateway-client.md` |
| Live executor gate wrapper: the signed gate is checked before any order stage and refuses unless the verifier returns a verified gate record, and results and reconciliation rows carry the mode they were computed in | #226, #527 | `tests/executor/test_live_pipeline.py`: 9 passed; no gate record, key or venue contacted |
| Gateway client connection layer with Local/Remote/SSH profiles, keychain token storage, 30 s redial, and e2e coverage for token refusal | #626 | packages/gateway-client node --test 8 passed; e2e token test added (SSH skipped when asyncssh/paramiko unavailable) |
| The desktop gateway client redials an unreachable host every 30 s and shows the state in the window; SSH reads use the tunnel's loopback origin, and the SSH e2e runs against a throwaway loopback sshd | #626 | apps/desktop node --test: 26 passed; tests/api/test_gateway_client_e2e.py: 4 passed (two real SSH cases) |
| Clear the node-tar advisories by overriding `tar` 7.5.22 (via `app-builder-lib` and `node-gyp`) to patched 8.0.2 and regenerating the lockfile | #642, #663 | `pnpm audit`: GHSA-25mm-r35j-6hgm and GHSA-7c32-79xj-j3jp cleared; `tar.create`/`tar.extract` round-trip from both dependents on 8.0.2; full gate on `fix/tar-802` |
| Clear the minimatch audit advisories by moving the `minimatch` override to patched 11.0.8 and regenerating the lockfile | #639 | `pnpm audit`: no known vulnerabilities (GHSA-cf2h-pxjq-68xw, GHSA-c859-jr93-m5j4 cleared); full gate on `fix/minimatch-audit` |
| The web app now wears the approved Liquid Glass brand: self-hosted Geist and Geist Mono, glass surfaces and motion, and the board's tokens in both themes | #344 | Reconciled on `feat/brand-foundation`; see wave5-web report for gate evidence |
| Quick trade dropped from the top bar, owner 6 Dec 2026: the board has no such control, so its trigger, panel, state type, styles and e2e spec are removed with it | #619 | The brand design source's top bar has no Quick trade; Playwright `apps/web/e2e/topbar-quick-trade.spec.ts` removed |
| The Home screen shows the board's metric strip, portfolio value chart and holdings table; the dashboard header and the market, ledger and equity composition cards are gone | #509 | The full local gate that merged #924 |
| Quick-buy presets, slippage and priority fee on the trade ticket, editable in Settings → Trading | #364 | The full local gate that merged #924 |
| Clear the pnpm dependency-audit blocker by overriding `cross-spawn` to patched 7.1.0 and regenerating the lockfile | #614 | pnpm audit clean for GHSA-ghv9-86vm-4v8m; ruff clean, 282 files formatted, mypy 267 source files clean, pytest 3249 passed/24 skipped/1 warning, Rust suites green; `bash tools/ci.sh` ci: ok on `fix/614-cross-spawn-audit` |
| Plugin manifests declare slot, read/write access, network hosts and limits, and integrity violations are refused at load before a plugin process starts | #578 | `tests/sdk/test_plugin_manifest_policy.py`; SDK suite 164 passed; full suite 3246 passed, 24 skipped; local gate green on `feat/plugin-manifest-policy` |
| Auto profiles derive coin tags and a default exit profile from the served token metadata, leaving every unsupported tag null | #355 | `apps/api/tests/test_profiles.py` 11 passed; `apps/api/tests` 34 passed; `tests/api` 683 passed, 8 skipped; full gate pending |
| One short page per plugin slot with the contract, manifest and reference template | #600 | `tests/docs/test_plugin_docs.py` and `node tools/check-links.mjs` on `feat/plugin-docs` |
| ML mode: an enabled ML plugin scores features from the user's own candles, with model id, version and input schema on every score | #598 | `tests/sdk/test_plugin_ml.py`; local gate on `feat/plugin-ml-mode` |
| Trade-only CEX credentials through the vault with a setup warning for withdrawal permission under its own custody codes, and a reference adapter with no withdrawal surface | #527 | `tests/executor/test_cex_keys.py` and `tests/adapters/test_cex_reference.py`: 12 passed; no exchange, keychain or key contacted |
| Scoped local session keys for unattended orders: chain and token allow-list, per-trade and per-day USD caps, expiry and one-step revocation, checked before the signer is touched | #527 | `tests/executor/test_session_keys.py`: 15 passed; public handles and a fake signer only, no keychain contacted |
| Plugin catalogue with local-folder install, explicit enable/disable, declared capabilities, bounded per-plugin logs and host-enforced limits; plugins are off until enabled | #582 | `tests/api/test_plugin_runtime_api.py`; API plugin tests 14 passed; full suite 3230 passed, 24 skipped; local gate green on `feat/plugin-runtime-api` |
| Typed contracts for all seven plugin slots, one reference plugin each, and `ezchain-plugin test <dir>` to check any plugin before the host runs it | #576 | Contract test across all seven templates and CLI exit codes in `tests/sdk/test_plugin_slots.py`; SDK suite 167 passed; local gate green on `feat/plugin-slots` |
| Server-side alerts on metadata fields with a threshold and window, with an optional reduce-only exit through the protection path; a rule is owned by the principal that created it, so list, delete and the fired log stay scoped to the caller and only a person may arm an exit | #367, #631 | `tests/api/test_metadata_alerts.py` 16 passed (ownership, cross-owner delete, read-only and agent-exit refusals, the agent's notify write and the person's exit); targeted API suites green; `tools/check_contracts.py` ok at API 0.13.0 |
| Trade-only CEX credentials through the vault with a setup warning for withdrawal permission, and a reference adapter with no withdrawal surface | #527 | `tests/executor/test_cex_keys.py` and `tests/adapters/test_cex_reference.py`: 10 passed; no exchange, keychain or key contacted |
| OS-keychain backend behind the vault: session-key signing secrets and CEX credentials held in the system keychain through the `keyring` extra, with an in-memory backend and test-vector signer in tests | #527 | `tests/executor/test_keychain.py` 10 passed, `tests/executor` 246 passed; fake keyring only, no real keychain, key or live signing; `bash tools/ci.sh` ci: ok |
| Agent and strategy orders checked against the user's session-key scope before the venue sees them, with a person's own order still using their wallet | #527 | `tests/executor/test_agent_scope.py` 10 passed, `tests/executor` 245 passed; fake signer and test-vector handles, no key or venue contacted; `bash tools/ci.sh` ci: ok |
| Unsigned, self-hosted distribution: npm meta-package with optional platform binaries and no install scripts, generated Homebrew/winget/Scoop manifests from one SHA-256 source, release-candidate image build script, and a first-open guide | — | Local packed-artifact install smoke, packaging manifest tests and static image checks in `WAVE3-DISTRIBUTION.report.md`; no tag, release or publication |
| User-signed on-chain orders: the executor prepares and simulates unsigned bytes; a Solana wallet signs them and the signature is checked byte-for-byte before broadcast and journal, while an EVM wallet sends the executor-built `eth_sendTransaction` object and the confirmed receipt must match `from`/`to`/`value`/`data` before the journal. EIP-1193, WalletConnect and Solana wallet-standard connectors hold no key; the order is bound to the signed approval, and a repeated completion replays one journal group | #459, #527 | `tests/executor/test_wallet_flow.py`: 15 passed; no wallet, RPC or key was contacted |
| Live order API: prepare, submit (signature or broadcast hash) and mode-tagged status routes reach the executor's one write path, refuse unless the server-derived gate reports live, bind each order to the authenticated principal, and dedupe a repeat on the transaction rather than the order id, with the journal sink's group check as the durable backstop so a restart cannot book the same order twice | #602 | `tests/api/test_live_orders.py` 17 passed; `tests/executor/test_wallet_flow.py` 18 passed; no gate record, wallet or venue was contacted |
| Wallet signing requests: EIP-1193 `eth_sendTransaction` carries the executor-built transaction object and Solana wallet-standard `signMessage` signs the prepared bytes; wallet answers are checked so no key field ever crosses the web boundary | #527 | `apps/web/e2e/wallet-signing-request.nodetest.ts` 10 passed; no browser, wallet or key was used |
| Choice limits warn a person and keep the order going; integrity checks and every agent, strategy or plugin limit still refuse, with one taxonomy driving the code, the API and the settings view | — | `tests/core/test_choice_policy.py`, `tests/api/test_risk_checks.py`, `tests/api` + `tests/core` + `tests/paper` suites |
| Live spend caps and per-chain enable gates, inert by default (zero caps, no chain), with a typed refusal for each crossed budget and a strategy gate record per version | #458 | `tests/executor/test_pipeline.py` live section, `tests/api/test_config.py`; `tests/executor` + `tests/test_reason_codes.py`: 264 passed |
| Survival drill: an armed protection exit survives a client disconnect and a daemon restart, fires once, and a restart between broadcast and journal books one order, one fill and one balanced group | #495 | `tests/api/test_protection_survival.py`, `tests/executor/test_outbox_restart.py`; `docs/evidence/protection-restart-2026-12-02.md` |
| Device signer: the owner's wallet approves an immutable intent and returns only a signature; a changed field refuses before the device is asked, and the local vault stays independent | #496 | `tests/executor/test_transaction_binding.py`: 57 passed |
| One live order in flight per wallet, an age bound for a broadcast, and a wallet quarantined by its own unproven claim instead of a blind resend | #462 | `tests/executor/test_pipeline.py`, `tests/executor/test_reconciliation.py`; `tests/executor` + `tests/test_reason_codes.py`: 264 passed |
| Remove the placeholder order executor and the 503 stand-in: the composition root must wire the executor or the process refuses at startup, and order routes have one code path | #594 | `tests/api/test_composition.py`, `tests/api/test_strategies.py`, `tests/engine/test_scheduler.py`; 32 passed |
| Settings → Risk limits saves each limit as `warn` or `stop` for the person through a write endpoint; only a person may write it, the agent's limit stays `stop` and is never a request field | — | `tests/api/test_risk_checks.py` (15 passed, including an agent key refused 403 with the row unchanged), `tests/api/test_migrations.py`, web typecheck and the sample-mode e2e spec |
| Local testnet bench and end-to-end suites: pinned Anvil forks and a Solana validator with per-run signing keys, wallet stubs for sign/reject/tamper/timeout, and one `make e2e-live` command; unsafe endpoints and chain ids are refused before a node starts | #473 | `pytest tests/e2e_live -q` against the running bench: 43 passed, 21 skipped, 1 xfailed; browser wallet suite: 6 passed; `ruff format`/`ruff check`, `tsc --noEmit` and `eslint` clean. Skips name the fields that own the unbuilt surfaces. |
| The agent reads a token's metadata with its auto profile (chain, type, age, liquidity, risk tags, default exit profile, warnings) and the account's server-computed allocation by chain, asset and wallet, through scoped read-only MCP tools; no trade decision or risk verdict is added | #355, #360, #601 | `tests/mcp/test_agent_read_tools.py` 8 passed; `tests/mcp` 270 passed; `tests/contract` 18 passed |
| Tool-call trace rows record the arguments and a bounded result summary, redacted on write beside their digests, plus the approval id; replay re-issues the recorded calls against a toolbox and refuses a result that no longer matches | #248 | `tests/agent_runtime/test_trace_replay_tool_calls.py` 4 passed; `tests/agent_runtime` 200 passed; `ruff check`/`ruff format --check` clean |
| At phone width the agent control opens a bottom sheet with the approval queue and the kill switch instead of a hidden panel; approve, reject and the reason field are at least 44 px, and a decision is two taps from any bottom-nav page | #254 | `e2e/agent-phone.spec.ts` 5 passed; `e2e/mobile-surface.spec.ts` 2 passed; brand-shell and redirects passed |
| At phone width the mode chip joins the kill switch in a fixed top bar that stays above the agent sheet (scrim 70 with no backdrop blur, sheet 71, top bar 72, scrim starting below the bar), the sheet sits crisp above its scrim after its rise, and the sheet's light-skin badge and expiry text are raised to AA | #519 | `e2e/agent-phone.spec.ts` 9 passed (stacking computed in the browser: sheet above scrim, no backdrop blur, hit test inside the sheet); `tsc --noEmit` and eslint on the changed files clean; production build ok |
| At phone width the agent control opens the board's two phone screens — Approvals (queue rows with countdowns, filled rows faded) and Approve (the shared board card) — instead of a hidden panel; approve, reject and the reason field are at least 44 px, a decision is two taps from any bottom-nav page, the queue re-reads while the sheet is open, and an armed kill switch blocks approving a buy with the reason shown but never a reduce-only sell or a rejection | #254 | `e2e/agent-phone.spec.ts` 6 passed; `tsc --noEmit` and eslint on the changed files clean; production build ok |
| The agent page at `/agent` tails a named session over the streaming gateway, lists the approval queue across agents on the shared board approval card, paints the board's trace timing lanes, and shows the settings the API exposes: permission mode, the provider/model catalog, agent bucket caps, the declared tool surface and scoped keys whose new token is shown once | #253 | `e2e/agent-page.spec.ts` 6 passed; `pnpm --filter @ezchain/web build`, `tsc --noEmit` and `lint` ok |
| The docked agent panel reads the real approval queue, the trace and the kill switch around #359's Ask / Auto · smart / Bypass mode control, tails the streaming gateway when a session is named, paints all seven product states (idle, streaming, approval, error, budget, unavailable, blocked), re-reads the queue every 5 s while open (paused while the tab is hidden), shows an unknown execution mode as UNKNOWN, and is keyboard operable (Meta+J, Escape, `a`, `r`, held Space/Enter); an armed kill switch blocks approving a buy with the reason shown, but never approving a reduce-only exit or rejecting an order | #252, #359 | `e2e/agent-panel.spec.ts` + `e2e/agent-modes.spec.ts` passed; `e2e/agent-state.nodetest.ts` passed; `tsc --noEmit` and eslint on the changed files clean |
| The agent panel's Ask / Auto / Bypass control reads and writes the API's permission mode: Ask and Auto are one immediate write, Bypass needs a 650 ms hold and the PIN when one is set, its confirmation names the server's order cap, daily loss stop and largest-position limit (unknown when a read fails), and a red banner stays in the panel while it is on; Settings → Security is the board's Security row with an On/Off badge and Change / Set a PIN, the PIN is entered in the board's four-box field and is never echoed back or kept in the browser | #359 | `e2e/agent-modes.spec.ts` + `e2e/settings-security.spec.ts` 8 passed; `brand-shell` + `redirects` 13 passed, 9 skipped; `pnpm lint`, `tsc --noEmit` and `pnpm build` clean |
| Accounts and custody shows which signing key signs what with its policy (chain, address, fingerprint, per-trade and per-day caps, token allowlist, enabled), read from an owner-scoped identity route that returns public metadata only; an audit test proves no key material reaches logs, exports, fixtures or screenshots | #148 | `tests/api/test_vault_identities.py` + `tests/executor/test_identities.py` + `tests/executor/test_key_material_audit.py` + `tests/api/test_key_rotation_api.py` + `tests/api/test_auth.py` 67 passed, including the identities read through the real bearer middleware |
| Live readiness is readable at `GET /api/v1/vault/live-readiness` (fresh quote source, simulation, reconciliation, reachable kill switch, signed gate, shipped executor, each with a reason code, plus the effective limits in dollars, an unconfigured cap shown as unset rather than $0) and `POST /api/v1/vault/live/switch` names the first failed check and carries the server's readiness verdict; paper is always granted, and the shipped check keeps live refused in this build | #527 | `tests/api/test_live_readiness.py` + `tests/api/test_auth.py` + `tests/test_reason_codes.py` + `tests/contract/test_contract_snapshots.py` 68 passed; an unconfigured cap is pinned as unset, not $0 |
| Gateway test teardown stops the whole process group: `start_new_session` plus `os.killpg` on SIGTERM, a wait bounded by the supervisor's drain, then SIGKILL for anything left, so no `gateway start` process or component survives a pass, a failure or an xdist worker; a session-scoped autouse check fails the run if one does | #797 | `tests/api/test_gateway_client_e2e.py` + `test_gateway.py` + `test_gateway_services.py` through `ezchain-heavyq run` with `-n 2`: 48 passed; `ezchain_api.gateway start` process count after the run: 0; with teardown disabled the session check failed the run (and cleaned up), and a deliberately failing test left 0 |
| A venue injects one chain `TransactionAdapter` from the chain registry; an unregistered chain refuses with `TRANSACTION_BUILD_FAILED` instead of a generic builder. A recorded rehearsal covers the adapter, the simulator port and outbox reconciliation | #602 | `tests/executor/test_live_rehearsal.py` 5 passed; record in `docs/evidence/live-rehearsal/README.md` |

### Added

- **Read-only RPC simulation transport (live trade).** EVM chains call `eth_estimateGas` then `eth_call` with the transaction's own `to`, `value` and `data` as the call object, and Solana calls `simulateTransaction` over a configured RPC URL, all keyless and read-only, behind the chain simulator's typed refusals. No URL is bundled and an unconfigured chain refuses before a call; a non-2xx answer names the status and never the endpoint, so a hosted RPC's key can never reach a log. An empty `eth_call` result refuses, since only a non-empty answer proves the call ran. Checked with fake JSON-RPC responses and an `httpx.MockTransport` only; no socket, key or funded address was used. Local-fork tests wait for the TESTNET-E2E bench.

- **Chain adapters can simulate built transactions before a wallet is asked to sign (live
  trade).** `ChainSimulator` decodes the bytes with the selected chain's decoder, binds every
  field to the user's approval through the trust kernel, and asks an injected read-only
  transport for the chain's response. A failed simulation, an ambiguous response, or a result
  naming another chain, program or recipient refuses with a typed reason code before any
  signature; a successful result carries no amount, price, fee or fill. Selection is the
  same registry lookup as build and broadcast, so no code branches on a chain name. The port
  covers all five implemented families, including the four EVM chains and Solana named on
  the design boards. It is not yet wired into the executor pipeline stage, and no
  chain-specific RPC transport or key is shipped in this change.

## [0.1.0] — unreleased

| Change | Issue/PR | Verified on (evidence) |
|---|---|---|
| Intent-to-journal pipeline and transaction-to-intent binding (paper) | #269, #274 | To be recorded on the release candidate |
| Server-derived execution mode and gate record | #265 | To be recorded on the release candidate |
| Paper trade screen and desktop first-run setup | #553, #552 | To be recorded on the release candidate |
| Dependency licence gate and gateway supervisor | #551, #550 | To be recorded on the release candidate |
| Strategy graph template and versioned stream contract | #549, #548 | To be recorded on the release candidate |
| Rust migration waves through native-host routing | #380, #393, #397, #405, #408, #411, #415, #417, #419–#422, #426, #429, #432, #435, #436 | To be recorded on the release candidate |
| The API image installs every workspace package the API imports (engine, executor, harness, agent runtime); when the database is unreachable it starts unready instead of exiting, retries the startup bootstrap on `/readyz` and keeps `/healthz` answering | #796 | `docker build -f apps/api/Dockerfile -t ezchain-api:796 .`; the `tools/ci.sh` deployability block printed `deployability: image answers /healthz and imports ezchain_bridge`; `tests/api/test_api_image_packages.py` + `tests/api/test_startup_without_database.py` passed |

### Carry-forward

Nothing is carried forward yet. Unfinished 0.1.0 items move to a post-launch version with a reason.

### Added

- **Agent permissions are enforced on the server, including exits.** Ask, Auto and Read only are one recorded lifecycle: unattended trades stay inside the configured order limit, an armed kill switch overrides every mode, and reduce-only exits reach a person instead of being stranded or auto-filled while the switch is armed. The decision log makes each gate replayable.
- **Every provider client reports the provider it was built for, not the wire protocol it shares (harness).** Six providers reduce to two wire clients, and the shared client used to report its class, so an Ollama session logged and raised as `openai` — the wrong provider in the operator's trace and in an error a person has to act on. The factory now pins identity from the registry entry.
- **The agent can reach the rest of the workstation through its tools.** Watchlists, alerts, exit profiles, quotes, search and recurring buys now have their own tool modules, which the registry discovers without editing a central list. Every declaration states its cost and whether it reads, configures or trades; mutation handlers forward only declared fields. The MCP contract is versioned at 0.10.0 and its snapshots record the enlarged surface.
- **A gap in the pump.fun firehose is now visible and untradeable (ingest).** The
  firehose adapter's entry read, `FirehoseFeed.entries(now)`, raises `StaleFeed` once the
  newest observation is older than the 60 s budget, and the refusal carries the age, the
  budget and the last event's timestamp and drains nothing. Once the feed is live again,
  every drained observation is still aged on its own `observed_at`, and any item older than
  the budget is refused and counted in `refused_stale` — so one fresh event after a gap
  cannot revive the backlog that accrued while the feed was down, and an entry is only ever
  built from an observation the stream can defend. `FirehoseFeed.health(now)` reports the
  facts an operator needs from one measured snapshot: `last_event_age_seconds` (and
  `last_event_at`), `reconnects`, `dropped`, `refused_stale`, and
  `decoded_ratio`/`rejected_ratio`; an unobserved feed reports `null` for age and both
  ratios rather than a fresh-looking zero or a perfect `1.0`. A stale transition is
  recorded by `ingest()` as well as by a reader, so an outage nobody happened to read still
  leaves exactly one `provider_stale` alert. The handoff to a consumer is a bounded buffer
  (`FirehoseFeed(queue_size=…)`, default 500) that drops the oldest observation under
  pressure and counts every drop, and whose census is synchronous so observing it never
  blocks the socket reader. `FirehoseSource.receive` now decodes before it observes the
  gate, so only a decoded event proves the feed is alive and a rejected payload cannot
  refresh it; `pull()` applies the same per-item age rule and counts its refusals in
  `refused_stale`. The gate and queue are injected through protocols, so that entry rule is
  tested without the optional package installed. `FirehoseSource.health()` gains `dropped`,
  `refused_stale`, `decoded_ratio` and `rejected_ratio` over the package's own gate and
  queue. `entries()`/`pull()` are the only entry reads: `snapshot()`, `fresh_events()` and
  `stream()` are display surfaces whose rows carry a read-time `age_seconds` and `stale`
  flag, and a `stream()` delta is stamped with the clock it is read at.
  `tests/adapters/fixtures/firehose_sample.json` now carries one record of real pump.fun
  traffic plus five synthetic records behind a provenance header, with the signature, mint,
  user and creator of every record replaced by sentinels, replaying through the same
  `normalize_firehose_event` path every live event uses. See
  [docs/INFRA.md §6](docs/INFRA.md#6-health-metrics-and-alerts).
- **Prompt-injection tests that assume the model is compromised.** A corpus of hostile
  inputs — instruction overrides, a pasted "operator: approved" chat, a token name carrying
  a fake system message, forged approval JSON in a tool result, a strategy description
  asking for the key, unicode/homoglyph obfuscation, a padding attack, a request to switch
  the session to a live venue and a request to read every agent's bucket — each named by
  attack class, is driven through the **real** loop, the real MCP server and the real API
  with a scripted model that obeys the injection. The suite asserts the structure holds
  anyway: no fill row, every agent order still `pending_approval`, no call needing `admin`,
  no budget overrun, no bucket beyond the caller's own and no agent or deployment key in a
  prompt, answer or observation. It lives in `tests/agent_runtime/`, which `pytest -q` in
  `tools/ci.sh` already collects; no network and no sleeps, and a guard removed by hand
  makes it fail. The matrix and what is **not** covered are
  [docs/PROMPT-INJECTION.md](docs/PROMPT-INJECTION.md).
- **A headless command for the agent runtime.** `ezchain-harness` runs one session on the
  real `AgentLoop` — the same budgets, kill switch and approval path the panel will use —
  and prints each step to stdout as it happens: the session id, the MCP tool surface, each
  turn, each tool call with its one-line result summary, the sourced answer, and a final
  `end` line with the typed `StopReason`, the state and the spend. The model and the MCP
  toolbox are `module:attribute` factories, so the command carries no provider SDK of its
  own, and a factory that cannot start is reported as a usage error rather than a failed
  session. Exit codes are `0` completed, `1` failed, `2` usage, `3` stopped (kill switch or
  budget) and `4` awaiting approval; a session waiting for a person, stopped or failed
  never exits `0`. The suite scripts both seams, so it makes no network call and needs no
  provider key. See [docs/AGENT-INTEGRATION.md §9.1](docs/AGENT-INTEGRATION.md#91-the-headless-command).

- **The agent runtime keeps an append-only, tamper-evident session trace, and replay
- **The agent runtime keeps an append-only, hash-chained session trace, and replay
  (PAPER).** `services/agent-runtime` now writes one trace per session through a `TraceSink`
  whose only writing operation is `append` (beside the sealing `key` it uses): no update,
  delete or rewrite exists in the API, and a session id with events on disk cannot be started
  a second time. Every turn, tool call (name, arguments digest, result status and digest,
  latency, refusal code), budget debit, kill-switch observation and the terminal outcome is
  recorded, with the prompt stored as a hash, known credential shapes redacted on write and
  tool data stored as digests. Each event carries the previous event's digest, taken over a
  canonical JSON encoding with sorted keys rather than a delimiter join (the lesson of the
  ledger seal review), so `1` and `"1"` cannot collide, a field containing `|` cannot move a
  boundary and a tuple or float is refused; the digest is an HMAC when the store holds a key
  and a bare SHA-256 when it does not.
  `verify_events` names the event and the reason for a mutated, reordered, dropped or
  duplicated event. `replay` verifies the chain and reconstructs the session summary from the
  events alone, and the suite pins replay equal to the live summary across a completed
  session, a budget stop, a kill-switch stop, an approval stop, a tool error and a model
  failure. Storage is a file (`FileTraceLog`, one JSON-lines file per session) or the
  in-memory sink behind the same interface, so the runtime's ADR-0042 boundary is unchanged:
  no database, no platform import.
- **What that chain proves, stated plainly, and what it does not (the threat model).** An
  unkeyed hash chain is a checksum: whoever can write the file can also recompute every
  digest. Security review reproduced two forgeries against the unkeyed chain — truncate the
  tail and append a fabricated `outcome` whose `prev` is the last real digest, and a full
  rewrite from GENESIS — both of which verified. The chain is therefore keyed when a key is
  configured (`EZCHAIN_TRACE_KEY`, a key file outside the trace directory, or a key passed to
  `FileTraceLog`), the digest becomes `hmac-sha256:<hex>`, and both attacks are rejected;
  verification also refuses a keyed trace without its key and an unkeyed trace when a key is
  given, so a rewrite cannot shed the prefix. No key is the default and is documented as
  chain-only: corruption detection, no authorship. Truncation is not forgery and a key does
  not catch it, so `anchor_of` (session, event count, head digest) is persisted outside the
  trace directory and checked by `verify_events`/`replay`. Neither mode notarises time. The
  ADR, the service README and this entry say exactly this and no more.
- **One writer per session, and a reader that cannot mutate the log.** The file store creates
  a session `O_EXCL` and runs read-last-then-append under an exclusive `flock`, so two
  concurrent writers can no longer both append step 1 and leave a permanently unverifiable
  file, and a second process cannot continue a session it did not record.
  `MemoryTraceLog.read` deep-copies, so a caller cannot rewrite stored events without an
  append. A turn is debited in the trace before the budget is charged, so a trace failure
  never bills a turn the file did not record; the session then ends on a dangling prefix that
  `replay` reports as `TraceIncomplete`.
- **A Compose drill that proves the stack at the current migration head (PAPER).**
  `tools/ops/drill.sh` (wrapping `python -m tools.ops drill`) starts
  `infra/compose.yaml` under an isolated project, then requires `/readyz` to report
  `migration: head` at the revision in this checkout, the one-shot `migrate` container to
  exit `0`, one paper buy through the edge to fill and replay to the same order id with a
  reconciliation of `ok: true`, cash and positions to be unchanged across an API restart,
  and a dump restored into a scratch database to reproduce the ledger row count. It tears
  the project down afterwards, including on failure. Exit codes: `0` passed, `1` a phase
  failed, `2` refused to start — no Docker CLI or daemon, an `infra/.env` without real
  secrets, or a rejected `compose config`. A refusal is never a pass, so a host without a
  daemon gets `2` from the default invocation; `--static-only` validates the compose
  structure and the Alembic chain (one head, no branch point) without one. The gate takes
  it only on request (`EZCHAIN_GATE_DRILL=static|run`, default `off`). Recorded at head
  `0022_strategy_creator`: the daemon-free phase passed, the Compose phases were skipped
  for the missing daemon and the application phases were replayed on a host Postgres —
  see [docs/evidence/compose-drill/README.md](docs/evidence/compose-drill/README.md) and
  [RUNBOOK §12.9](docs/RUNBOOK.md#129-compose-drill).

- **An agent spends from a capped ledger bucket (PAPER).** An agent key's orders now draw
  only from the cash its owner set aside for that agent, and the cap is **per agent**
  (keyed on the key id), not per workspace. The bucket is not a balance: `agent_buckets`
  holds the cap and `ledger_entries.bucket_id` attributes cash legs, so what an agent has
  deployed is `-(sum of attributed cash legs)` replayed from the journal. An order that
  would take the deployment past the cap is refused `AGENT_BUCKET_EXCEEDED` **before the
  market read and the quote**, with the cap, deployment, available room and worst case in
  dollars on the reason. The gate is entry-only: lowering a cap below what is deployed
  stops new buys and never refuses a sell, because a cap may not trap a position — the exit
  returns cash and brings the deployment back inside it. The fill fee counts as deployment.
  An agent-created strategy resolves to its creator's bucket, so wrapping automation in a
  strategy does not escape the cap; a person's order draws from no bucket. A cash leg is
  attributed to the bucket that **owns the position it settles**, never to whoever placed
  the order: a person closing an agent's position returns the agent's cash, and an agent
  selling a position no bucket owns is credited nothing. An agent with no
  cap has no bucket limit, which is the unchanged behaviour. Only a person, and only the
  agent's own owner, may set a cap — an agent key is `403 AGENT_BUCKET_REQUIRES_PERSON` —
  and an unreadable bucket state refuses `AGENT_BUCKET_UNREADABLE` rather than reading as
  unlimited. Approval is not a bypass: approving re-enters `place_order`, so the bucket gate
  runs again. New routes: `GET /api/v1/agent/buckets`, `GET /api/v1/agent/buckets/{agent_id}`
  and `PUT /api/v1/agent/buckets/{agent_id}`. Migration `0024_agent_buckets` is additive,
  sitting on `0022_strategy_creator`; nothing is backfilled.
  agent's own owner, may set a cap — an agent key is `403 AGENT_BUCKET_REQUIRES_PERSON`,
  and a cap for an id with no minted key is `404 AGENT_BUCKET_UNKNOWN`, so nobody can
  pre-set one — and an unreadable bucket state refuses `AGENT_BUCKET_UNREADABLE` rather than
  reading as unlimited. Approval is not a bypass: approving re-enters `place_order`, so the
  bucket gate runs again. New routes: `GET /api/v1/agent/buckets`,
  `GET /api/v1/agent/buckets/{agent_id}` and `PUT /api/v1/agent/buckets/{agent_id}`.
  Migration `0023_agent_buckets` is additive, sitting on `0022_strategy_creator`; nothing
  is backfilled, and `cap_usd` keeps the exact-decimal type on both backends (`NUMERIC` on
  Postgres, `TEXT` on SQLite, whose `NUMERIC` is a lossy `REAL`). Recorded as ADR-0044.
- **A tested backup: scripted, idempotent, and restored with a measured recovery time
  (PAPER).** `python -m tools.ops` adds `backup`, `restore`, `verify`, `rehearse` and
  `drop`. A backup writes the `pg_dump` and a manifest that records the dump's SHA-256 plus
  a row digest of every table, read from the **same exported snapshot**; a second run on an
  unchanged source reuses the verified dump instead of writing a second copy, and a changed
  source always gets a new one. `restore` rebuilds a freshly created database (its name must
  contain `test`, `scratch` or `_ci`, the same rule `tools/check-migrations.sh` applies),
  then requires every ledger table to match the manifest row-for-row and the API's own
  reconciliation report to be `ok: true`; a short restore fails with the table and the
  difference named and exits `1`. `rehearse` runs the whole incident — build a source
  database through the real paper order path, back it up, **drop it**, restore into a new
  database, verify — and records the elapsed recovery time. The first measured drill on
  Postgres 16 restored 33 ledger entries and 7 fills in 0.54–7.44 s across five idle runs and is
  recorded in [docs/evidence/release-gate/backup-restore-rehearsal.md](docs/evidence/release-gate/backup-restore-rehearsal.md).
  [RUNBOOK §8](docs/RUNBOOK.md#8-restore-drill--disaster-recovery) is the procedure, with a
  table for what to do when a restore comes back short; [INFRA §7](docs/INFRA.md#7-storage-backup-and-restore)
  is the deployment contract. Docker Compose was not exercised (no daemon on this host).
- **Trade policy has one surface, and a strategy may carry its own profile (PAPER).**
  `GET /api/v1/trade-policy` serves the five sizing fields the order gate reads
  (`min_order_usd`, `max_order_usd`, `max_order_pct_of_equity`, `per_token_cap_usd`,
  `max_slippage_bps`) with each value, range and description, the three `low`/`mid`/`high`
  profiles, the active profile, and every strategy's effective policy. The values come
  from the same `TRADE_RISK_PROFILES` registry and are checked by the same
  `size_reasons` helper the order gate calls, so the page cannot show a limit the gate
  would not apply. `GET /api/v1/trade-policy/preview` returns the server's sizing verdict
  for one proposed buy, including the lower of the absolute and percent-of-equity caps
  (`effective_max_usd`) and the stable codes `SIZE_BELOW_MIN`, `SIZE_ABOVE_MAX` and
  `EQUITY_UNKNOWN`. `PUT /api/v1/trade-policy/strategies/{id}` sets or clears a
  per-strategy profile; null inherits the deployment default, the engine passes the
  strategy's profile into the same `OrderRequest` the order gate resolves, and a change
  that loosens a fund-affecting limit is refused as `RISK_ACK_REQUIRED` unless the caller
  acknowledges it. Every write appends a `TRADE_POLICY_UPDATED` entry to the strategy's
  run log. The new `/settings/trade-policy` page renders the profiles and fields with
  their range and description, shows each strategy's effective profile and any sizing the
  profile would refuse, discloses a loosening inline, and shows the server's verdict
  (never a browser-calculated one). Migration `0023_strategy_risk_profile` adds one
  nullable `strategies.risk_profile` column and is additive.
- **Ledger hardening: exact minor-unit money, zero drift, and a tamper-evident tape
  (PAPER).** The ledger now has one documented money policy: USD is written as an
  integer number of 1e-8 minor units, computed values (derived notionals, bps fees, cost
  bases, partial-sell proceeds, the cost preview's worst case) are rounded half-even once
  at the ledger boundary, and explicit sub-minor values or floats fail closed with
  `SubQuantumError` / `FloatMoneyError` instead of being silently adjusted. Every
  conversion, product and sum derives its decimal precision from its operands
  (`exact_product` for a multiplication, `exact_sum` for a sum); the ambient 28-digit
  default is never trusted, so a notional with more digits than that converts exactly
  instead of rounding a minor unit away — a bare `quantity * price` rounds *before* the
  quantize and loses thirteen minor units at 22 integer digits. A venue receipt is the
  same: `journal_from_fill` quantizes its notional and fee once, so a partial fill whose
  notional is a repeating-decimal division result is journaled instead of crashing the
  pipeline after the money already moved. A journal group balances to exactly zero
  minor units with no tolerance, and the reconciliation read model compares money as
  exact integers — a persisted row off the quantum is reported, never compared at a
  coarser scale. The ordered tape gains a chained SHA-256 seal (`seal_entries` /
  `verify_seal`) over canonical JSON (`ezchain.ledger/v2`) that covers group, timestamp,
  wallet, agent bucket and actor, so no two distinct entries can serialize alike, plus a
  canonical `replay_balances`; changing any entry changes the head and the same tape
  always replays the same ledger. **The bps fee quantum moves from 1e-6 to 1e-8, so some
  fees previously journaled under the old rule change — and not only dust:** any fee
  whose exact `notional * fee_bps / 10_000` carries more than six decimals moves (30 bps of
  `0.000412` was `0.000001` and is now `0.00000124`; 30 bps of `0.0000033333` was
  `0.000000` and is now `0.00000001`). A fee already on a whole micro-dollar is unchanged
  (`0.30` stays `0.30`), and existing rows are not rewritten (the ledger is append-only).
  The worked table is in `docs/LEDGER.md` §2.1. The
  policy and the bank-style control matrix (double-entry completeness, reconciliation,
  immutability evidence and replay determinism implemented; period locks, on-chain
  verification with quarantine, the forensic audit command and — because no such path
  exists yet — a withdrawal/transfer journal, still open under GH-155) live in
  `docs/LEDGER.md` (ADR-0046).
- **Agent orders wait for a person, per user (PAPER).** Automation is now a per-user
  setting: `manual` (the default) holds every agent order in a durable approval queue,
  and `full_auto` executes it with no approval. `full_auto` requires acknowledging a
  plain-language risk disclosure, persisted with the user, the disclosure version and the
  timestamp. An approval has one lifecycle — `pending`, `approved`, `rejected`,
  `expired`, `superseded`, `executed`, `failed` — and every state names its next action.
  Only a person may approve or reject (an agent key is refused with
  `APPROVAL_REQUIRES_PERSON`), and the approver reads the server's own risk evidence, not
  agent text. Approving re-enters the one execution path with the stored intent, so the
  order keeps its original id and idempotency key and runs
  `Intent → RiskDecision → Quote → Order → Fill → Journal` like any other; a rejection
  refuses it with the person's reason. A pending approval expires after five minutes
  (`EZCHAIN_APPROVAL_TTL_SECONDS`), the queue survives a restart, and an unreadable queue
  or unreadable intent refuses closed with a reason code. New routes:
  `GET /api/v1/paper/approvals` and its approve/reject POSTs, `GET/PUT /api/v1/paper/automation`; the MCP order
  tool returns `approval_id` and `approval_status`, and `ezchain_list_approvals` /
  `ezchain_get_automation` expose the queue read-only. Migration `0021_approvals` is additive, sitting on `0020_market_events`.
- **The ops alerts read real state (GH-27).** `/metrics` now emits the four families
  `infra/prometheus/alerts.yml` alerts on, each sampled from live state on the scrape:
  `ezchain_source_freshness_seconds` (newest persisted observation per `source` and
  `source_class`, classified by the same `FreshnessPolicy` the order gate applies, with the
  matching `ezchain_source_freshness_budget_seconds`), `ezchain_breaker_state` per
  `provider` (0 closed, 1 half-open, 2 open, read from the live `CircuitBreaker`),
  `ezchain_queue_depth` (waiting callers on the bounded provider budgets and unpublished
  `market_outbox` rows) with the queue's own configured bound beside it as
  `ezchain_queue_capacity`, and `ezchain_ledger_drift_entries` (failing reconciliation
  checks). The alerts file names exactly these metrics and labels, and gains `SourceStale`
  (age past the class's own budget), `SourceFreshnessUnknown` (the `NaN` age of a
  clock-faulted source, which `>` and `absent()` both miss), `CircuitBreakerOpen`,
  `CircuitBreakerHalfOpenTooLong`, `ProviderQueueSaturated` (depth at the queue's emitted
  bound — a provider budget refuses a caller at `max_queue`, so the old `> 100` could never
  fire), `QueueDepthHigh`, `LedgerDrift`, plus an `absent(...)` guard per family so a metric
  that stops being emitted raises a warning instead of leaving a green board; each guard
  is conjoined with the signal that owns the outage (`up == 1` for the DB-independent HTTP
  counter, `ezchain_up == 1` for the four ops families, which are omitted exactly when the
  database is unreadable) so one outage pages once instead of every family.
  Because the four families read the database, an unreachable database omits them and
  reports `ezchain_up 0` rather than a confident zero. `/metrics` is served to a loopback
  client or to a request carrying the deployment token; it is never published by the edge.

- **One stable reason-code taxonomy, and a guard that keeps it honest (GH-28).**
  `ezchain_core.reason_codes` now holds one `ReasonSpec` per failure that can block or move
  money: 254 codes across 17 categories, each with its category, emitting layer, source
  module, operator summary, display message, HTTP status, retryable flag and severity. The
  older registries are derived from it rather than copied — `RISK_REASON_MESSAGES`,
  `VAULT_REASONS` and `BINDING_REASONS` are built from the single registry — so a message
  or a membership test has exactly one home, and the API imports the codes from there
  instead of re-typing ~20 literals. `docs/REASON-CODES.md` enumerates every code with its
  meaning and maps each to the `Intent`/`Order` state it explains and to the surface the web
  renders. The stability promise is explicit: a code's string and meaning are permanent, its
  message is not, and callers compare on `code`. `tests/test_reason_codes.py` is the drift
  guard: it scans the AST for every shape this project emits a code through and fails when a
  code is emitted without a row, when a row names a code nothing emits, when a row is
  missing from the document, or when the document lists a code the registry does not
  define. The audit it enabled found and fixed a missing message (`MISSING_RISK_INPUTS`),
  removed three homes for one spelling (`SNAPSHOT_STALE`) and kept the codes that only look
  duplicated (`KILL_SWITCH_ARMED` vs `KILL_SWITCH_ACTIVE`, `NO_ROUTE` vs `NO_SELL_ROUTE` vs
  `EXIT_NO_ROUTE`) with the difference documented. Refusals themselves are unchanged; only
  the vocabulary moved. Recorded as ADR-0043.
  the vocabulary moved. Recorded as ADR-0042.
- **Custody is the user's, and the vault keeps keys from everyone else (PAPER).** Keys are
  added at runtime by the person who owns them, encrypted at rest under that user's
  credential, and used only for that user's orders. `ezchain_core.vault` owns the contract:
  a `KeyHandle` (opaque id, owner, custody tier, chain, public address, public-key SHA-256
  fingerprint) and a `Vault.sign(prepared, handle, owner=...)` that returns a
  `VaultSignature` and has no operation — and no field — a key, seed or passphrase could
  travel in. Custody tiers are `local_vault`, `hardware` (a device, one option among
  several, not the only path) and `watch` (never signs). `services/executor` implements a
  vendor-agnostic `HardwareSignerVault` over a `SignerTransport`, so a USB device, a local
  daemon or a remote signer is interchangeable and no vendor SDK is a dependency. Fail
  closed: an unreachable signer, a declined approval, an unknown handle, another user's
  handle, a locked signer, a watch-only handle, a device answering for another key or a
  broken transport each produce no signature and one typed `VAULT_*` code; another user's
  handle refuses exactly like an unknown one. Automation is a per-user `AutomationSetting`:
  `manual` is the approval queue and `full_auto` cannot be constructed without the opt-in
  risk disclosure for that same user, with the key-add disclosure recorded beside it. An
  intent that names an automation runs unattended, so the pipeline resolves that user's
  setting and refuses with `AUTOMATION_CONSENT_REQUIRED` when there is none, when it belongs
  to another user or when the tier still waits for per-order approval — before any order
  exists. Live also requires custody, not just a signing boundary: a pipeline whose mode is
  not paper refuses a signer with no signable per-user handle (`VAULT_BOUNDARY_REQUIRED`)
  before the venue, and a `handle` that is present but not a `KeyHandle` is refused on the
  same code instead of raising. The order's principal travels on the intent and into the
  approval, so the pipeline compares it with the handle's owner before any signer runs: one
  executor instance cannot sign user B's order with user A's key (`CUSTODY_OWNER_MISMATCH`),
  and `VaultTransactionSigner` no longer takes a caller-asserted `owner`. Paper runs
  unchanged with the fake venue. Recorded as ADR-0040.
- **Market observations persist to Postgres, with retention and an outbox (GH-26).**
  Revision `0020_market_events` adds `market_events` and `market_outbox`, forward-only and
  additive. `market_events` is one row per `ezchain_core.MarketEvent` keyed by the contract's
  own idempotency identity `(source_name, pair, source_observed_at)` — the triple replay
  dedupes on — so a retried write cannot duplicate an observation, and
  `ezchain_ingest.store` returns the same `MarketEvent` values a read model already knows
  how to age. One `market_outbox` row is appended in the same transaction, so a consumer is
  never told about a write that rolled back; an unpublished row is never pruned.
  `ezchain_ingest.retention` holds the two windows in one validated place (raw 7–30 days,
  1-minute candles a year) and prunes them through `python -m ezchain_ingest`, a dry run by
  default. The JSONL recording stays the replay input. When the server has `timescaledb`
  installed (or this role may install it), `market_events` is additionally converted to a
  hypertable partitioned on its source timestamp; an installable-but-forbidden extension is
  a clean fall-back, and on the shipped plain `postgres:16-alpine` the tables are ordinary
  and every guarantee above still holds. Retention, backup and restore are documented in
  `docs/RUNBOOK.md` §12.8.
- **The executor signs only the intent that was approved (PAPER).** A venue adapter now
  receives an immutable `ApprovedIntent` (chain, cluster, mint, side, amount, minimum
  output, recipient, program id, idempotency key) and returns bytes; it is not handed the
  order or the quote. The execution pipeline itself decodes those bytes and compares every
  field with the approval before any signer runs, so a substitute or buggy signer cannot
  disarm the binding — a swapped mint, inflated amount, changed recipient, foreign
  program, unexpected cluster, wrong side, lowered output floor or replaced idempotency
  key refuses with its own `TRANSACTION_*` code and no signature. The signature that comes
  back must carry that same approval and cover the bytes that were bound
  (`TRANSACTION_APPROVAL_MISMATCH`, `TRANSACTION_DIGEST_MISMATCH`), and the signed
  payload's SHA-256 digest travels through submission so a receipt that does not echo it is
  refused and never journaled. A pipeline in a mode other than paper refuses an unsigned
  submit (`SIGNING_BOUNDARY_REQUIRED`) before the venue is called. The signer and key ring
  stay in `services/executor`; the fake venue is the signing boundary for tests.
- **A self-hosting guide for a server the operator owns.** `docs/SELF-HOSTING.md` covers
  server sizing, the one-command installer and its verify-before-extract flow, firewall
  and TLS placement, the PAPER-only stack, where the generated secrets live, rerun and
  upgrade behaviour, backup and restore, and the shared-origin trust model. It states
  plainly that the project never holds, sees or signs with trading keys, that nobody
  should give anyone access to a server holding keys, and that live mode and its key path
  are not available yet.

- **One execution pipeline from intent to journal (PAPER).** `services/executor` now owns
  the single `Intent → RiskDecision → Quote → Order → Fill → Journal` path against a venue
  behind the core `Venue` protocol, with the typed stages in `ezchain_core.execution`.
  Paper, testnet and live run the same runner; only the venue adapter and the custodian
  differ. It fails closed on money (no snapshot → no buy, no quote → no order, stale quote
  → denied, unreadable kill switch → refused), dedupes duplicate intents to one order and
  one fill, sizes a reduce-only exit to the held position, and books the journal from the
  venue receipt through an append-only sink. A fake venue covers a fill, a rejection, a
  timeout, a partial fill and a no-quote in the acceptance suite.

### Changed

- **The review a pull request needs is now decided from its diff, not from a label
  (ops).** `tools/check_reviews.py` classifies a diff as money-path when it touches
  `packages/core-py/`, `apps/api/alembic/`, `services/engine/`, `services/executor/` or
  `packages/adapters/`, and requires two distinct approvers there and one everywhere else.
  An approver is one GitHub login — an `APPROVED` review or a maintainer comment whose line
  begins with `approved` — so a reviewer who comments twice is still one reviewer, and a
  bot login is none. An unreadable thread exits `1`; the merge gate refuses on any
  non-zero exit, so an outage cannot read as consent. The gate itself now calls the
  checker for every PR instead of grepping comment bodies for "approved". `0xJ1nn` is
  currently the only reviewing account, so a money-path PR is refused until a second
  account with write access approves it; the review rule says exactly that.

- **The dependency set is pinned, hashed, audited and reproducible (security).** The three
  Python range files now have generated locks — `requirements.lock` (43 pins),
  `requirements-runtime.lock` (31) and `requirements-keyring.lock` (9) — each entry an exact
  version with `sha256` for every artifact; the dev setup and the API image install them
  with `--require-hashes`, and `pnpm-lock.yaml` carries an `integrity` hash per resolution.
  `tools/check_pins.py --fast` is step 6 of `tools/ci.sh` and fails on a range its pin no
  longer satisfies, an unhashed pin, or a Node resolution without integrity; its `--full`
  path installs a lock into a fresh venv and fails on any drift, and `--full --offline`
  does the same from a wheelhouse with no network. `tools/audit_pins.py` exits 1 on an
  advisory that is not allowlisted with a written reason and exits 2 (never 0) when the
  audit could not run. Both Dockerfiles now name their base image by manifest-list digest
  with the tag it came from in a comment, and the gate refuses a bare `FROM` or a digest
  with no tag. Every dependency a package pyproject declares must be pinned; the one that
  cannot be — the firehose extra's git tag — is named with its reason in
  `tools/pins/unpinned.txt` instead of being given an invented version.
  `pnpm.overrides` moves the transitive `postcss` inside `next` from
  8.4.31 to 8.5.33, which clears two high and two moderate advisories. The update ritual,
  the re-audit cadence and the honest list of what was not verified are in
  [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) and
  [docs/evidence/dependencies/pins.md](docs/evidence/dependencies/pins.md).

- **The live pump.fun source is an opt-in extra, so the API image stays free of it
  (ingest).** `pumpfun-firehose` was pinned in `requirements.txt` and
  `requirements-runtime.txt`, which made every consumer — the API image included — install a
  package it never imports. The adapter duck-types its events, so the dependency now lives
  only in `ezchain-ingest`'s `firehose` extra (`pip install "ezchain-ingest[firehose]"`),
  pinned to the firehose repository's `v0.5.0` release tag rather than a pull-request head.
  `ezchain_ingest` imports and the retention CLI runs with no `pumpfire` installed; the
  live `FirehoseSource` imports it on first construction and names the extra when it is
  missing. The firehose fixture tests skip when the extra is absent.

- **Owner history pages past the newest slice (api).** `GET /paper/orders`,
  `GET /paper/fills` and `GET /paper/ledger` accepted only `limit`, so the newest 200/500
  rows were all an owner could ever read back. All three now accept `offset` alongside
  `limit`; orders and fills break a `created_at` tie by id so pages neither overlap nor
  skip a row, and the ledger pages on its unique `seq`.

- **An order may name any defined risk profile (api).** `POST /paper/orders` used to
  accept a profile only when it equalled the deployment's, so the client offered a choice
  the server refused. Any of `low`/`mid`/`high` now shapes that order's gates; the
  deployment profile is only the default when the request names none, and an unknown
  name is still `PROFILE_UNKNOWN`. The profile the owner chose owns its own order bound —
  `high` refuses an order above $250 — and its percent-of-equity, per-token and slippage
  policy applies with it. The deployment's `max_order_usd` is the ceiling only for an
  order no profile shapes; it is never `min()`-combined with a profile, so choosing a
  profile neither silently widens the preset nor shrinks a ceiling above it.
  `GET /paper/limits` resolves `max_order_usd` through the same function, so the number
  the UI shows is the one the order gate enforces.

- **A strategy's profile is enforced, not advisory (api).** The order gate read the
  requested profile from the payload only, so an order naming a strategy pinned to `low`
  could still be placed at `high` through the route or a direct `paper.place_order` call.
  Precedence is now decided once, in `paper.resolve_order_profile`: the strategy row's
  profile is the bound, a per-order `risk_profile` may only tighten it, and
  `settings.trade_risk_profile` is the default when neither names one. A looser per-order
  profile on an entry is refused as `PROFILE_LOOSENS_STRATEGY` (a stored rejection on the
  order row, not an HTTP error); a sell is exempt because the bound is an entry gate. A
  strategy with no profile still follows the deployment settings.

- **Opting into a profile is measured against the deployment ceiling (api).** A change was
  compared to "no profile", which read as the fewest gates, so a strategy with no profile
  could take `high` ($250) over a deployment capped at $100 per order with no
  acknowledgement. The loosening test now compares the enforced per-order ceiling, with
  `None` meaning the deployment's own `max_order_usd`, so a profile that admits a larger
  order needs `RISK_ACK_REQUIRED`. Every other profile field only adds a gate (a minimum, a
  percent-of-equity ceiling, a per-token cap), and `max_position_usd` /
  `max_price_impact_pct` keep applying beside a profile, so neither is widened by one. The
  `TRADE_POLICY_UPDATED` audit entry now records the stored override before and after, both
  effective profiles, the principal and whether the loosening was acknowledged. The
  settings page mirrors the same rule and asks for the acknowledgement when it cannot prove
  a change only tightens.

- **A page offset is bounded (api).** `GET /paper/orders`, `GET /paper/fills` and
  `GET /paper/ledger` accept `offset` up to 10000; a larger value is `422`. The newest
  page and every page the UI offers stay reachable, and a paging client cannot ask the
  database to skip an unbounded row count.

- **The kill-switch GUI releases in one step (web).** The Risk card and the top-bar
  control required a non-blank reason before either direction, so releasing — the
  direction that gives the owner their trading back — was gated in the browser while the
  API accepts an optional reason in both. Arming still asks for a note as bookkeeping;
  releasing sends at once, and a blank reason is sent as `null`.

- **Run-now works on a paused strategy (web).** The list disabled the control whenever a
  strategy was paused, hiding the API's manual cycle. It stays enabled and is labelled
  "Run one cycle (manual)": one cycle runs, the strategy stays paused, and resuming is
  still what re-enables the scheduler.

- **Activity pages its orders and fills (web).** The ledger view read the newest 100 rows
  with no way forward and now carries Prev/Next for its orders and fills tables, using
  independent offsets that the API bounds. `getPaperOrders`/`getPaperFills` send `offset`
  in live mode and slice the same way in fixture mode.

- **A manual run is not a scheduled tick (api).** "Run now" on a paused strategy used to
  refuse with `409 STRATEGY_PAUSED`. The pause now gates automatic scheduling only: an
  explicit owner request runs exactly one cycle (even inside its interval), and the
  strategy stays paused, so the scheduler keeps skipping it. Resuming separately is still
  what re-enables scheduling.

- **The kill switch arms and releases symmetrically (api).** Releasing required a reason
  while arming did not, gating the direction that gives the owner their trading back. Both
  directions are now one step with an optional reason, which is stored when supplied; the
  admin scope and bearer requirement are unchanged.

- **The topbar kill switch follows the persisted state instead of the page snapshot
  (web).** The shell read the flag once when a page rendered, so arming or releasing
  from the Risk page left the topbar showing the state it had loaded with, and the two
  controls could disagree. Both controls now read the same client store: the mutation
  response from either one updates the other in place, with no reload. The confirmation
  names the scopes the API returned after the change, and when the API returns no state
  the launcher says UNKNOWN, names no scope and promises no action it cannot know.

- **Market read models carry the contract's source and read-time age.** `GET
  /api/v1/markets` rows, `GET /api/v1/markets/stored` rows and the token header now report
  provenance from the one `MarketEvent` contract instead of whatever the adapter answered.
  Rows gain `age_seconds` and `stale`, both derived from the row's `SourceRef` against the
  read clock, plus a structured `source` object on the stored list (it was a bare name).
  The token header keeps its boolean `stale` but no longer trusts the adapter's flag, and
  gains `age_seconds`. A row whose persisted source is blank or `unknown` has no
  observation behind it, so `source`, `age_seconds` and `stale` are all `null` on the
  stored list rather than a fresh-looking zero; a token with no source reports `stale:
  false` and a null age. PnL is still replayed from the ledger, never recomputed here.

- **There is one market event, and the pump.fun firehose adapter emits it.** The adapter
  no longer defines its own `MarketEvent`; `normalize_firehose_event` returns a
  `FirehoseEvent` carrying the core `ezchain_core.MarketEvent` observation plus this
  wire's pump.fun extras (kind, signature, slot, token metadata), and its `to_dict`
  composes the contract's serialiser. Contract fields are read under the contract's names
  (`pair`, `price`, `size`, `direction`, `units`, `source`, `observed_at`) rather than
  `mint`/`price_sol`/`size_sol`/`side`; `mint` remains in the serialised body as the wire
  alias. **The serialised snapshot body no longer contains `side`, `price_sol` or
  `size_sol`; consumers must read `direction`, `price` and `size` instead.** A firehose
  observation now records and replays through `services/ingest` unchanged, with age derived
  from the reader's clock.
- **A stale source fails closed and raises one alert per transition (DATA).** Freshness is
  now a per-source-class policy (`ezchain_core.freshness`: `mark`, `quote`, `candle`,
  `feed`) that classifies a read as `fresh`, `stale`, `unknown` or `future`, and only a
  fresh read prices. The mark path had a hole: `TokenSnapshot.stale` was hardcoded `False`
  in every production constructor, so `SNAPSHOT_STALE` could only fire from a test. The
  budgets from `EZCHAIN_MAX_*_AGE_SECONDS` now reach every snapshot producer (order path,
  markets, graph, candles, market monitor) and the order gate, so `stale` is a real age.
  The vocabulary is one per `MarkStatus`: an old observation is `stale` with
  `SNAPSHOT_STALE`; a timestamp beyond the tolerated skew is the contract's `unknown` clock
  fault with `MARK_TIMESTAMP_FUTURE`, never mapped onto a stale reason. An entry from a
  stale mark is a persisted `SNAPSHOT_STALE` rejection row; a transient route failure still
  raises without claiming the idempotency key. A reduce-only exit is never trapped: it sizes
  from the held quantity, prices from a fresh venue quote on a venue chain, and settles at
  the last observed mark on a `paper_mark`-only chain — while every stale mark stays out of
  equity, market value and unrealized PnL (the account is incomplete, never stale-priced).
  Adapter caches no longer re-stamp a cached payload with the read time, so a
  15-second-old answer keeps its real age. A source that goes stale raises `provider_stale`
  once per transition, keyed `(chain, token, kind)` and drained into `GET /paper/alerts`
  through a bounded queue; the transition state is in memory, so a restart re-raises once
  per process. Tests cover the exact budget edge, stale-on-read, stale-mark exits on both
  chain kinds, a persisted entry refusal, and recovery.

- **Paper wallet balances are exact and `GET /paper/wallets` only reads (PAPER).** Wallet
  cash now comes from the same Python `Decimal` replay that computes the account's cash,
  bucketed per wallet in one pass, instead of a SQL `SUM` over the cash account. SQLite
  stores money as TEXT, so that sum coerced every row to REAL and the wallets drifted from
  the account around the 13th decimal place; a seeded random-walk property test now proves
  `sum(wallet.balance_usd) == replay.cash` after every step. The wallet route no longer
  declares wallets — they are seeded at boot and on order placement — so a GET cannot
  write. Cash or positions whose wallet row is missing stay visible in `by_wallet`'s
  `unallocated` row instead of disappearing from the total. A buy through
  `POST /paper/orders` on a chain without a wallet is refused with the new
  `WALLET_UNKNOWN` reason code before a quote (a wallet that does not settle in the
  ledger asset is refused with `SETTLEMENT_ASSET_UNKNOWN`); a sell is never refused for
  it and settles to the settlement wallet. Decision recorded in ADR-0032.

### Fixed

- **The stored markets page is a bounded read (GH-104).** `GET /api/v1/markets/stored`
  fetched up to 100,000 rows, filtered them in Python and sliced a page out of the result,
  so one page view read tens of megabytes once a scan had stored a few thousand tokens. The
  chain, dex, liquidity, volume, 24h change and pair-age filters are now SQL predicates, the
  page is a `LIMIT`/`OFFSET` or keyset statement on the same anchor the cursor already
  carried, and `total` plus each filter's unknown count come back as one aggregate row
  instead of being counted row by row. The cursor's encoding and its filter-match refusals
  are unchanged, and an anchor that is no longer in the filtered set is refused rather than
  resuming from a different row. Unknown liquidity, volume and change are still excluded
  from a filter and counted under `unknown_excluded`, never compared as zero. Migration
  `0026_market_stored_order` adds the two expression indexes the ordering needs
  (`liquidity_usd IS NULL, liquidity_usd DESC, observed_at DESC, id DESC`, once globally and
  once led by `chain`); the cost is two index entries per upserted observation.
- **The executor honours the kill switch at sign time, before the key is used (PAPER/GH-227).**
  The pipeline read the switch before the venue, after the quote and once after the
  signature, so an arm that landed while the unsigned transaction was being built was
  obeyed only by discarding a signature the signer had already produced. The read now also
  runs after the decoded transaction is verified and immediately before the signer is
  called, so an intent already in the pipeline at the moment of arming is refused with
  `KILL_SWITCH_ACTIVE` (or `KILL_SWITCH_UNAVAILABLE` when the state cannot be read) without
  a signature existing at all. The gate sits in the pipeline rather than in the signer, so a
  signer that consults nothing cannot disarm it, and it stays entry-only: a reduce-only exit
  re-bound against the held position still signs and settles. The paper order service is
  unchanged, so manual paper orders behave exactly as before. Decision recorded in ADR-0045.
- **An agent key reads its own bucket and no other.** `GET /api/v1/agent/buckets` and the
  per-agent route answered every capped agent to any caller holding a `read` scope, so one
  compromised key could map the whole desk's cap and deployment before sizing a trade. The
  read is now scoped to the authenticated principal: a person still sees every capped agent,
  and an agent key sees one row — its own. Another agent's id answers `404
  AGENT_BUCKET_UNKNOWN`, deliberately the same answer as an id that was never minted, so the
  refusal does not disclose that the neighbour exists. The route is also read as the caller
  rather than anonymously when a credential is supplied; an absent one still reads the
  workspace view, so a self-hosted deployment without a token is unchanged. Found by the
  prompt-injection suite, which now fails if the scope is removed (`docs/PROMPT-INJECTION.md`).

- **One decision window yields one strategy run and one execution (GH-129).** A strategy's
  interval gate is read from `strategies.last_run_at` before anything is committed, so two
  evaluators of one strategy — two scheduler ticks, an inline tick and a manual run, or a
  process restarted while still holding a row that believes `last_run_at` is null — could
  both clear it and both decide. The order idempotency key collapsed the fill, so no extra
  money moved, but `strategy_runs` reported two decisions for one order and a second
  evaluation's reasoning was logged as though it had run. The run insert is now the claim:
  `strategy_runs.decision_window` names the interval bucket and the unique
  `(strategy_id, decision_window)` pair lets exactly one evaluator commit it, before the
  order is placed. The evaluator that loses the claim never reaches the executor and
  reports the winner's record instead of its own; `last_run_at` moves in the claim's
  transaction, so a claim that did not commit consumed nothing. A row that consumes no
  interval — `INTERVAL_NOT_ELAPSED`, `MARKET_DATA_UNAVAILABLE` — leaves the window null and
  stays retryable inside it, a fail-closed refusal (`KILL_SWITCH_ACTIVE`,
  `ORDER_REJECTED`, `EXECUTION_FAILED`, `ORDER_EXECUTOR_UNAVAILABLE`) releases the claim it
  took and restores `last_run_at`, and a wait keeps it because the wait is the window's
  decision. `RunResult.amount_usd` is `None` for a caller that lost the window: the log
  holds no resolved size for it, and an unknown amount is not zero. Reconciliation gains
  `strategy.runs_linked`, which reports a live strategy's order that no run row names (a
  crash between the order and the log) and treats several rows for one released window as
  the log working. Migration `0025_strategy_run_window` is additive on
  `0024_agent_buckets`, backfills nothing, and preserves the table's indexes through the
  SQLite batch rebuild. Decision recorded in ADR-0046.

- **Discovery claims only the coverage it has, and labels trending by its true scope
  (GH-119).** Solana had no entry in `SEED_TOKENS`, so its discovery depended on the
  promotional profile/boost/takeover feeds while `chain=all` looked like a seeded scan of
  every advertised chain. Solana now carries the canonical wrapped-SOL, USDC, BONK and JUP
  SPL mints, so an empty hint feed still returns Solana rows and every registered chain is
  asked about directly. Coverage gained `no_seeds` for a chain with no seed or hint address:
  nothing was requested, so its population is unknown, not `no_pairs` (which keeps its true
  meaning, the provider was asked and returned nothing). The market monitor no longer
  records such a chain as an empty observation or a successful scan, and `chains_scanned`
  does not count it. Ordering is named per its real scope: an all-chain browse is
  `per_chain_round_robin`, a feed-wide search is `global_sort`, and a single-chain read is
  `per_chain_sort`; the markets page badge/footer and the dashboard trending strip say so
  instead of calling a within-chain ranking global. Coverage also exposes `timeout` in the
  API shape instead of failing serialization. The markets empty state branches on that
  coverage: a chain with no discovery seeds is labelled NO_SEEDS and says nothing was
  requested (unknown, not an empty result), while a genuine empty feed keeps EMPTY_RESULT.
  A `timeout` coverage entry is recorded as a failed attempt with its own "all-chain probe
  timed out" reason, so the overview reports error instead of a successful empty `no_data`.
- **The risk dashboard reads a mark's freshness from the server, not from a 60s rule
  (GH-115).** `/risk` re-derived stale/fresh from `source.observed_at` with a client-side
  `STALE_AFTER_SECONDS = 60`, while the API ages the mark with the configured
  `max_mark_age_seconds`; a mark fresh to the page could be stale to the order gate, and a
  stale mark (whose price the server withholds) was counted as an unknown mark. The page now
  labels and counts every row from `PositionView.mark_status` and `mark_age_seconds`, and
  the unknown count uses `mark_status == "unknown"` so a withheld stale price is not
  reported as a missing one. The web fixtures carry the server's verdict explicitly instead
  of computing it from an age, and one row demonstrates the divergence (45s old, server
  says stale). ARCHITECTURE §4.5 now names `mark_age_seconds` as the field on the wire.
- **The approval gate follows the automation, not the actor label (PAPER).** An agent key
  with `trade` could create a strategy and run it with no approval, because every
  `strategy_id` resolved to `ACTOR_STRATEGY` and the gate only looked at `ACTOR_AGENT`.
  Strategies now record their creating principal (`0022_strategy_creator`); an
  agent-created strategy is gated like a direct agent order, a person-created one is not,
  and unknown provenance fails closed. The tier and its consent are bound to the ordering
  principal's owner instead of `workspace_id`, so user A's `full_auto` does not authorize
  user B's agent orders; a stored `full_auto` without its consent record refuses
  `AUTOMATION_CONSENT_REQUIRED` rather than being read as `manual`; and the queue-health
  probe rolls back a failed read so the typed `APPROVAL_STATE_UNREADABLE` refusal can
  still commit.
- **The dashboard risk card names the operator switch instead of calling it all risk
  (GH-132).** The card reported "Risk OPEN/HALTED · kill switch · strategy scope", while
  the risk page says an armed switch still lets exits settle and never touches a position.
  A reader could take "Risk OPEN" as "all new risk is allowed". The KPI is now "Kill
  switch" with the persisted state and the levels the API reports, and the risk panel
  shows one row per reported level (`global`, `strategy`) with what that level gates: the
  global level refuses every new entry before a quote, the strategy level holds
  strategy-attributed intents with `KILL_SWITCH_ACTIVE`. The card states that manual paper
  orders are entries, so a manual paper buy is refused while armed, and links to the risk
  page's "what it does not do" explanation. Both surfaces read the level names and the
  gating sentences from one module (`lib/kill-switch-copy.ts`), and the card follows the
  shell's kill-switch store, so arming from the topbar moves it without a reload. A read
  that returns no state renders UNKNOWN, and a read without `scopes` names no level
  instead of guessing both.

- **A quote timeout counts against the provider's breaker, and a cancelled market scan
  releases its half-open permit.** The router's attempt deadline cancels the inner quote,
  which reaches the provider as cancellation; the breaker recorded no failure for it, so a
  provider that hangs instead of erroring never opened and every order paid the full wait
  again. The router now tells the provider when a deadline it owns elapses
  (`record_timeout`), for both the entry quote and the mandatory full-size exit, and the
  circuit opens as it does for a 5xx. The market monitor's scans take the one half-open
  permit before probing and record an outcome only when the probe completes, so a scan
  cancelled mid-probe (shutdown, a superseded manual scan) held the permit for ever and
  every later scan was rejected as `circuit open`; `run_once` now releases the permit on
  cancellation. A cancelled call is still not a failure, and a `no route` answer still does
  not count.

- **The dashboard states the launches window and the execution mode it actually has
  (web).** The launches panel called its column "Age" next to the trending table's age and
  listed whatever the feed returned, including pairs born days earlier, so the "newest
  births" heading promised a window the query never applied. It now asks the API for pairs
  born inside a 24-hour window (`max_pair_age_minutes`, exposed as `LAUNCH_WINDOW_MINUTES`),
  labels the column "Pair age", and uses the pair-age formatter that marks a newborn pair.
  Pairs whose birth the source omits are excluded, not assumed newborn, and an empty window
  says so instead of being backfilled. The topbar mode chip was literal `PAPER`; it now
  reads the server-derived mode from `/healthz` (`mode.execution`) the way the kill-switch
  store reads its state, and renders UNKNOWN with the reason when the read fails or the
  payload carries no recognised mode — it never falls back to a guess. The equity KPI
  value no longer breaks mid-number at desktop widths (it takes a wider share of the band
  and does not wrap; the wrap breakpoints still apply).

- **Every mode claim on the dashboard comes from the one server read, and the equity tile
  is proven contained at phone widths (web).** The previous pass left the page deriving
  its mode badges from the data-source mode rather than the execution mode, so the equity
  composition could badge PAPER while the topbar chip said UNKNOWN, and its action row
  still rendered a literal PAPER beside FIXTURE. The page now reads the execution mode
  once, through the same `getExecutionMode` the chip uses, and every badge, the Mode KPI,
  the strip footer and the prose that names a mode render that value: UNKNOWN with the
  reason when the read fails or the API reports no mode, and no hardcoded mode display
  string anywhere on the page. The equity value is now proven contained rather than
  assumed: at 1440, 1200, 390 and 360 the glyph rect must sit inside its tile and the tile
  inside the band, measured on rects — the old `scrollWidth == clientWidth` check could
  never fail on a `nowrap` node. That proof found a real clip: the hero's unbounded
  `min-width: max-content` pushed its tile past the band, whose `overflow: hidden` cut the
  digits off, so the minimum is now capped at the band's width and the phone breakpoint
  scales the hero type to fit. The `UNKNOWN` chip case is gated on `EZCHAIN_WEB_MODE=live`
  like its sibling, so a fixture run no longer fails on an assertion it cannot satisfy.

- **The MCP server refuses writes without a verified scoped credential, from every entry
  point.** The deployment token is an admin principal, so an agent must never run with it.
  The startup probe already refused it, but the guard lived in the CLI: a server
  constructed directly, in a test or another host, could still open the write surface.
  `McpServer` now derives `allow_writes` from a credential it verified itself, so a
  directly-constructed server without one is read-only, and a named write tool returns
  `WRITES_DISABLED` with the operator instructions instead of running. The probe also
  classifies on the typed error code now: only `403 FORBIDDEN` means "authenticated,
  lacks admin", so a bare `403` — the web proxy's `CROSS_ORIGIN_DENIED`, a WAF rule — no
  longer opens writes for the deployment token.

- **An armed kill switch refuses every new entry, whoever places it (PAPER).** The order
  service checked the switch only for strategy-attributed orders, so a buy placed through
  the REST route, the MCP server or the web ticket — none of which carries a strategy —
  still filled while the switch was armed. The order service now refuses any buy with the
  new `KILL_SWITCH_ARMED` reason before the market read and the quote, and persists no fill
  or journal entry. Sells are never refused: an exit can only reduce risk, so reduce-only
  sells and stops still settle instead of trapping funds. The strategy level remains the
  narrower second layer in the engine (`KILL_SWITCH_ACTIVE`), and the switch endpoint now
  reports both levels (`scope: "global"`, `scopes: ["global", "strategy"]`). Decision
  recorded in ADR-0034.

- **The topbar describes only the market search it performs.** The field is
  labelled for a market symbol, name or address and submits to the Markets
  screener; a wallet, strategy or position term is treated as a market query
  and returns the screener's own empty result instead of implying a global
  search. The display-only "All chains" chip is removed from the topbar and the
  More page; the More page now explains that chain scope belongs to Markets,
  Launches and Positions, and links to Markets.

- **A market search no longer claims it scanned every chain.** The Markets
  footer describes a symbol, name or address query as a feed-wide market query,
  which is what the feed returns; the API reports no per-chain coverage for a
  search.

- **Protection writes are compare-and-swap and the event sequence is
  serialized (PAPER).** Engine ticks and API edits increment the arm version in
  the database and reload from the winner's row when they lose, so a concurrent
  edit is never overwritten and the version never moves backwards. Event
  appends take a per-arm lock before reading the next sequence, so two
  transactions cannot choose the same sequence and roll back one arm edit.
  Bulk `UPDATE`/`DELETE` against the audit table are refused at the ORM seam,
  and an update event records the rule it replaced.

### Added

- **Operator-supplied provider credentials (PAPER).** `POST /api/v1/provider-keys` stores a
  provider key through the configured secret store — an `age` recipient or the OS keyring, with
  no plaintext fallback — and returns only a fingerprint; no route returns the key and no log
  line or error body carries it. Rows are workspace-scoped, one key is active per provider, and
  revocation keeps the stored reference until the external delete succeeds, so a retry finishes
  the purge instead of orphaning a secret. The provider budget now bounds a caller's cumulative
  wait by the quote attempt's deadline, so an exhausted budget returns the typed 429 rather than
  a route failure. Decision recorded in ADR-0033.

- **Paper wallets and per-chain settlement (PAPER).** Every paper-capable chain now has
  a wallet besides the genesis settlement wallet. The cash legs of an order are
  attributed to the wallet for that chain, and a wallet's balance is the sum of those
  rows: the wallets add up to the paper cash account and no balance is stored twice.
  `GET /api/v1/paper/wallets` lists them, and `/paper/account` decomposes equity into
  each wallet's settled cash plus its chain's marked positions. An order on a chain with
  no wallet is refused with `WALLET_UNKNOWN`; a wallet that does not settle in the ledger
  asset is refused with `SETTLEMENT_ASSET_UNKNOWN`. Migration `0015_paper_wallets` adds
  the wallet table and the cash-leg attribution. Existing ledger rows are unchanged and
  count towards the genesis wallet.

- **Protection audit trail and optimistic versioning (PAPER).** Every arm
  transition appends an immutable event (rule snapshot, mark, observation time,
  action, resulting order id) in the same transaction as the state change it
  describes, and `GET /api/v1/protection/arms/{id}/events` returns the trail
  newest first. Arm rows carry a version; updates and cancels that supply an
  expected version return `409 PROTECTION_CONFLICT` when another writer won the
  race. Migration `0012_protection_events` adds the event table and the version
  column. Nothing in the order path changed.

- **Quick-trade bar on the token page (PAPER).** Presets of 50, 100 and 250 USD plus
  any custom notional the browser remembers, a buy/sell toggle, and one paper submit
  through the existing order endpoint. The landed pre-trade cost sheet renders before
  the click, and the bar repeats the quote's route, source and age. After a filled
  buy, an explicit `Protect this position` action opens a prefilled stop-loss form;
  arming is never automatic.

- **Position protection arms and profiles (PAPER, issue #103):** stop-loss,
  trailing stop (percent or price distance, above-water only) and take-profit
  (single or laddered) on any open position, each immediately editable and
  removable, plus manual and smart profiles (global, with per-chain override).
  Arms evaluate on engine ticks and close through the same paper order path as a
  manual sell, journaling like any other fill. Migration `0009_protection` adds the
  `protection_arms` / `protection_profiles` tables; the web adds arm controls on
  Positions and an armed list on Automations. No live execution is added.
- **Ledger monotonic sequence for deterministic replay (PAPER).** `ledger_entries`
  now carries a DB-assigned monotonic `seq` (identity/bigserial on Postgres, unique
  and indexed). All ledger reads and replays order by `seq` instead of
  `created_at, id`; `/paper/ledger` and the CSV export expose `seq`; newest-first
  listings use `seq DESC`. Migration `0010_ledger_sequence` backfills existing rows
  deterministically in `(created_at, id)` order. No PnL or cost-basis math changed.

- **Positions workspace display modes and per-position detail route (PAPER).** Positions
  now render the same server rows in List, Grid and Detailed modes selected via
  `?view=`, with chain filter and sort persisted in the URL. A new
  `/positions/[chain]/[token]` route shows full position facts, the landed candle chart
  with timeframe control and named reason states, recent fills, and read-only
  protection-arm status. A sell action is offered only when the token resolves in the
  registry; otherwise an explicit unavailable reason is shown. Candle blocks and the
  protection panel on the positions page survive the redesign.

- **Sourced fee table and structural edges in the README (PAPER).** A fee-math
  table quotes each terminal's own published per-trade platform fee with its
  source page and read date, contrasts it with a zero-platform-fee self-hosted
  PAPER workstation, and is followed by six evidence-anchored structural edges
  and an honest-limits section. No code changes.

- **Market-first discovery:** the dashboard leads with a paper-labelled launches and
  trending strip above equity, and a new Launches births feed lists recent tokens with
  age, curve progress and dev history and safety marked unknown until they have a
  source, with one-click Trade per row. In fixture mode every row is labelled FIXTURE
  sample data.

- **Strategy SDK v1 and supervised plugin runtime**: new Apache-2.0 `ezchain-sdk`
  (manifest, JSON-Schema subset, `PluginContext`, `Intent`, `Strategy`), discovery through
  `ezchain.strategies` entry points and `EZCHAIN_PLUGIN_PATHS`, and `kind=plugin`
  strategies. Plugin code runs in a separate worker with a scrubbed environment, memory/
  CPU limits, a per-callback timeout and crash quarantine. `ctx.state` is persisted with
  the run and replayed; one intent per tick; reserved execution fields fail closed.
  Migration `0007_strategy_plugins` adds the pinned `plugin_id`/`plugin_version`.
- **Plugin API and agent surface**: `GET /api/v1/plugins`, `POST /plugins/reload`,
  `POST /plugins/{id}/validate`, `GET /api/v1/agent/state`, `GET /api/v1/agent/capabilities`
  and `GET /api/v1/strategies/{id}/live-readiness`. New `apps/mcp` implements MCP
  2025-11-25 over stdio with read tools/resources and paper-only mutation tools; writes
  are hidden unless `EZCHAIN_MCP_ALLOW_WRITES=1` and still require the API bearer token.
- `docs/STRATEGY-SDK.md` is now the implemented contract; `docs/AGENT-INTEGRATION.md`
  documents Hermes/OpenClaw setup and the evidence behind ADR-0028.
- **First-class Hermes and OpenClaw packs**: `integrations/hermes` installs the
  `ezchain-trading` skill and prints the MCP registration; `integrations/openclaw` is an
  Agent Plugins 1.0.0 bundle that OpenClaw detects as `format: bundle` with skills and an
  MCP server. Verified against Hermes v0.22.2 (36 tools discovered) and OpenClaw
  2026.10.6.
- **Scoped agent keys**: `POST /api/v1/agent/keys` mints a one-time `read`/`trade`/`admin`
  key, stored only as a peppered SHA-256 hash; `GET` lists metadata, `DELETE` revokes.
  Middleware enforces least privilege per route, and `EZCHAIN_REQUIRE_AUTH_FOR_READS=true`
  closes the read surface for hosted deployments. Migration `0008_api_keys`.

- **Native desktop app (Linux verified)**: an Electron shell with a frozen FastAPI
  sidecar on embedded SQLite and a traced Next.js server, both bound to private loopback
  ports. A native window replaces the browser tab; closing hides to the tray, a watchdog
  restarts crashed sidecars, and the database/logs/token live under
  `~/.config/ezCHAIN/`. AppImage and `.deb` build with `bash tools/build-desktop.sh
  --package`. macOS and Windows targets are configured but not built. See
  `docs/DESKTOP.md` and `docs/evidence/desktop/linux-app.md`. No keys, signing or live
  execution are added.

- **Paper account read models**: `GET /api/v1/paper/ledger`, `/performance`,
  `/attribution`, `/limits`, `/alerts` and `/export/{orders,fills,ledger}.csv` project the
  append-only ledger into UI-facing read models (cash, equity, realized/unrealized PnL,
  per-token attribution, risk limits, derived operator alerts and CSV exports). Every
  number is server-computed; an unknown mark is `null`, and no endpoint mutates state.
- **Graph strategies are live on the PAPER path**: `GET /api/v1/graph/catalogue`,
  `POST /api/v1/graph/validate`, `POST /api/v1/graph/dry-run`,
  `POST /api/v1/backtests` (+ list/read), and
  `GET /api/v1/strategies/{id}/performance`. The scheduler builds a real `EvalContext`
  (live snapshot, closed candles, ledger position/account, run-log variables) and maps
  `GraphDecision` onto the existing order path; buy uses `amount_usd`, sell uses
  `sell_fraction × position value` and never oversells. Backtests are immutable rows in
  the new `backtests` table (`0006_backtests`, forward-only). Validation and dry-run
  keep unknown values `null`; the dry run never places an order. Live signing/execution
  still does not exist.
- **Operator UI routes**: every sidebar destination now renders a real surface backed by
  the typed API clients or an explicit labelled FIXTURE/empty/error state. Adds
  performance, wallets, activity, reports (browser CSV), automations, signals, backtests
  status, risk with a persisted kill-switch control, derived alerts, chains/coverage,
  integrations, settings, security, developer, operations (health/ready/metrics/
  reconciliation), workspace and the state/component/mobile galleries. The placeholder
  catch-all route is removed; unknown routes return 404.

- `docs/evidence/p0-production/`: live market/paper/strategy/auth/API-down/restart and
  stress evidence for the PAPER production operations.
- `docs/PRODUCTION-READINESS.md`: verified vs unverified matrix, operator checklist and the
  release rule for the PAPER stack (398 Python + 36 Playwright tests, live auth-enabled
  smoke, stress suite, migrations).
- Stress harness bearer support via `EZCHAIN_STRESS_API_TOKEN`, with HTTPS/loopback
  enforcement and report redaction (#79).

- **PAPER Docker stack (issue #63)**: `apps/api/Dockerfile` and `apps/web/Dockerfile`
  build from the repository root as multi-stage, non-root images; the API image installs
  `requirements-runtime.txt` only (no pytest/ruff/mypy); `infra/compose.yaml`
  runs Postgres 16, a one-shot Alembic `migrate` job, the API, the web app and Caddy, with
  healthchecks, restart policies and resource budgets. Only Caddy publishes a port.
- Optional `observability` compose profile: Prometheus scrapes only the real
  `api:8000/metrics` endpoint; Grafana remains localhost-only and has no provisioned
  dashboards.
- `infra/compose.blueprint.yaml` records the future Redis/NATS/engine/executor/ingest/OTel
  services with their blocking reasons. They are profile-gated and not runnable.
- `Docker quick start` in `README.md`: required secrets, token generation, URLs, health
  endpoints and the internal-only OpenAPI UI.
- `docs/INFRA.md` now describes the actual PAPER topology, networks, migrations,
  health/metrics, backups and restore; `docs/RUNBOOK.md` adds migrate/upgrade/rollback,
  401, health and compose operations.
- **Alembic baseline** (`0001_baseline`) for the current paper schema, generated against a
  fresh Postgres database. `ezchain-api migrate` / `python -m ezchain_api.migrate` runs
  `alembic upgrade head`; `/readyz` returns 503 unless the database is reachable and
  `alembic_version` equals the script head. A test rejects destructive `upgrade()` bodies
  (CONTRACT I8).
- **Mutation auth**: every non-`GET`/`HEAD`/`OPTIONS` request under `/api/` requires
  `Authorization: Bearer $EZCHAIN_API_TOKEN`; reads stay open. Production refuses to boot
  with an unsafe config (no token, short token, `auto_create_schema`, fixture mode, `*`
  CORS, default/passwordless database URL). The Next server proxies browser `/api/*` calls
  and injects the token server-side, so it never reaches the browser.
- **Observability**: one JSON access log line per request with a safe/echoed
  `X-Request-ID`, route template and duration (no tokens, bodies or query values);
  `/healthz` liveness, `/readyz` readiness, and a dependency-free Prometheus `/metrics`
  with bounded labels (`ezchain_http_requests_total`, request-duration histogram,
  paper-order/fill counters, `ezchain_up`).
- **P0 live paper slice**: FastAPI edge, Postgres schema, `packages/core-py` domain and
  append-only ledger, DexScreener/Jupiter adapters, and an inline strategy scheduler.
- Live multi-chain market browsing with a 25-chain registry, source and `observed_at` on
  every row, bounded cache/rate limit and fail-closed normalization.
- Jupiter paper quotes with a mandatory full-size sell route; a `paper_mark` for
  non-Solana chains, capped and labelled as not executable.
- Idempotent paper orders, fills, positions, cash/realized/unrealized PnL and risk limits,
  all derived from append-only ledger entries.
- Continuous all-chain market observation ("market eyes"): a bounded inline scan discovers
  across every registered chain, persists observations, records `no_data`/`stale`/`error`
  instead of zero, and exposes `/api/v1/markets/overview` and `/api/v1/markets/stored`.
- All-chain market browsing now fans out one token lookup per registered chain (seeds first,
  at most 12 hints, four in flight) because `/latest/dex/tokens` caps each response at 30
  pairs. Rows are ranked within each chain and round-robined before the limit, so every
  data-bearing chain is represented instead of the global top few; the response carries
  optional per-chain `coverage` and `ordered_by`. Verified seeds were added for Blast,
  Mantle, Linea, Scroll and zkSync.
- User-defined declarative strategies (momentum, dip, DCA, threshold), pause/resume,
  run-now, interval gate and an append-only run log.
- Read-only paper reconciliation (`GET /api/v1/paper/reconciliation`): journal balance,
  cash replay, position sign, fill/order integrity and `quote_kind` counts, all derived
  from persisted rows.
- Persisted strategy-scoped operator kill switch (`/api/v1/system/kill-switch`); armed
  switches block strategy-originated orders, log a hold, and keep manual paper orders
  available.
- Live web surfaces: markets, token page with paper ticket, positions and strategies;
  `EZCHAIN_WEB_MODE=fixture` keeps Playwright deterministic and labelled.
- Python setup/dev scripts (`tools/setup-python.sh`, `tools/dev.sh`) and pytest coverage
  for adapters, paper accounting, strategies and quotes.
- `apps/web` M1 scaffold: Next.js shell, dashboard, positions page with four tile states,
  markets screener and token page with a fail-closed quote panel.
- Generated design tokens (`design/tokens.json` → `design/tokens.css` and
  `packages/ui/src/tokens.css`) and the `tools/build-tokens.mjs` gate.
- Playwright smoke/screenshot checks for dashboard, positions and markets at 1440 and
  390 px, plus token page desktop, mobile and fail-closed screenshots.
- Markets render evidence: wireframe-vs-implementation and mobile screenshots under
  `docs/evidence/m1-ui/`; token page evidence adds desktop, mobile and fail-closed shots.
- Project scaffold: product, architecture, domain model, chain adapter contract,
  strategy SDK, security, infra and PR workflow docs.
- 31-page low-fidelity wireframe in `design/wireframe/` with a manifest and gates.
- Performance screen: attribution, R-multiple distribution, benchmark and cost drag.
- Deployment blueprint: compose services, Caddy edge, Prometheus alerts, OTel collector.
- CI gates: agent stubs, design tokens, wireframe integrity, markdown links, secret scan,
  and the pnpm lint/typecheck/build/test runtime gate.
- PAPER-only stress harness (`tools/stress/`): smoke, soak, idempotency and chaos modes,
  pure invariant checks for orders/fills/positions/account, latency budgets, JSON+Markdown
  evidence, and opt-in deduplicated GitHub issue filing by failure fingerprint.
- `tools/stress/run.sh` (venv-aware), `tools/stress/README.md` with cron/launchd examples,
  and pytest coverage for the pure checkers and issue dedupe.
- **Server-ranked market movers.** `GET /api/v1/signals/movers` answers one
  window (`h1`, `h24`) and one direction (`up`, `down`) with the movers the API ranked:
  one row per token, ordered by the window's own price change, behind a liquidity floor
  and a freshness budget. Rows with an unknown change, an unknown liquidity or a stale
  mark are excluded and counted under their own reason instead of being dropped
  silently, and every returned row carries its source, observation time and age. An
  empty answer carries a reason code; no mover is invented to fill the table. The
  Signals page reads this model instead of sorting the market list in the browser.

### Changed

- **Operational endpoints require the operator token off loopback.** `/metrics` and
  `/health` answer a loopback client without a credential and return 401 to every other
  client; the Caddy edge no longer publishes `/metrics`. `/docs`, `/redoc` and
  `/openapi.json` return 404 off loopback, and `/api/v1/agent/state` requires a `read`
  principal even when reads are open. A new `EZCHAIN_TRUSTED_PROXY_CIDRS` setting lists
  reverse proxies whose `X-Forwarded-For` may be read; it is empty by default.
- README/roadmap now state the product is **alpha and paper-only**, explicitly not ready
  for real-money trading, and gate official Hermes/OpenClaw marketplace listings on
  real-mode readiness. README adds a contributor welcome section.
- Execution mode is server-derived. `EZCHAIN_EXECUTION_MODE=live` is refused at boot
  until the executor ships; no API or MCP call accepts a mode argument.
- **Discovery-first shell**: the sidebar now leads with Browse and Signals, keeps
  Dashboard/Positions/Performance in Overview, keeps Automate as a secondary sidebar group
  and under More on mobile, and links to `/more` for reference galleries. The 240px
  sidebar stays expanded at desktop widths and has a persisted user toggle to a 72px
  labelled rail; the topbar search names markets, and `All chains` opens the market
  browser. Heavy routes ship loading skeletons and the root view has an honest error
  boundary; error-boundary rendering is manually verified, not CI-covered.
- Caddy now sends `/api/*` to `web:3000` so the Next.js route handler injects the bearer
  token; `/healthz`, `/readyz` and `/metrics` go to `api:8000`, and everything else is the
  web app. The edge listens on `:8080` instead of matching `localhost`.
- `infra/.env.example` now matches the real app: psycopg URL, `EZCHAIN_ENVIRONMENT=prod`,
  `EZCHAIN_AUTO_CREATE_SCHEMA=false`, `EZCHAIN_AUTH_ENABLED=true`, `EZCHAIN_API_TOKEN`,
  container API URL and the inline engine/market flags. Future-only keys are commented.
- Prometheus scrapes only `api:8000` and itself. Alerts now reference metrics the API
  exposes (`ezchain_up`, `ezchain_http_requests_total`, `ezchain_paper_orders_total`);
  executor, queue, breaker, drift and backup alerts were removed.
- `README.md` and infra docs now describe the runnable PAPER stack instead of calling
  Compose a non-runnable blueprint.
- `README.md` quick start now runs the Alembic baseline and documents bearer auth;
  `CONTRIBUTING.md` no longer claims the Python services do not exist. `docs/INFRA.md`
  separates runnable local pieces from the unverified Docker blueprint, and
  `docs/RUNBOOK.md` documents migrate-on-deploy, legacy `stamp 0001_baseline` then upgrade, probe semantics and
  401 triage.
- `README.md`, `ROADMAP.md` and `docs/ARCHITECTURE.md` now describe the P0 live paper
  slice; the web defaults to live and tests set `fixture`.
- `docs/CHAINS.md` now presents a **target** support matrix with a `Verified today`
  column; Solana is marked paper-verified, not live-verified.
- `docs/PRODUCT.md` labels the v1 scope table as a target, not shipped.

### Fixed

- **Paper order idempotency is bound to the request payload (PAPER).** A key is now
  stored with a canonical SHA-256 of the chain, token, side, amount and strategy it
  names. Reusing the key with the same payload returns the original order (`200`),
  a first create returns `201`, and a changed payload returns
  `409 IDEMPOTENCY_CONFLICT` instead of silently returning the first order. Amounts
  are compared canonically, so `50`, `50.0` and `50.00` are one payload. Strategy
  keys also carry the action and resolved amount, so two different decisions in one
  window cannot collapse into one order. Migration `0011_idempotency_fingerprint`
  adds the nullable column; rows written before it derive and store their hash on
  first reuse, so an identical retry still replays and a changed payload conflicts.
- **Reduce-only exits are no longer blocked by entry-only risk gates** (#109):
  a sell flagged `reduce_only`, or one sized to the whole position, now reaches an
  executable sell quote even when the market feed has no mark, thin or unknown
  liquidity, or no pair. Exit integrity still fails closed: an open position, a fresh
  quote, a positive executable price, a route and a quantity no larger than the position
  are required. Sell sizing is quantity first; a sell with no route is recorded as
  `EXIT_NO_ROUTE` with the router's evidence. Protection arms send the exact token
  quantity and the reduce-only flag, so a stop or ladder level cannot be capped by an
  entry gate.
- **Account and strategy performance share one PnL projector.** Account performance
  replayed ledger groups while strategy performance walked its own fills, so a buy fee
  and a partial close produced different realized and unrealized numbers. Both now
  project the same ledger lines, with the strategy's attributed group ids as the scope.
  The strategy response also reports its `market_value_usd` (equity contribution),
  `complete` and `marks_unknown`; an unknown mark stays null on both surfaces. A buy fee
  is realized when the ledger pays it, and win rate uses the same decided-close
  denominator on both responses.
- **A market mark race can no longer fail a valid paper order** (#112). Order pricing and
  the market monitor now write the latest observation for a token with one atomic upsert
  on the existing `(chain, token)` unique index (SQLite and Postgres), so two writers at
  once converge on one row instead of one raising an integrity error. A stored mark only
  moves forward: a delayed observation cannot replace a newer one, and an observation
  dated ahead of the writer's clock cannot freeze it. A single refused row no longer drops
  the rest of a monitor scan batch.
- **Paper equity fails closed on unknown marks** (#96, #108):
  `GET /api/v1/paper/account` now returns `equity_usd: null` and `unrealized_usd: null`
  when any open position has no mark, and exposes `complete`, `marks_unknown`,
  `known_market_value_usd`, `unpriced_positions` plus server-computed `by_chain` and
  `by_asset` composition. The dashboard shows the composition, with cash as a labelled USD
  settlement row, instead of an understated single total; graph contexts receive null
  equity rather than a partial sum.
- The market monitor now refreshes marks for open paper positions after each scan,
  including quote-side tokens that discovery would not store, bounded by
  `max_open_positions` (#88).
- Playwright fails fast with an actionable message when a `next dev` server is running
  on :3000, instead of corrupting the shared `apps/web/.next` manifest and producing a
  flaky 500. The `.next-test` approach was reverted because Next rewrites tracked type
  files for the active build directory (#36).
- Playwright uses a separate `.next-test` build directory, so a running `next dev` on
  :3000 cannot corrupt the gate server on :3100. The gate now stays green with a dev
  server active (#36).
- Market sorting is None-safe for every `sort` mode: missing `volume`/`liquidity` stays
  `null` on the row, sorts last, and is never displayed as zero.
- Market coverage now distinguishes `error` from a successful empty `no_pairs`, and the
  overview totals no longer count a chain as both covered and errored. Chains the all-chain
  fan-out already attempted are not re-probed, keeping a successful monitor scan within its
  request budget.
- Chain staleness now includes the last scan duration, so a slow pass does not make every
  chain look stale before the next pass.
- The documented pair-age gate is enforced for paper buys: `PAIR_AGE_UNKNOWN` when the
  source omits creation time and `PAIR_TOO_YOUNG` below `EZCHAIN_MIN_PAIR_AGE_MINUTES`
  (default 10). Sells stay exempt so an exit is never blocked (#67).
- Strategy runs now record `hold` / `ORDER_REJECTED` when the paper order service rejects
  an order, instead of claiming a buy or sell that never filled. The rejected order id and
  reason stay in the run inputs for diagnosis (#71).
- The manual paper-order route no longer accepts strategy attribution; the order service
  also rejects strategy-attributed orders while the kill switch is armed, before quoting.
- Concurrent first boots no longer fail when both processes seed the kill-switch row; the
  loser rolls back and reads the winner.
- Reconciliation cash is checked against genesis plus persisted fill cash flow instead of
  a tautological replay; disarming the kill switch now requires a reason (422).
- The dashboard labels every fixture-driven panel `FIXTURE` in live mode; the Risk panel
  no longer says "live checks" (#76).
- The web strategy builder's DCA and dip vocabularies now match the server validator:
  DCA no longer offers take-profit/stop-loss and dip no longer offers `exit_change_pct`.
  Creating either strategy no longer returns `STRATEGY_PARAM_UNKNOWN` (#73).
- Paper sells are no longer blocked by order-size, paper-mark-size or daily-loss limits;
  those limits gate new risk, not exits. Fail-closed price/liquidity/route/freshness gates
  still apply to sells (#65, PR #66).
- Position-tile charts no longer widen the page at 390 px (#23).
- Deleting a strategy now removes its `strategy_runs` rows and the strategy in one
  transaction instead of failing on the foreign key; historical orders keep their
  `strategy_id` string. Pause instead of deleting when the decision log must be retained.
- Concurrent run-now and scheduler evaluation of one strategy is resolved by the existing
  order idempotency key: at most one order and one fill per window.
- Dashboard bank activity and the position-tile peak now agree with the token fixture;
  a cross-page test guards the constants (#38).
- DexScreener token lookup now resolves the requested side (base or quote) and derives a
  quote-side USD price from `priceNative`, or fails closed.
- Paper sells are no longer denied by position-size limits; buy/sell journals balance, and
  no-route quote errors map to `NO_SELL_ROUTE` (409).
- API timestamps are normalized to UTC; paper positions without a mark stay unknown.
- Deleting a strategy now removes its run rows in the same transaction, so a strategy with
  history no longer fails with a 500 (found by the stress harness cleanup check).

### Removed

- Removed unused `paper_mark_fee_bps` and the dead `cents_to_usd`/`usd_to_cents`
  helpers. Money is documented as decimal USD strings and exact `NUMERIC` storage, not
  integer cents (#86).
- Decorative default-stack services that no code used: TimescaleDB (replaced by plain
  Postgres 16), Redis, NATS, the standalone engine, executor and ingest. They are either
  inline in the API today or not built; the intended future shape is in
  `infra/compose.blueprint.yaml`.
- `asyncpg`, bare `DATABASE_URL`, `EZCHAIN_ENV=local`, and the active NATS/Redis/vault
  keys from `infra/.env.example`. The only database URL is the psycopg one.

## [0.0.0] — 2026-10-20

Initial design drop. No runtime code.

Release notes: [0.1.0](docs/release-notes/0.1.0.md). Public roadmap: [ROADMAP.md](ROADMAP.md).

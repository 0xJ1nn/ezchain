# Evidence index

Dated records of what was measured, on which commit, and what was not. Every file states
its own commit, host and result; a record with a `Not verified` section means exactly that.

| Path | Record |
|---|---|
| [agent-integration/hermes.md](agent-integration/hermes.md) | Hermes Agent over the ezCHAIN MCP server: scoped key, tool discovery (2026-10-23) |
| [agent-integration/openclaw.md](agent-integration/openclaw.md) | OpenClaw plugin bundle, skill and MCP smoke (2026-10-23) |
| [benchmarks/README.md](benchmarks/README.md) | What a recorded kernel benchmark must carry; no timing run is committed |
| [compose-drill/README.md](compose-drill/README.md) | Docker Compose drill at migration head `0023_strategy_risk_profile`; static phase re-run at `0041_alert_rules` |
| [compose-drill/rc-drill-template.md](compose-drill/rc-drill-template.md) | The record to fill in at the release-candidate Docker drill |
| [compromised-key-drill-2026-12-02.md](compromised-key-drill-2026-12-02.md) | Kill switch and key revocation, measured time to kill |
| [dependencies/pins.md](dependencies/pins.md) | Pinned and hashed locks, the audit and the gate |
| [desktop/linux-app.md](desktop/linux-app.md) | Native Linux desktop package, trader flow and crash recovery (2026-10-23) |
| [desktop/macos-app.md](desktop/macos-app.md) | macOS desktop package: built, hardened, unsigned (2026-12-07) |
| [desktop/macos-gateway-client.md](desktop/macos-gateway-client.md) | Gateway-client macOS package; launch blocked by the OS launch gate |
| [install/clean-container-install.md](install/clean-container-install.md) | Installer in a clean Docker-in-Docker container: install, rerun, upgrade |
| [live-rehearsal/README.md](live-rehearsal/README.md) | Venue adapter, simulation and reconciliation rehearsal with no key |
| [m1-ui/README.md](m1-ui/README.md) | Wireframe-vs-implementation screenshots of the web app |
| [p0-production/README.md](p0-production/README.md) | PAPER production operations: market coverage, paper flow, auth, restart |
| [p0-production/docker-up.md](p0-production/docker-up.md) | Docker image build and `compose up`, all services healthy (2026-10-22) |
| [p0-production/graph-api-paper.md](p0-production/graph-api-paper.md) | Graph catalogue, dry run and a backtest against a real database |
| [p0-production/live-ui-paper-flow.md](p0-production/live-ui-paper-flow.md) | Live-mode web UI: paper buy, sell and reconciliation |
| [p0-production/stress-all-2026-10-23.md](p0-production/stress-all-2026-10-23.md) | Full stress run and the release-gate candidate evidence (2026-10-23) |
| [protection-restart-2026-12-02.md](protection-restart-2026-12-02.md) | Armed exits survive a disconnect and a restart (#495) |
| [release-gate/backup-restore-rehearsal.md](release-gate/backup-restore-rehearsal.md) | Backup, drop and restore with a measured recovery time |
| [release-gate/clean-clone-gate.md](release-gate/clean-clone-gate.md) | Release gate on a never-built clone; status at its commit (#471) |
| [release-gate/paper-trade.md](release-gate/paper-trade.md) | The paper-trade browser flow against a disposable PAPER stack (#487) |
| [release-gate/reproducible-build.md](release-gate/reproducible-build.md) | Two clean builds of the CLI compared byte for byte (#470) |
| [testnet-rehearsal/README.md](testnet-rehearsal/README.md) | Binance Spot Testnet and Solana devnet rehearsal (#473) |
| [topologies/hosted-web.md](topologies/hosted-web.md) | Hosted-web topology: readiness, backup/restore and exit criteria (#500) |
| [topologies/native.md](topologies/native.md) | Native install topology (#500) |
| [topologies/remote-daemon.md](topologies/remote-daemon.md) | Remote-daemon topology with a scoped key (#500) |

The `m1-ui` screenshots, `desktop/linux-dashboard.png` and the wireframe comparisons are
captures of the project's own builds; their provenance is in
[THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).

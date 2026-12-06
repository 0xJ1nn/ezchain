# Readiness rollup — 2026-12-06

Measured against commit 562cc8d284ab06a24ff13629106c44f87511aac7 (origin/main).
Every row is either a committed artifact (path) or an open issue. No row is "green" by prose.
Live mode remains blocked until the rollup is complete and the owner signs the gate record.

| Area | Status | Artifact / owner issue | Notes |
|---|---|---|---|
| Migration chain | measured | `docs/evidence/release-gate/2026-12-06-release-gate.md` | 32 revisions, head 0032_risk_limit_settings, problems [] (2026-12-06) |
| Link/secret checks | measured | `docs/evidence/release-gate/2026-12-06-release-gate.md` | links: ok, secrets: ok (2026-12-06) |
| Full gate on clean clone | unverified | #471 | no clean-clone run recorded at this commit |
| Stress harness clean | unverified | #471 | no disposable PAPER stack run recorded at this commit |
| Publication audit (issue text) | unverified | #471 | tool requires issue/draft input; no export run recorded |
| Real paper trade e2e | unverified | #487 | wiring exists (`tools/verify.sh --live`, `apps/web/e2e/live-paper.spec.ts`); no run recorded |
| Backup/restore at current head | stale | #232 / `docs/evidence/release-gate/backup-restore-rehearsal.md` | rehearsal measured at head 0026_market_stored_order; tree is at 0032_risk_limit_settings |
| Compose drill at current head | stale | #231 / `docs/evidence/compose-drill/README.md` | static-only at 0026_market_stored_order; no container run; head now 0032 |
| Topology exit criteria (native) | unverified | #500 | see `docs/evidence/release-gate/topology-native-2026-12-06.md` |
| Topology exit criteria (remote daemon) | unverified | #500 | see `docs/evidence/release-gate/topology-remote-daemon-2026-12-06.md` |
| Topology exit criteria (hosted web) | unverified | #500 | see `docs/evidence/release-gate/topology-hosted-web-2026-12-06.md` |
| Canary definition | documented, not enabled | #474 / `docs/CANARY.md` | defines caps/abort/evidence; enables nothing |
| Live mode enablement | blocked | owner decision + gate record | `LIVE_EXECUTOR_SHIPPED = False`; no enablement proposed |

## Rule

An unproven criterion blocks release. "Unverified" is not a waiver.

# Topology exit criteria — Remote daemon (API on remote host, client attaches) (2026-12-06)

Measured against commit `562cc8d284ab06a24ff13629106c44f87511aac7`. No live-mode or performance claim is made. An unproven criterion blocks release rather than being waived in prose.

Topology: daemon runs on a remote host; operator/client attaches over network. Remote key custody must stay on the custody boundary; no key material in client.

| Criterion | Command / check | Result |
|---|---|---|
| First-run / readiness probe | `python -m tools.ops readiness --base-url <url>` (or documented first-run flow) | **unverified** — not run at this commit |
| Real paper buy and sell through the edge | `bash tools/verify.sh --live` (disposable PAPER stack) / `pnpm --filter @ezchain/web test:live` | **unverified** — no disposable PAPER stack started |
| Binding and TLS refusal | verify non-loopback bind requires 32-char token; TLS placement per docs | **unverified** — no runtime check recorded this run |
| Pairing expiry and revocation | run pairing flow; confirm expired/revoked token refused | **unverified** |
| Read-only attach | attach with read scope; confirm mutation refused | **unverified** |
| Phone approval | approval flow exercised on phone client | **unverified** |
| Stream security controls | confirm stream requires auth/scope and rejects bad origin/token | **unverified** |
| Custody path for remote keys | confirm no key material leaves custody boundary; remote signer path documented | **unverified** — no remote-key custody path exercised |
| Client-disconnect and restart drills | disconnect client mid-session; restart service; confirm recovery/reconciliation | **unverified** |
| Backup restore at migration head | `python -m tools.ops rehearse --admin-database <pg> --dest <dir> --report <json>` at head 0032 | **unverified** — last rehearsal recorded at 0026_market_stored_order (see backup-restore-rehearsal.md) |
| Signed installers where promised | verify signatures/checksums on release artifacts | **unverified** — no release artifacts built/signed in this run |
| Language-map gate | `python tools/check-language-map.py` (if present) / contract check | **unverified** — not run this session |
| Publication gate | `node tools/check-links.mjs && node tools/check-secrets.mjs && python3 tools/publication_audit.py --issues <export> --strict` | partial: links/secrets ok (2026-12-06); publication_audit not run (no issue export) |

## Outcome

**Not release-proven.** All runtime criteria above are unverified on this host at this commit.

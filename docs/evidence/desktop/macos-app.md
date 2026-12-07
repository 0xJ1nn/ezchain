# Evidence — macOS desktop package (2026-12-07)

Candidate: `feat/438-macos-signing` (Electron 45.0.0, Next 15 standalone,
PyInstaller sidecar, SQLite). Build host: macOS 27.3.0, `darwin/arm64`.

## Build

```bash
pnpm install
.venv/bin/pip install pyinstaller     # build tool, project venv
ezchain-heavyq run --name "w7 438 mac package" -- bash tools/package-desktop.sh --target mac
```

Observed:

- `apps/desktop/dist/ezCHAIN-0.1.0-arm64.dmg` — 168,573,657 bytes
- `apps/desktop/dist/ezCHAIN-0.1.0-arm64.zip` — 169,630,369 bytes
- frozen sidecar `apps/desktop/build/backend/ezchain-api/ezchain-api` answered
  `EZCHAIN_DESKTOP_SMOKE_NATIVE=1` with `ezchain_bridge: importable in the frozen sidecar`
- electron-builder packaged `dist/mac-arm64` and flipped the fuses before signing
- `sign-sidecar: CSC_NAME is not set; skipping sidecar signing` (no certificate on this host)
- `notarize: APPLE_KEYCHAIN_PROFILE is not set; skipping notarisation` (no notary profile)

Only the host architecture is packaged: the frozen sidecar is arm64, so an x64
dmg built here would carry a sidecar it cannot run. `tools/package-desktop.sh`
now passes the host arch to electron-builder.

## Fuse read-back

```bash
node apps/desktop/scripts/check-fuses.cjs apps/desktop/dist/mac-arm64/ezCHAIN.app/Contents/MacOS/ezchain
# check-fuses: 6 fuses read back as configured
```

Read back from the packaged binary: `RunAsNode` off,
`EnableCookieEncryption` on, `EnableNodeOptionsEnvironmentVariable` off,
`EnableNodeCliInspectArguments` off, `EnableEmbeddedAsarIntegrityValidation` on,
`OnlyLoadAppFromAsar` on.

## Launch

```bash
open apps/desktop/dist/mac-arm64/ezCHAIN.app
```

The packaged app starts and stays running (`pgrep -x ezchain` shows the
process); the first-run setup window is what a fresh profile shows, and nothing
is configured until the operator finishes it. The process was stopped after the
observation. The dashboard, paper order and crash-recovery flow were **not**
exercised here; the Linux record covers those paths
([linux-app.md](linux-app.md)).

## Signing status

```bash
codesign -dv apps/desktop/dist/mac-arm64/ezCHAIN.app
# Signature=adhoc, TeamIdentifier=not set
spctl -a -vv apps/desktop/dist/mac-arm64/ezCHAIN.app
# rejected
```

The package is hardened but not signed or notarised. A Developer ID
Application certificate and a notarytool keychain profile are owner-held and
absent on this host, so Gatekeeper rejects it. The procedure and the exact
credentials are in [docs/DESKTOP.md](../../DESKTOP.md#macos-signing-and-notarisation);
issue #438 records what is needed.

## Not verified

- Signed, notarised dmg opening from a clean account with Gatekeeper defaults.
- x64 macOS build (needs an x64 host or an x64 sidecar).
- Dashboard, paper order, sidecar crash recovery and window-close behaviour on
  macOS.
- Windows: moved to 0.1.1 by the owner; not worked here.

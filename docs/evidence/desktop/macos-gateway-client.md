# Evidence — gateway-client desktop package (macOS, 2026-12-07)

Candidate: `feat/628-desktop-package-evidence`, based on `origin/main` `8ef56e5d`.
Host: `darwin/arm64`, macOS 27.3, Electron 45.0.0, electron-builder 26.15.3.
Scope: the macOS and Linux targets only; Windows is deferred to 0.2.0 by the
owner's 7 Dec decision. Nothing here is signed, notarised or store-approved.

## Build

The worktree was installed and staged with the repository's own builder:

```bash
pnpm install --frozen-lockfile
bash tools/build-desktop.sh
pnpm --filter @ezchain/desktop exec electron-builder --mac dmg zip --arm64
```

The third command is the packaging step of `tools/package-desktop.sh --target mac`
with the host architecture pinned. The script's own check on this host:

```console
$ bash tools/package-desktop.sh --target mac --check-only
target mac configured from apps/desktop/package.json (unsigned)
linux: AppImage, deb
mac: dmg, zip
win: nsis, zip
exit 0
```

`--arm64` is explicit because the frozen API sidecar is built for the host
architecture: packaging the x64 target from this host would put an arm64
sidecar inside an x64 app. The staging step proved the frozen sidecar can load
its native bridge; its last line was:

```console
ezchain_bridge: importable in the frozen sidecar
```

Observed artifacts in `apps/desktop/dist/`:

| Artifact | Size | SHA-256 |
|---|---|---|
| `ezCHAIN-0.1.0-arm64.dmg` | 162 MB | `f5599a8d70f8fad30062088f160392e4d7ea05eea4cf635941db2c4f42bf45aa` |
| `ezCHAIN-0.1.0-arm64.zip` | 163 MB | `2b6d10bdfd0d8063e2b272103ecb4b1524d8126c8d398abca5cdef4bc2a9ce48` |

The zip extracts to `ezchain.app`; the dmg mounts and contains `Applications`
and `ezchain.app`. Neither carries a Developer ID signature or a notarisation
ticket (`electron-builder` reports `skipped macOS code signing reason=identity
explicitly is set to null`).

## Launch

Each built artifact was launched unattended with an isolated profile and no
interaction, and its first-run screen was read through the DevTools protocol:

```bash
node apps/desktop/e2e/launch-check.mjs <extracted>/ezchain.app          # from the zip
node apps/desktop/e2e/launch-check.mjs /Volumes/<dmg>/ezchain.app       # from the mounted dmg
```

Observed for both:

```console
launch-check: FAILED: no page target appeared (fetch failed)
```

The app process starts and stays alive, but macOS presents a launch-gate dialog
before the main script loads: the isolated profile stays empty (the supervisor
never writes `logs/desktop.log`) and the DevTools port never answers, so no
renderer target and no connection screen exist to read. The same dialog appears
for a trivial Electron app on the same binary, so it is the host's launch gate,
not this app's code. This is the limitation already recorded in
[`FIRST-OPEN.md`](../../FIRST-OPEN.md): the packaged macOS app cannot be
launched unattended on this host until the dialog is approved by the operator.
No GUI launch or connection screen is claimed for the package.

## Linux

`tools/package-desktop.sh` refuses a target the host cannot build, before any
work starts:

```console
$ bash tools/package-desktop.sh --target linux --check-only
package-desktop: target linux cannot be built on this host (darwin); not built, not verified
exit 2
```

No Linux AppImage or `.deb` was built here, and a Linux artifact cannot be
launched on this macOS host. The Windows target is refused the same way and is
out of scope for 0.1.0 by the owner's decision.

## Not verified

- The packaged app's window, first-run chooser and connection flow: blocked by
  the macOS launch gate described above.
- The x64 macOS artifacts: not built; the sidecar is host-arch.
- Linux AppImage and `.deb`: not built on this host, not launched.
- Installer install/upgrade/uninstall flows, signing and notarisation: the last
  two need the owner's Developer ID.

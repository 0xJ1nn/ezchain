# DESKTOP — ezCHAIN as a native app

ezCHAIN ships as a native desktop app, not a browser tab and not a public web server.
There is one product and two roles, chosen on first launch. A **host** runs the paper API,
the strategy engine and the ledger. A **shell** is the window: it either starts a local
host or attaches read-only to one the operator owns.

As a host, the Electron shell supervises two private sidecars:

```
native window (Electron)
  ├─ Next.js server        127.0.0.1:<ephemeral>   UI
  └─ FastAPI paper API     127.0.0.1:<ephemeral>   SQLite at ~/.config/ezCHAIN/ezchain.db
```

Both sidecars bind to loopback only. The renderer never receives the API token: the Next
server injects it server-side, exactly like the web deployment. Closing the window hides
it to the tray; the API, strategy scheduler and market monitor keep running. Quit stops
them. A watchdog restarts either sidecar if it exits. A shell that attaches remotely runs
neither sidecar, holds neither token nor key, and owns no process that a disconnect could
stop.

## First-run setup

On first launch the app opens a setup screen; nothing is configured or started until the
operator finishes it. The screen decides and then displays:

- **Mode** — `PAPER`. Live is a first-class mode, off by default, and this setup starts in
  paper and creates no key material. The API
  is started with `EZCHAIN_EXECUTION_MODE=paper` from the same setup, so the mode shown on
  screen and the mode the API enforces cannot disagree.
- **Data directory** — the platform's application data directory, `~/.config/ezCHAIN` on
  Linux, by default. The resolved absolute path is shown, not implied. The database and the
  deployment token live here.
- **Deployment token** — generated at setup for a local host, written with mode `0600`, and
  reported only as `stored at <path>`. Its value is never rendered in a window, never
  written to a log line and never stored in the repository; the screen says so rather than
  promising a reveal that never happens.
- **Backup path** — a `backups` directory inside the data directory by default. A custom
  path must already exist and be writable; a bad one is refused at setup with the reason.
  **Back up now** takes a consistent SQLite snapshot with `VACUUM INTO`, checks its integrity
  before reporting the file and its size, and restores by replacing `ezchain.db`.
- **Connection** — this machine (default), a host URL, or an SSH tunnel. A remote URL and
  the host's deployment token are both required; the URL is probed over HTTPS before it is
  saved. The token is the host's, supplied by its operator, and is kept in the OS keychain
  (service `io.ezchain.gateway`) with an owner-only `0600` file fallback in the data
  directory. It is never written to `host.json`, a summary or a log line.

Every value has one home: `host.json` in the application data directory is what the screen
writes and what the supervisor reads on every start. The database URL, backup directory and
execution mode handed to the API are derived from that same file, so the paths on screen are
the paths in use. Setup can be reopened from the tray or the application menu; re-running
it keeps the ledger, because no database file is deleted or recreated. Re-applying a local
setup first stops the sidecars and watchdog it already started, so a second host is never
left running beside the first.

## Install (Linux)

```bash
# AppImage — no install. It brings its own FUSE library; FUSE 2 is not needed.
chmod +x ezCHAIN-0.1.0-x86_64.AppImage
./ezCHAIN-0.1.0-x86_64.AppImage

# Only where FUSE is not allowed at all, such as some containers. It unpacks to /tmp, and
# a signal sent to the AppImage does not reach the app: quit from the app or its tray.
APPIMAGE_EXTRACT_AND_RUN=1 ./ezCHAIN-0.1.0-x86_64.AppImage

# Debian/Ubuntu (package built; install flow not exercised on the Arch build host)
sudo apt install ./ezCHAIN-0.1.0-amd64.deb
ezchain
```

The app opens a native window (the desktop environment may tile it), shows the dashboard,
and uses real market data in `PAPER` mode. It does not require Docker, Postgres or a separately started API.

## Connect to a remote host

On the first-run screen the app asks which role it should play. **Use this machine** keeps
the behaviour above and needs no configuration. **Connect to a host** asks for the host's
HTTPS address and its deployment token. The address is probed before it is saved: the app
makes a read-only request to the host's health endpoint over TLS with that token, and only
a successful response stores the setting and the token. A remote gateway that needs a
credential therefore works, instead of only reaching one whose authentication is off.
If the host is unreachable the chooser stays open with the reason and a retry button; it
never opens an empty window. The saved role and address live in the application data
directory, outside the repository. A fresh profile shows the chooser again.

A host built by the native installer serves the same workstation behind TLS. The remote
window is not that host's web app. It is a local read-only view whose only data channel is
a request bridge with three hard limits: it sends `GET` or `HEAD` only, it accepts only an
allowlist of read paths (health, agent state and capabilities, paper account, positions,
orders, fills, ledger and alerts, and kill-switch state), and it drops every credential
header the renderer supplies. The client's own stored token is attached after that filter,
so only the operator's credential leaves the process. The remote shell generates no
deployment token, reads no local ledger and holds no venue key. There is no order form in the view, so an
order can only be created on the host, by the operator, through the host's own approval
path. These limits live in the desktop code and are pinned by unit tests; they are not a
promise in prose.

TLS is required because a read-only view fetched over plain HTTP could be rewritten in
transit. Host URLs must be absolute `https://` addresses with no embedded username or
password; self-signed certificates are not a shortcut the app bypasses. The trust model is
the one in [REMOTE SURFACES](REMOTE-SURFACES.md): one origin you own is one trusted
workspace, and a remote client is a view, not a signer. The host keeps the deployment
credential server-side and decides whether reads need scoped authentication. Granting read
access to that host is granting access to the same paper account, so keep the origin
private and do not share the address as if it were a login.

The strategy engine runs on the host. The client starts no process there and sends no
shutdown when it closes or when the laptop sleeps, so it has no mechanism to stop a host
strategy; this is a design property, not a measured result on this machine. The connection
is supervised: when the host stops answering, the app retries every 30 seconds (a fixed
interval, not a growing backoff), shows the state in the window badge (`Reconnecting`,
`Host unreachable · retrying every 30 s`), and reloads the host's read models when it
returns. A dead SSH tunnel is a lost connection and is reopened on the same clock. The
view never falls back to the local role and never shows stale numbers as current ones.

An SSH tunnel reaches the host at its own loopback origin (`http://127.0.0.1:<port>`),
so that one origin may use plain HTTP; every other host URL, including the remote
profile, must be HTTPS. The exception is scoped to the SSH role in the desktop code and
is pinned by a unit test.

## Build from source (Linux)

Prerequisites: Node 22+, pnpm 9, Python 3.11, PyInstaller in the project venv
(pinned to 6.22.3 the way `tools/setup-python.sh` pins its audit tool; a build venv
can be passed with `EZCHAIN_PYINSTALLER=/path/to/pyinstaller`).

```bash
pnpm install --frozen-lockfile
.venv/bin/pip install pyinstaller==6.22.3
EZCHAIN_PYINSTALLER=.venv/bin/pyinstaller bash tools/package-desktop.sh --target linux  # AppImage + .deb
```

`tools/package-desktop.sh --target linux` stages the app (`tools/build-desktop.sh`)
and then packages it. `--check-only` reports the configured targets without
building; `--dry-run` prints the exact commands. The staging step alone leaves an
unpacked build in `apps/desktop/dist/linux-unpacked`.

Building the `.deb` needs `libcrypt.so.1`: electron-builder's bundled `fpm` runs a
portable Ruby that was linked against it, and hosts that ship only `libcrypt.so.2`
(Arch and its derivatives, including Omarchy) fail with
`ruby: error while loading shared libraries: libcrypt.so.1`. Install Arch's
`libxcrypt-compat` package, or point `LD_LIBRARY_PATH` at a directory holding its
`libcrypt.so.1`. The AppImage is built without it.

Launch the unpacked build during development:

```bash
pnpm --filter @ezchain/desktop exec electron .
```

## Data, logs and recovery

Paths below are the defaults. Setup can move the database, token and backups; `host.json`
and the logs stay in the application data directory so a fresh profile always knows where
to find its configuration.

| Path | Contents |
|---|---|
| `<data>/ezchain.db` | paper ledger, orders, strategies (SQLite, WAL) |
| `<data>/api-token` | random 64-hex deployment token, mode 0600, local host only |
| `<data>/backups/ezchain-<timestamp>.db` | consistent SQLite snapshots from Back up now |
| `<data>/runtime/web-<version>/` | extracted Next runtime (versioned) |
| `~/.config/ezCHAIN/host.json` | mode, data directory, backup path, role and remote address, mode 0600 |
| `~/.config/ezCHAIN/logs/desktop.log` | supervisor and both sidecars, rotated at 5 MiB |

Tray menu: Open, Restart services (Reconnect to host when attached remotely), Open logs,
Open data folder, Setup, Check for updates, Quit. On macOS/Windows it also offers Start at login; Linux XDG
autostart is not implemented yet.
The app requests a single instance; launching it again focuses the existing window.
On a sidecar crash the supervisor restarts it on the same port; a renderer crash reloads
the window. The database is the durable state; restarting the app preserves positions.

## Updates

The desktop app checks the project's own GitHub Releases (`0xJ1nn/ezchain`) for a
newer version on launch and from the tray's **Check for updates…** item. Nothing
installs itself:

1. A newer release is reported and the operator chooses **Download**.
2. The download is checked against the `sha512` in the release metadata
   (`latest-mac.yml`, `latest.yml`, `latest-linux.yml`); a package that does not
   match is refused. On macOS the app's code signature is also checked against
   the running build before the update is offered.
3. Only after **Restart and install** does the app stop its sidecars and hand
   over to the installer.

The update metadata is a plain file on GitHub Releases; trust comes from the
checksum plus the signed, notarised app inside the package, not from the
metadata itself. The updater never runs in a development build.

**Rollback.** Before updating, take a backup (Setup → Back up now). To go back,
quit, reinstall the previous `.dmg`/`.zip` from the Releases page, and if the
newer build migrated the database, restore the backup over `<data>/ezchain.db`.
Keep the older artifact until the new build has run for a while.

## Cross-platform

The shell and sidecar contract are platform-neutral (Electron + PyInstaller + Next
standalone). Linux, macOS and Windows package targets are **configured** in
`apps/desktop/package.json`. The macOS build is hardened and ready for a
Developer ID signature; without a certificate it produces an unsigned
`.dmg`/`.zip` (see [macOS signing and notarisation](#macos-signing-and-notarisation)).
Windows produces a `.exe` installer and stays unsigned in 0.1.0. The
frozen sidecar's name follows the host executable convention, so the supervisor
resolves `ezchain-api.exe` on Windows without a special case at the call site.

`tools/package-desktop.sh --target <linux|mac|win|all>` refuses any target that
cannot be built on the current host before it starts work, and records that
target as not built and not verified. The staging builder derives its
electron-builder platform from the host, so a macOS run never starts with a
Linux target.

On this `darwin/arm64` host the unsigned macOS **arm64** `.dmg` and `.zip` were
built from the staged web runtime and frozen API sidecar; the sidecar's native
bridge import was proven inside the frozen build. The packaged app was launched
unattended from both artifacts, but macOS shows a launch-gate dialog before the
main script loads, so the window and the connection screen were not reached.
The exact commands, artifact digests and observed output are in
[macos-gateway-client.md](evidence/desktop/macos-gateway-client.md). The x64
macOS variant was not built, and the Linux AppImage and `.deb` cannot be built
on this host: the packaging tool refuses them instead of cross-building.
Windows is deferred to 0.2.0 by the owner's 7 Dec decision. No signing,
notarization or store approval is configured or claimed. A manually started
workflow, `.github/workflows/desktop-windows.yml`, prepares the Windows build
path (bridge, frozen sidecar, its import smoke test and an unsigned NSIS/zip
installer on `windows-latest`). It has never run, so it proves nothing yet.

For the embedded macOS **arm64** package, the native bridge import was proven
inside the frozen build, the packaged app was launched, and the fuse wire was
read back from the packaged binary. The window was not driven past first-run
setup, and the x64 macOS variant was not built because the frozen sidecar is
host-native. Signing and notarisation are configured but not yet exercised: they
need the owner-held Developer ID certificate and notary profile described below.
See [evidence/desktop/macos-app.md](evidence/desktop/macos-app.md)
for the build, fuse and signature record,
[docs/FIRST-OPEN.md](FIRST-OPEN.md) for install paths, the mode warning and
the data/log locations, and [docs/RELEASES.md](RELEASES.md) for the status
vocabulary.

## macOS signing and notarisation

The macOS package is hardened: hardened runtime, the entitlements in
`apps/desktop/resources/entitlements.mac.plist`, and Electron fuses that disable
`ELECTRON_RUN_AS_NODE`, `NODE_OPTIONS` and the inspector, enable cookie
encryption, and load the app only from an integrity-checked `app.asar`. The
`afterSign` hook submits the signed app to Apple's notary service when the
operator supplies the credentials. Nothing is stored in the repository.

Required, owner-held:

- **Certificate** — a `Developer ID Application` certificate from the Apple
  Developer Program, installed in the login keychain. Not `Apple Distribution`
  and not `Mac Developer`: those cannot sign a direct download.
- **Identity name** — the exact keychain identity, for example
  `Developer ID Application: Jane Doe (ABCDE12345)`. List it with
  `security find-identity -v -p codesigning`.
- **Notary profile** — a `notarytool` keychain profile created once with
  `xcrun notarytool store-credentials ezchain-notary --apple-id <apple-id> --team-id <TEAMID> --password <app-specific-password>`.

Then:

```bash
CSC_NAME="Developer ID Application: Jane Doe (ABCDE12345)" \
APPLE_KEYCHAIN_PROFILE=ezchain-notary \
bash tools/package-desktop.sh --target mac
```

Verify the signature, the ticket and the fuses:

```bash
codesign --verify --deep --strict apps/desktop/dist/mac-arm64/ezCHAIN.app
spctl -a -vv apps/desktop/dist/mac-arm64/ezCHAIN.app
xcrun stapler validate apps/desktop/dist/mac-arm64/ezCHAIN.app
node apps/desktop/scripts/check-fuses.cjs apps/desktop/dist/mac-arm64/ezCHAIN.app/Contents/MacOS/ezchain
```

Without `CSC_NAME`/`CSC_LINK` the build stays unsigned on purpose, and without
`APPLE_KEYCHAIN_PROFILE` the notarisation hook is skipped.

## Security

- No public listener; as a host, both sidecars bind `127.0.0.1` on ephemeral ports.
- A local host's token is generated locally, stored 0600, and injected by the Next server
  only. A remote shell generates none; it stores the host's token in the OS keychain and
  sends it only to that host.
- A remote or SSH-attached shell sends only `GET`/`HEAD` to an allowlist of read paths,
  drops every credential header the renderer supplies, attaches only its stored token, and
  renders a local page with no order form. Approvals and execution stay on the host.
- No Node integration in the renderer; `contextIsolation` and sandbox are on when the OS
  permits Chromium's sandbox. Electron-builder's AppImage launcher may add `--no-sandbox`
  on hosts without unprivileged user namespaces.
- Only the setup window receives setup controls. The dashboard and remote views get no
  `finishSetup` or `backupNow` call, and the supervisor accepts a setup change only from
  the setup window's own renderer, so a script on the loaded page cannot stop the host,
  move its data or re-point the view.
- External links open in the system browser; navigation outside the local origin is
  blocked. A remote view cannot navigate to the host's web app.
- There are no keys, signing or live execution in this build. The setup screen offers
  `PAPER` only and the API is started with `EZCHAIN_EXECUTION_MODE=paper`; `live_execute` is
  false.
- The deployment token value is never logged. The screen reports where it is stored, and
  the summary it renders contains no secret.

## Verification

The setup decisions are pinned by the desktop unit tests: they assert that the displayed
paths are the paths handed to the API, that a backup is a consistent copy which restores,
that a bad backup path is refused at setup with its reason, and that no secret reaches a
summary, a page or a log line. They also cover the local to local re-run teardown, the
setup-window-only bridge and the integrity check on the written snapshot.

See [docs/evidence/desktop/linux-app.md](evidence/desktop/linux-app.md) for the launch,
paper flow, persistence and crash-recovery record.

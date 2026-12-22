# Evidence — Linux desktop package (AppImage and .deb)

Host: Omarchy on Arch, kernel `7.3.10-1-omarchy`, Wayland session, Node 22.24.0,
pnpm 9.15.9, python 3.11.18. Commit `ace20c61c06d4ab587014efb4ee9b07154320512`
(`fix/628-linux-desktop`), built and recorded 2026-12-21 (UTC+05:30). Nothing here
is signed; no `dpkg` is installed on this host.

## Build

The worktree was installed from the lock, then packaged with the repository's own
script. PyInstaller is not in the shared project venv, so a field venv was made from
`requirements.lock` plus PyInstaller 6.22.3 and passed through `EZCHAIN_PYINSTALLER`.

```bash
pnpm install --prefer-offline --frozen-lockfile
uv venv --python 3.11 venv && uv pip install -r requirements.lock && uv pip install pyinstaller==6.22.3
EZCHAIN_PYINSTALLER=<field venv>/bin/pyinstaller bash tools/package-desktop.sh --target linux
```

The `.deb` step needs `libcrypt.so.1`, which this host does not ship (it has
`libcrypt.so.2` from `libxcrypt`): electron-builder's bundled `fpm` runs a portable
Ruby linked against the legacy name. The `.deb` was built with Arch's
`libxcrypt-compat` `libcrypt.so.1` on `LD_LIBRARY_PATH`. The AppImage needs no shim.

```console
$ EZCHAIN_PYINSTALLER=... bash tools/package-desktop.sh --target linux
  • building        target=AppImage arch=x64 file=dist/ezCHAIN-0.1.0-x86_64.AppImage
  • building        target=deb arch=x64 file=dist/ezCHAIN-0.1.0-amd64.deb
package-desktop: linux built unsigned from this checkout
```

| Artifact | Size | SHA-256 |
|---|---|---|
| `apps/desktop/dist/ezCHAIN-0.1.0-x86_64.AppImage` | 195115865 bytes | `cd9a8ac83f2bf4285ad7026ee4b2862defefc1b929bced19331d000368cb89fe` |
| `apps/desktop/dist/ezCHAIN-0.1.0-amd64.deb` | 165137696 bytes | `ca7bb930290b5bb189c12248a78866818ad758bff35d6e4d96325472d4aa94f3` |

## The .deb (read with bsdtar; dpkg-deb is not installed)

```bash
bsdtar -xf ezCHAIN-0.1.0-amd64.deb debian-binary control.tar.xz data.tar.xz
```

- `debian-binary`: `2.0`
- control members: `control`, `md5sums` (356 entries), `postinst`, `postrm`
- `control`:
  - `Package: ezchain`, `Version: 0.1.0`, `Architecture: amd64`, `Installed-Size: 400998`
  - `Depends: libgtk-3-0, libnotify4, libnss3, libxss1, libxtst6, xdg-utils, libatspi2.0-0, libayatana-appindicator3-1`
  - `Recommends: libappindicator3-1`, `License: AGPL-3.0-or-later`
- `data.tar.xz` unpacks to 410622173 bytes. It carries `opt/ezCHAIN/` (the app,
  `resources/backend`, `resources/web.tar.gz`) and, as legal files,
  `opt/ezCHAIN/resources/LICENSE`, `NOTICE` and `TRADEMARKS.md`.
- `/usr/share/applications/ezchain.desktop` (`Exec=/opt/ezCHAIN/ezchain`, `Icon=ezchain`)
  and `/usr/share/icons/hicolor/512x512/apps/ezchain.png`.
- The packaged executable's md5 matches its `md5sums` entry
  (`9df018d666e3ffc5ab0a2c741547f870  opt/ezCHAIN/ezchain`).

The `.deb` was not installed: no `dpkg` on this host.

## Launch and paper trade

The app was launched with an isolated profile: `HOME` and every `XDG_*` directory
under a scratch directory, `--user-data-dir` inside it, and the window closed again
by the test. No user data is touched.

- `node apps/desktop/e2e/launch-check.mjs apps/desktop/dist/ezCHAIN-0.1.0-x86_64.AppImage`
  (with `APPIMAGE_EXTRACT_AND_RUN=1`, FUSE 2 is not installed):
  `launch-check: ok: ezCHAIN-0.1.0-x86_64.AppImage started and reached the connection screen`.
- `node apps/desktop/e2e/paper-flow.mjs apps/desktop/dist/linux-unpacked/ezchain <profile>`:
  first run shows the setup window, setup writes `host.json` and a 0600 64-hex
  `api-token`, the dashboard renders, both sidecars listen on `127.0.0.1` only,
  `/readyz` answers `{"status":"ready","db":"ok","migration":"embedded",...}`,
  `/desktop-health` answers 200, a paper buy and a 100% reduce-only sell both fill,
  the orders and ledger survive a quit and relaunch, and no process is left behind.

The same flow run against the AppImage reaches the dashboard, /readyz, the buy and
the sell, but two checks fail or are unproven there:

- A quit can leave Electron's renderer and helper processes alive: the AppImage
  runtime forks, so a signal to the wrapper does not reach the app.
- The AppImage's Electron binary sometimes segfaults at startup (exit 139) with no
  page opened; `launch-check` passed in several runs and produced nothing in others.

## The post-setup stall

During the AppImage and unpacked runs, `/healthz` stopped answering for 15-20 s
shortly after first-run setup, and the supervisor's watchdog restarted the API
(`watchdog: api unhealthy; restarting` in `logs/desktop.log`). The API ignored
SIGTERM during that window, so its event loop was blocked. A controlled probe shows
the mechanism: with a second process holding the SQLite write lock, a paper order
blocked the API's event loop for 23.9 s (`/healthz` stalled, then answered), because
SQLite access runs synchronously on the loop with a 30 s busy timeout. The exact
holder during startup was not identified.

## Tests

```console
$ pnpm --filter @ezchain/desktop test
# tests 40
# pass 40
# fail 0
legal files: ok (3 staged: LICENSE, NOTICE, TRADEMARKS.md)

$ node --test "tools/release/test/*.test.cjs"   # the directory form is refused by node 22
ok 1..12, # pass 11, # fail 0, # skipped 1 (macOS dry run is refused on this host)
```

## The AppImage through FUSE (2026-12-22)

The package was rebuilt from the same unpacked app with electron-builder's `appimage`
toolset 1.0.3, whose runtime carries its own FUSE library. FUSE 2 is not installed on
this host. `e2e/launch-check.mjs` was run ten times in a row on it:

```text
through FUSE: 10/10 reached the connection screen, 0/10 left processes
```

With `APPIMAGE_EXTRACT_AND_RUN=1` the old and the new package both reached the screen 5 of
5 times, and both left processes behind after the wrapper was stopped, because the wrapper
does not pass the signal on. The start-up crash of the old package was not reproduced.

## Not tested

- Installing or upgrading the `.deb` (no `dpkg` on this host).
- Signing, notarisation, tray icon rendering, and macOS or Windows packages.

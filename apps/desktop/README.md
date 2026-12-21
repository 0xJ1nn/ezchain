# ezCHAIN desktop shell

Electron supervisor for the native app. It starts a frozen FastAPI sidecar on an embedded
SQLite database and a traced Next.js server, both on private loopback ports, then opens a
native window. Closing the window hides to the tray; a watchdog restarts either sidecar.

Build from the repository root:

```bash
pnpm install --frozen-lockfile
EZCHAIN_PYINSTALLER=.venv/bin/pyinstaller bash tools/package-desktop.sh --target linux  # AppImage + .deb
bash tools/build-desktop.sh            # unpacked build only
```

`tools/package-desktop.sh --target linux` stages the app and then packages it;
`tools/build-desktop.sh` stops after staging. Prerequisites and the `.deb`
`libcrypt.so.1` note are in [`docs/DESKTOP.md`](../../docs/DESKTOP.md).

User/operator documentation: [`docs/DESKTOP.md`](../../docs/DESKTOP.md).

# Evidence: clean-container install (2026-12-07)

Candidate: `fix/497-fresh-host-evidence`, based on `origin/main` `446b322f` (the
recorded run; later `origin/main` merges up to `568f92ee` touch no install-path file).
Host: `darwin/arm64` macOS, Docker through Colima (`docker info`: engine 29.5.2,
Ubuntu 24.04.4 LTS).
Harness: `tests/install/test_container_install.sh` in a privileged
`docker:28-dind` container. The harness userland is the dind image's Alpine; the
stack images it starts are Debian-based and the Docker engine underneath is Ubuntu
24.04. The probe below runs the real `tools/install/install.sh`.

## Command

```console
$ ezchain-heavyq run --name "b14 497 dind install 4" -- tests/install/test_container_install.sh
```

## Releases

Both archives are packaged from this worktree with
`tools/install/package-release.sh --worktree`; they are not published releases.

| Tag | SHA-256 |
|---|---|
| `v0.0.0-installtest` | `d5bb455efa0b32eb641f13933717ae12444e804bc3a83c8bcc226849197cbbdb` |
| `v0.0.1-installtest` | `cb0595a664a1109de18e5a079a338407e751237cf99fe1c0d036af6d59414bf6` |

## What the run proves

The installer verifies the archive digest (`verified SHA-256 d5bb455e…`), starts the
Compose stack (Postgres, the Alembic migration job, the API, the web app, Caddy) and
waits for the edge:

```console
waiting for the edge at http://127.0.0.1:8080 (up to 300s)
```

It printed that line three times: the first install, the same-tag rerun and the
upgrade. The final line of the run:

```console
PASS: clean-container install, health checks, loopback-only operations, same-tag rerun, and v0.0.0-installtest -> v0.0.1-installtest upgrade
```

The assertions, in `tests/install/test_container_install.sh`:

- `/healthz` reports `"execution":"paper"` - the API is in PAPER mode.
- `/readyz` reports `"status":"ready"` **and** `"migration":"head"` - the applied
  Alembic revision equals the head of the release (`0045_device_pairing` at the
  base commit), so the fresh host is ready at the migration head, not merely up.
- `/metrics`, `/health`, `/docs`, `/redoc` and `/openapi.json` answer 404 through
  the edge.
- `ezchain.env` contains no key material.
- `ezchain-gateway start --bind 0.0.0.0 --no-tls` with the deployment token
  unset exits 2 and names both the missing TLS and the missing `EZCHAIN_API_TOKEN`,
  so a non-loopback start without them is refused.
- The same-tag rerun leaves `ezchain.env` byte-identical: the secrets are kept.
- The second tag moves the `current` release symlink, creates `backups/`, keeps the
  same secrets and keeps a seeded database row; `/readyz` is ready afterwards.

## What the run changed to become possible

The run was the first on this host, and it found real portability defects that the
branch fixes:

- macOS `tar` wrote extended attributes as AppleDouble `._` members into the
  worktree release; the Linux web build then failed parsing them as source. Fixed
  in `tools/install/package-release.sh` with `COPYFILE_DISABLE=1`, pinned by
  `tests/install/test_install.py`.
- `.dockerignore` excluded `apps/web/playwright.config.ts` but not
  `apps/web/playwright.live.config.ts`, which imports the excluded `e2e/` folder
  and broke `next build` in the web image.
- The web container's Compose healthcheck rendered the dashboard `/`, which can
  exceed the 5 s probe timeout on a loaded host; it now polls the app's static
  `/desktop-health` liveness route.
- `docker cp` into the dind container's `/tmp` is not visible to `docker exec`
  on this engine, so the harness copies the release and installer into `/root`.

## Not verified

- A download from a published release: no release tag is published.
- A plain Ubuntu 24.04 userland for the harness: it was attempted (Docker installed
  from Docker's own repository inside the container), and the nested daemon could
  not start containers under this host's cgroup v2 (`cannot enter cgroupv2 … it is
  in threaded mode`). The dind image is the documented harness, and the recorded run
  is on it.
- systemd or cloud-init at first boot: the cloud-init template is checked by
  `tests/install/test_install.py` (no credential, exact release), but it was not
  booted here.
- TLS termination, public DNS and the firewall example.

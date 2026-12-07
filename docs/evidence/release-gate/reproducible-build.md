# Reproducible release artifact — two clean builds compared

Measured 2026-12-02 on `fix/470-reproducible-build-record`, based on `origin/main` at
`a197cf135c5f4b17d1b7553ac4e4d67c174d247f`. Every digest below is the output of the
command shown next to it. Nothing is inferred, and no run is quoted from an earlier
session.

This covers the release-gate item in issue #470: do two clean builds of an artifact the
release actually ships produce identical bytes? The artifact measured here is the shipped
operator CLI, `ezchain-cli` (ADR-0050). Container images and the web bundle are stated as
not verified below, with the reason.

## Environment

macOS 27.3 (Darwin, arm64), Apple silicon, 8 GB RAM. `cargo 1.100.0 (3acc79c0c
2026-11-05)`, `rustc 1.100.0 (0ef1bc386 2026-11-09)`, host
`aarch64-apple-darwin`. The two builds ran through `ezchain-heavyq` (`b010-470
fresh-target builds`), after every heavy job ahead of it had finished.

## Method

Two checkouts of the same commit at **different absolute paths**:

| Checkout | Path | `git status --porcelain -uno` |
|---|---|---|
| a | `/Users/0xj1n/Projects/ezchain/.worktrees/b010/470` | empty |
| b | `/Users/0xj1n/Projects/ezchain/.worktrees/b010/470-clean` | empty |

Each build used a **fresh, empty `CARGO_TARGET_DIR`** created for that run, so no artifact
from an earlier build or from the other checkout could be reused:

```sh
cd <checkout>/rust
CARGO_TARGET_DIR=<out>/target-<a|b> cargo build --locked --release -p ezchain-cli
```

The command `cargo clean` was tried first and reported `Removed 0 files` in a worktree
whose `target/` held an earlier binary, so it was not trusted; the separate empty target
directory is what makes the build clean.

## Result

| Build | SHA-256 | Size |
|---|---|---|
| a | `7202e2a3212e0574a58097741e358ec61a13146ef105e36a8975668ace375a4f` | 476112 bytes |
| b | `7202e2a3212e0574a58097741e358ec61a13146ef105e36a8975668ace375a4f` | 476112 bytes |

`cmp` on the two binaries: **identical**. `cargo build` finished in 0.89 s and 0.36 s
respectively; the crate has no dependencies, so those times are a full compile, not a
cache hit. The differing checkout path did not change the bytes.

Log: `/Users/0xj1n/Projects/ezchain-workspace/labs/company/runs/wave6-fix/repro-build3.log`.

## Not verified, stated plainly

- **Container images.** `tools/release/build-release-images.sh` refuses to run without a
  reachable Docker daemon, and this host has none. No image was built, so no image digest
  is compared. A reproducible image needs a daemon and a builder that pins file order and
  timestamps (BuildKit with `rewrite-timestamp=true`, or `SOURCE_DATE_EPOCH` support in
  every stage); that is not claimed here.
- **Web bundle.** `next build` output was not built twice and compared. It is part of the
  web image, which cannot be built here for the same reason. Byte stability of the Next
  output is therefore not claimed.
- **Python wheels.** Not built twice for this record. `setuptools` writes source mtimes
  into the wheel ZIP; two checkouts made at different times would not match without a
  fixed `SOURCE_DATE_EPOCH` and a normalised archive. This is named as the next artifact
  to measure, not reported as a pass.
- **Cross-host.** Both builds ran on one host and toolchain. Reproducibility across
  operating systems or rustc versions is not tested.

# Release gate evidence — 2026-12-06

Measured on commit `562cc8d284ab06a24ff13629106c44f87511aac7` (`origin/main`, branch `fix/b010-release-evidence`).
This record is honest about what was run on this host and what was not. Nothing is inferred.

## Host

- macOS (Darwin arm64), Apple M3, 8 GB RAM.
- No Docker daemon available on this host during this run.
- No clean-clone workspace was prepared; commands ran in an existing worktree.

## Commands run (this commit)

| Check | Command | Result |
|---|---|---|
| Migration chain | `env -u PYTHONPATH PYTHONPATH="$PWD:$PWD/packages/adapters/src:$PWD/packages/core-py/src:$PWD/packages/sdk-py/src:$PWD/apps/api/src" /Users/0xj1n/Projects/ezchain/.venv/bin/python -m tools.ops chain --json` | `chain: ok — 32 revisions, head 0032_risk_limit_settings` (problems: []) |
| Link check | `node tools/check-links.mjs` | `links: ok` |
| Secret scan | `node tools/check-secrets.mjs` | `secrets: ok` |
| Docs check (this branch adds the tool) | `python tools/check-docs.py` | not present on this base commit (landed in PR #709) — **not verified** here |

## Not verified (required by #471, not run on this host)

These items remain unexercised. The acceptance criterion for #471 is not met by this record.

| Required item | Exact command | Status |
|---|---|---|
| Full gate on a clean clone | `git clone <repo> /tmp/ezchain-clean && cd /tmp/ezchain-clean && bash tools/ci.sh` | **not verified** — no clean clone prepared; `bash tools/ci.sh` not run in this session (heavy, 8 GB shared host, queue required) |
| Stress harness clean | `tools/stress/run.sh --self-test` then `tools/stress/run.sh --mode all --base-url http://127.0.0.1:8000` against a disposable PAPER API | **not verified** — no disposable PAPER stack started; Docker daemon absent |
| Publication audit free of blocking findings | `python3 tools/publication_audit.py --issues <export.json> --strict` (requires issue export input) | **not verified** — no issue export provided; tool requires `--issues` or `--draft` input |

## Honest outcome

#471 is **not closed by this record**. This file records the commands and results that were actually observed at `562cc8d284ab06a24ff13629106c44f87511aac7` on 2026-12-06, and names the unverified items with exact commands. A clean-clone gate, stress run, and publication audit must be run and recorded before #471 can be closed.


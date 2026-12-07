# Clean-clone release gate record (issue #471)

Scope: prove the release gate on a machine that has never built the checkout - the paper
suite green, the stress harness with zero findings, and the publication audit with zero
blocking findings - all at one commit. The release gate runs once at the release
candidate (docs/RELEASES.md §6), so this file records what was measured now and the
template the release candidate fills in.

Measured 2026-12-07 at `origin/main` commit `8ef56e5dfdcf633b600c5b8738b0cee9921a2d31`,
on macOS (Darwin, arm64), Apple M3, 8 GB RAM, Python 3.11.18 in the shared `.venv`.

## The clean clone

```bash
TMP=<session temp dir>
git clone /Users/0xj1n/Projects/ezchain "$TMP/ezchain-clean-471"
cd "$TMP/ezchain-clean-471" && git checkout 8ef56e5d
git status --porcelain   # (empty)
git rev-parse HEAD      # 8ef56e5dfdcf633b600c5b8738b0cee9921a2d31
```

The clone has no `.venv` and no `node_modules`: it is a checkout that has never been
built. The checks below therefore used the shared checkout's tool binaries while pointing
imports at the clone (`PYTHONPATH` prefixed with the clone's sources), the same declared
channel the gate uses for clone runs (`EZCHAIN_GATE_PYTHONPATH` in `tools/ci.sh`). The
install itself was **not** run in the clone, so "the install works" is not claimed here.

## Checks that ran on the clone

Every command below ran in the clone at `8ef56e5d`:

| Command | Result |
|---|---|
| `node tools/build-tokens.mjs --check` | `tokens: ok` (exit 0) |
| `.venv/bin/python tools/check-language-map.py` | `language-map: ok - 28 declared layers and crates, no undeclared edge` (exit 0) |
| `node tools/check-wireframe.mjs` | `wireframe: ok (32 pages, 32 files)` (exit 0) |
| `node tools/check-links.mjs` | `links: ok` (exit 0) |
| `node tools/check-secrets.mjs` | `secrets: ok` (exit 0) |
| `.venv/bin/python tools/check_pins.py --fast` | `pins: ok - exact, hashed and covering their sources (requirements.lock 51, requirements-runtime.lock 37, requirements-keyring.lock 9; node locked)` (exit 0) |
| `.venv/bin/python tools/check-licences.py` | `licences: ok` (exit 0; it inventories the shared venv's installed metadata, since the clone has no venv) |
| `.venv/bin/python -m tools.stress --self-test` | `self-test: ok` (exit 0) |

## Publication audit

The input is the live open issue export, as the tool documents:

```bash
gh issue list --repo 0xJ1nn/ezchain --state open --limit 300 \
  --json number,title,body,labels > issues.json
.venv/bin/python tools/publication_audit.py --issues issues.json --json
# exit=1
```

Result: **149 items checked, 53 findings** as the tool counts them (unique issue +
kind; 65 individual matches in the `--json` list), exit `1`.

| Kind | Severity | Matches |
|---|---|---|
| `no-acceptance` | block | 18 |
| `internal-id` | block | 10 |
| `assistant-name` | block | 4 |
| `board-vocabulary` | review | 18 |
| `no-labels` | review | 15 |

The 32 blocking matches (25 issue + kind pairs) are on issues #556, #588, #601, #602,
#603, #604, #609, #626, #627, #628, #629, #630, #679, #689, #703, #704, #705, #706, #707
and #736. **The publication audit is therefore not clean at this commit**: the gate is
red until those issue texts are fixed or reclassified. That is a finding of this record,
not a waiver.

## Stress harness

`--self-test` passed (above). The full harness exercises a running paper API, which this
record did not start (no background server in this batch); at the release candidate it is:

```bash
.venv/bin/python -m tools.stress --mode all --report-dir <dir> --json
# expected: findings: 0 (a non-zero count blocks the release)
```

## Not run here, and why

| Gate | State | Why |
|---|---|---|
| clean-clone **install** (`tools/setup-python.sh`, `tools/setup-web.sh`) | not run | the full gate and its install are lead-only in wave 7; a second venv/node_modules on the 8 GB host is the lead's call at the RC |
| paper suite on the clone (`bash tools/ci.sh`, `pytest -q`) | not run | the full gate is never run by a worker in wave 7 |
| stress harness against a running API (`--mode all`) | not run | needs the paper API and web running; `--self-test` is the part that runs without a server |
| publication audit with zero blocking findings | **red** | 32 blocking matches on 20 issues in the current open issue text (above) |

## Release-candidate record (fill at the RC commit)

| Field | Value |
|---|---|
| RC commit (full SHA) | |
| Date / operator | |
| Clone path (outside the checkout) | |
| `git status --porcelain` in the clone | |
| `bash tools/ci.sh` final line | |
| Paper suite counts | |
| Stress harness command, report path, findings count | |
| Publication audit command, items checked, blocking findings | |
| Each of the three gates ran at the same commit | yes / no |

Acceptance rule: the three gates must be green **at one commit**. A field that is empty,
a count that is missing, or a gate that ran at a different commit means the release gate
is not proven.

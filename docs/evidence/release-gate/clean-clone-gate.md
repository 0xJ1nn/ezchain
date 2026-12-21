# Clean-clone release gate record (issue #471)

Scope: prove the release gate on a machine that has never built the checkout - the paper
suite green, the stress harness with zero findings, and the publication audit with zero
blocking findings - all at one commit. The release gate runs once at the release
candidate (docs/RELEASES.md §6), so this file records what was measured now and the
template the release candidate fills in.

Measured 2026-12-07 at `origin/main` commit `a9ee113a06180c6c650429e43279626f836760e3`,
on macOS (Darwin, arm64), Apple M3, 8 GB RAM, Python 3.11.18 in the shared `.venv`.

**Status at this commit: the release gate is NOT green.** One of the three gates (the
publication audit) is red on the owner's issue texts, and the other two need a full,
unshared run of the gate: the paper suite runs as the full gate and the stress harness
needs a running paper API.
The sections below record what ran, what did not, and what is still open for each gate.

## The clean clone

```bash
TMP=<session temp dir>
git clone <checkout> "$TMP/ezchain-clean-471"
cd "$TMP/ezchain-clean-471" && git checkout a9ee113a
git status --porcelain   # (empty)
git rev-parse HEAD      # a9ee113a06180c6c650429e43279626f836760e3
```

The clone has no `.venv` and no `node_modules`: it is a checkout that has never been
built. The checks below therefore used the shared checkout's tool binaries while pointing
imports at the clone (`PYTHONPATH` prefixed with the clone's sources), the same declared
channel the gate uses for clone runs (`EZCHAIN_GATE_PYTHONPATH` in `tools/ci.sh`). The
install itself was **not** run in the clone, so "the install works" is not claimed here.

## Checks that ran on the clone

Every command below ran in the clone at `a9ee113a`:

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

Result: **148 items checked, 81 findings** as the tool counts them (unique issue +
kind), exit `1`.

| Kind | Severity | Matches |
|---|---|---|
| `no-acceptance` | block | 19 |
| `internal-id` | block | 10 |
| `assistant-name` | block | 4 |
| `board-vocabulary` | review | 32 |
| `no-labels` | review | 16 |

The 33 blocking matches are on 21 issues: #556, #588, #601, #602, #603, #604, #609, #626,
#627, #628, #629, #630, #679, #689, #703, #704, #705, #706, #707, #736 and #760.
**The publication audit is therefore not clean at this commit**: the gate is red until
those issue texts are fixed or reclassified. The issue texts are the owner's; the
decision to publish the cleaned release issues is #488 (OWNER). That is a finding of this
record, not a waiver.

## Stress harness

`--self-test` passed (above). The full harness exercises a running paper API, which this
record did not start (no background server in this run); at the release candidate it is:

```bash
.venv/bin/python -m tools.stress --mode all --report-dir <dir> --json
# expected: findings: 0 (a non-zero count blocks the release)
```

## Not run here, and why

| Gate | State | Owner / why |
|---|---|---|
| clean-clone **install** (`tools/setup-python.sh`, `tools/setup-web.sh`) | not run | deferred to the RC: the full gate and its install need the 8 GB host to themselves; a second venv/node_modules is an owner decision at the RC |
| paper suite on the clone (`bash tools/ci.sh`, `pytest -q`) | not run | deferred to the RC: the full gate is run once, on an unshared host |
| stress harness against a running API (`--mode all`) | not run | at the RC: it needs the paper API and web running; `--self-test` is the part that runs without a server |
| publication audit with zero blocking findings | **red** | OWNER: 33 blocking matches on 21 issues in the current open issue text (above); #488 owns the cleanup and publishing decision |

Release gate: **blocked**. The acceptance rule below is unchanged; no prose waiver is
recorded here.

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

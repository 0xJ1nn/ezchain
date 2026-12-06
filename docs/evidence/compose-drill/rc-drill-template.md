# Compose drill at the release candidate — record template

Issue #231 asks for a re-drill of the Docker stack at the current migration head. The
static phase runs on any host and is recorded in [README.md](README.md). The container
phases need a Docker daemon, and the owner decided (7 Dec 2026) that the drill runs once,
at the release candidate, by the lead, with workers paused. This file is the record to
fill in at that run.

Rules for the record:

- Every field is filled from a command's output, or it is `not run` with the reason.
- An empty field is not a pass. A refusal (`exit=2`) is not a pass either.
- The migration revision is named in this record, not inferred from a date.
- Paste the drill's own final line, `drill: ok (compose) at <head>` or the failure.

## Run identity

| Field | Value |
|---|---|
| Date (UTC) | |
| Operator | |
| Release candidate commit (full SHA) | |
| Branch / tag | |
| Migration head (`python -m tools.ops chain --json` → `head`) | |
| Migration count (`… → revisions`) | |
| Host and OS | |
| Docker version (`docker --version`) | |
| Compose version (`docker compose version`) | |
| Worktree path | |
| Workers paused (owner decision 7 Dec) | yes / no |

## Preconditions

```bash
cd <worktree at the release candidate commit>
git status --short          # expect: clean
python -m tools.ops chain --json
# expect: {"head": "<revision>", "problems": [], "revisions": <n>}

cp infra/.env.example infra/.env
# set POSTGRES_PASSWORD (>= 16 chars) and EZCHAIN_API_TOKEN (>= 32 chars);
# never echo either value into this record.
```

## The command

```bash
bash tools/ops/drill.sh --dest <directory for the dump>
echo "exit=$?"
```

The drill starts its own `ezchain-verify` project, exercises the stack, and tears it down
(volumes included) unless `--keep` is passed. Do not pass `--keep` for the release record.

## Acceptance criteria (issue #231)

| # | Criterion | Result (pass / fail / not run) | Evidence |
|---|---|---|---|
| 1 | `docker compose -p ezchain-verify -f infra/compose.yaml up --build -d` brings all services healthy at head | | `up:` and `ready:` lines; `docker compose -p ezchain-verify ps` |
| 2 | A paper buy through the edge succeeds | | `paper:` line: order id, status, quote kind |
| 3 | Reconciliation is ok after the buy | | `paper:` line reconciliation verdict |
| 4 | Restart drill passes (cash and positions unchanged) | | `restart:` line, before/after values |
| 5 | Backup drill passes (dump, restore, row count) | | `backup:` line: bytes, sha256, ledger entries restored |
| 6 | Evidence committed with the migration revision named | | this file, migration head above |
| 7 | Teardown removed the project and its volumes | | `teardown:` line; `docker volume ls` has no `ezchain-verify` entry |

## Captured output

```text
<paste the complete drill output here, including the static phase and the final line>
```

## Drill summary

| Field | Value |
|---|---|
| Final line | |
| Exit code | |
| Dump bytes / SHA-256 | |
| Ledger entries in dump / restored | |
| Paper order id | |
| Cash before / after restart | |
| Positions before / after restart | |

## If a phase fails

The drill tears the project down and exits `1`. Record the failing phase, its output and
whether it is a defect in the stack or in the drill, and do not mark the criterion passed.
If the drill refuses to start (`exit=2`), record the refusal text; the run did not happen.

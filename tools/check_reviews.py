#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decide whether a pull request carries the review its diff requires.

A pull request is money-path when its diff touches a protected prefix:

    packages/core-py/   apps/api/alembic/   services/engine/
    services/executor/  packages/adapters/

A money-path diff needs a human approver and one more approval: a second human, or
one independent machine review (ADR-0061). Any other diff needs one approver. An
approver is an ``APPROVED`` review, or a comment by an ``OWNER``, ``MEMBER`` or
``COLLABORATOR`` whose line begins with ``approved``. The owner's delegated approval
(``approved (orchestrator, delegated by owner per ADR-0061)``) counts as the human
approver. An independent machine review is a comment shaped like::

    independent-review: approve
    sha: <40-hex head commit>
    reviewer-model: <model id>
    author-model: <model id>
    invariants: I1=ok I2=n/a ...
    findings: none open

It counts only when its sha is the current head, its reviewer differs from its author,
its author matches the pull request body's ``Authored-by-model:`` line, findings read
``none open``, and a maintainer wrote it. Several machine reviews count once, and it
counts only on a money-path diff: it is the second review there, never the only one. A
bot login is never an approver. A thread that cannot be read is a refusal, never a pass.

Owner-only changes (this tool, docs/CANARY.md, docs/DECISIONS.md, AGENTS.md,
CONTRIBUTING.md, the LiveSpendLimits defaults, the LIVE_EXECUTOR_SHIPPED line) refuse
any approval but 0xJ1nn's own: only the owner merges them.

    git diff --name-only origin/main...HEAD | python3 tools/check_reviews.py 289
    python3 tools/check_reviews.py 289 -R 0xJ1nn/ezchain --diff changed.txt --json
    python3 tools/check_reviews.py 900 --train

``--train`` checks a train pull request against its parts: each ``train MMDD-HHMM: merge
#N`` commit message names a merged pull request, evaluated at the commit merged into the
train, and the train pull request itself needs a human or delegated approval.

Exit status: ``0`` when the evidence is present, ``1`` when it is missing or unreadable
(the merge gate refuses on any non-zero status), ``2`` on a usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

MONEY_PATHS: tuple[str, ...] = (
    "packages/core-py/",
    "apps/api/alembic/",
    "services/engine/",
    "services/executor/",
    "packages/adapters/",
)
MONEY_APPROVALS = 2
DEFAULT_APPROVALS = 1
MAINTAINER_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
APPROVAL_LINE = re.compile(r"^\s*approved\b", re.IGNORECASE)
DELEGATED_LINE = re.compile(
    r"^\s*approved \(orchestrator, delegated by owner per ADR-0061\)\s*$", re.IGNORECASE
)
MACHINE_APPROVE = "independent-review: approve"
OWNER = "0xJ1nn"
OWNER_ONLY_PATHS: tuple[str, ...] = (
    "tools/check_reviews.py",
    "docs/CANARY.md",
    "docs/DECISIONS.md",
    "AGENTS.md",
    "CONTRIBUTING.md",
    "packages/core-py/src/ezchain_core/live_limits.py",
)
MODE_PATH = "apps/api/src/ezchain_api/mode.py"
SHIPPED_LINE = "LIVE_EXECUTOR_SHIPPED ="
SHA = re.compile(r"^[0-9a-f]{40}$")
TRAIN_MERGE = re.compile(r"^train \d{4}-\d{4}: merge #(\d+)\b")

Runner = Callable[[Sequence[str]], str]


class EvidenceError(Exception):
    """The thread could not be read, so no review can be assumed."""


@dataclass(frozen=True)
class Approval:
    reviewer: str
    source: str


@dataclass(frozen=True)
class Evidence:
    reviews: tuple[Mapping[str, object], ...] = ()
    comments: tuple[Mapping[str, object], ...] = ()
    head: str = ""
    body: str = ""
    commits: tuple[Mapping[str, object], ...] = field(default=())

    @property
    def author_model(self) -> str:
        match = re.search(r"^\s*Authored-by-model:\s*(\S+)", self.body, re.MULTILINE)
        return match.group(1) if match else ""


@dataclass(frozen=True)
class MachineReview:
    """One parsed independent-review comment and why it was or was not accepted."""

    reviewer: str
    accepted: bool
    reason: str


@dataclass(frozen=True)
class Verdict:
    money_path: tuple[str, ...]
    required: int
    approvers: tuple[Approval, ...]
    machine_ignored: tuple[str, ...] = ()
    owner_only: tuple[str, ...] = ()

    @property
    def satisfied(self) -> bool:
        return len(self.approvers) >= self.required

    @property
    def mergeable(self) -> bool:
        """Satisfied, and an owner-only change is not resting on a delegated approval."""
        return self.satisfied and not self.owner_only

    @property
    def owner_only_reason(self) -> str:
        if not self.owner_only:
            return ""
        return f"owner-only change ({', '.join(self.owner_only)}): only 0xJ1nn's own approval merges it"

    def report(self) -> list[str]:
        where = ", ".join(self.money_path) if self.money_path else "no protected path"
        who = ", ".join(f"{a.reviewer} ({a.source})" for a in self.approvers) or "none"
        head = f"{where}; {self.required} distinct approver(s) required"
        lines = [head]
        if self.mergeable:
            lines.append(f"ok — {len(self.approvers)} approver(s): {who}")
        else:
            lines.append(f"refused — {len(self.approvers)} of {self.required}: {who}")
        if self.owner_only:
            lines.append(f"refused — {self.owner_only_reason}")
        for reason in self.machine_ignored:
            lines.append(f"machine review ignored: {reason}")
        return lines


def money_path(paths: Iterable[str]) -> tuple[str, ...]:
    """The protected prefixes a diff touches, sorted; empty when it touches none."""
    touched: set[str] = set()
    for raw in paths:
        path = raw.strip().strip('"').removeprefix("./")
        for prefix in MONEY_PATHS:
            if path.startswith(prefix):
                touched.add(prefix)
    return tuple(sorted(touched))


def owner_only_paths(paths: Iterable[str]) -> tuple[str, ...]:
    """The owner-only files a diff touches, sorted.

    ``docs/DECISIONS.md`` records every decision, this rule's among them, so an edit to
    it is owner-only as a whole: the path alone cannot say which section changed.
    ``apps/api/src/ezchain_api/mode.py`` is owner-only only when the diff changes the
    ``LIVE_EXECUTOR_SHIPPED`` line; ``evaluate`` checks the diff text for that.
    """
    touched: set[str] = set()
    for raw in paths:
        path = raw.strip().strip('"').removeprefix("./")
        if any(path == p or path.startswith(p) for p in OWNER_ONLY_PATHS):
            touched.add(path)
    return tuple(sorted(touched))


def _actor(record: Mapping[str, object]) -> tuple[str, bool]:
    actor = record.get("author")
    if not isinstance(actor, dict):
        return "", False
    login = actor.get("login")
    name = login if isinstance(login, str) else ""
    return name, bool(actor.get("is_bot")) or name.endswith("[bot]")


def _is_maintainer(record: Mapping[str, object]) -> bool:
    return str(record.get("authorAssociation", "")).upper() in MAINTAINER_ASSOCIATIONS


def _is_delegated(record: Mapping[str, object]) -> bool:
    body = record.get("body")
    if not isinstance(body, str):
        return False
    return any(DELEGATED_LINE.match(line) for line in body.splitlines())


def parse_machine_review(comment: Mapping[str, object], evidence: Evidence) -> MachineReview:
    """Read one independent-review comment; the reason names the first unmet condition."""
    body = comment.get("body")
    fields: dict[str, str] = {}
    lines = body.splitlines() if isinstance(body, str) else []
    first = lines[0].strip() if lines else ""
    for line in lines[1:]:
        key, _, value = line.partition(":")
        fields.setdefault(key.strip().lower(), value.strip())
    reviewer = fields.get("reviewer-model", "")
    name = f"machine:{reviewer or '?'}"

    def refuse(reason: str) -> MachineReview:
        return MachineReview(reviewer=name, accepted=False, reason=f"{name}: {reason}")

    if first != MACHINE_APPROVE:
        return refuse("no 'independent-review: approve' first line")
    sha = fields.get("sha", "")
    if not SHA.match(sha):
        return refuse("no 40-hex sha")
    if sha != evidence.head:
        return refuse("stale sha")
    if not reviewer:
        return refuse("no reviewer-model")
    author = fields.get("author-model", "")
    if author and author == reviewer:
        return refuse("same model")
    if not author or author != evidence.author_model:
        return refuse("missing author line")
    if fields.get("findings", "") != "none open":
        return refuse("open findings")
    if not _is_maintainer(comment):
        return refuse("not a maintainer comment")
    return MachineReview(reviewer=name, accepted=True, reason="")


def approvals(evidence: Evidence, *, money: bool) -> tuple[Approval, ...]:
    """One entry per approving login, in the order the evidence appears.

    The machine review counts as one approver under a name of its own, and several
    machine reviews count once. It counts only on a money-path diff, where it is the
    second approval: elsewhere one machine review would pass a diff no human approved.
    """
    found: dict[str, Approval] = {}
    for review in evidence.reviews:
        if str(review.get("state", "")).upper() != "APPROVED":
            continue
        login, bot = _actor(review)
        if login and not bot:
            found.setdefault(login, Approval(login, "review"))
    for comment in evidence.comments:
        login, bot = _actor(comment)
        if not login or bot:
            continue
        if not _is_maintainer(comment):
            continue
        source = "delegated" if _is_delegated(comment) else "comment"
        body = comment.get("body")
        if isinstance(body, str) and any(APPROVAL_LINE.match(line) for line in body.splitlines()):
            previous = found.get(login)
            # The owner's own approval supersedes their delegated one: a later personal
            # comment is what an owner-only change needs.
            if previous is None or (previous.source == "delegated" and source != "delegated"):
                found[login] = Approval(login, source)
    if not money:
        return tuple(found.values())
    for comment in evidence.comments:
        login, bot = _actor(comment)
        if not login or bot:
            continue
        parsed = parse_machine_review(comment, evidence)
        if parsed.accepted:
            found.setdefault("machine", Approval(parsed.reviewer, "independent-review"))
            break
    return tuple(found.values())


def ignored_machine_reviews(evidence: Evidence, *, money: bool) -> tuple[str, ...]:
    reasons: list[str] = []
    for comment in evidence.comments:
        body = comment.get("body")
        if not isinstance(body, str) or not body.lstrip().startswith("independent-review:"):
            continue
        parsed = parse_machine_review(comment, evidence)
        if not parsed.accepted:
            reasons.append(parsed.reason)
        elif not money:
            reasons.append(f"{parsed.reviewer}: not a money-path change")
    return tuple(dict.fromkeys(reasons))


def evaluate(evidence: Evidence, paths: Iterable[str], *, diff: str = "") -> Verdict:
    touched = money_path(paths)
    required = MONEY_APPROVALS if touched else DEFAULT_APPROVALS
    found = approvals(evidence, money=bool(touched))
    owner_only = list(owner_only_paths(paths))
    if SHIPPED_LINE in diff:
        owner_only.extend(p for p in paths if p.strip().endswith(MODE_PATH))
    owner_only = list(dict.fromkeys(owner_only))
    owner_approved = any(a.reviewer == OWNER and a.source != "delegated" for a in found)
    merge_blocked = tuple(owner_only) if owner_only and not owner_approved else ()
    return Verdict(
        money_path=touched,
        required=required,
        approvers=found,
        machine_ignored=ignored_machine_reviews(evidence, money=bool(touched)),
        owner_only=merge_blocked,
    )


def read_paths(lines: Iterable[str]) -> tuple[str, ...]:
    return tuple(line.strip() for line in lines if line.strip())


def _gh(argv: Sequence[str]) -> str:
    done = subprocess.run(["gh", *argv], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        detail = done.stderr.strip().splitlines()
        command = " ".join(argv[:2])
        raise EvidenceError(f"gh {command} failed: {detail[0] if detail else done.returncode}")
    return done.stdout


def _view(repo: str, number: int, fields: str, run: Runner | None) -> Mapping[str, object]:
    argv = ["pr", "view", str(number), "-R", repo, "--json", fields]
    try:
        raw = (run or _gh)(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        raise EvidenceError(f"cannot run gh: {exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise EvidenceError(f"gh printed no usable JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise EvidenceError("gh printed no usable document")
    return payload


def collect(repo: str, number: int, *, run: Runner | None = None) -> Evidence:
    """Read the pull request thread through ``gh``; any failure is an EvidenceError."""
    payload = _view(repo, number, "reviews,comments,headRefOid,body", run)
    reviews, comments = payload.get("reviews"), payload.get("comments")
    if not isinstance(reviews, list) or not isinstance(comments, list):
        raise EvidenceError("gh printed a thread without reviews and comments")
    head, body = payload.get("headRefOid"), payload.get("body")
    return Evidence(
        reviews=tuple(r for r in reviews if isinstance(r, dict)),
        comments=tuple(c for c in comments if isinstance(c, dict)),
        head=head if isinstance(head, str) else "",
        body=body if isinstance(body, str) else "",
    )


def collect_train(
    repo: str, number: int, *, run: Runner | None = None, resolve: Callable[[str], str] | None = None
) -> tuple[Evidence, tuple[tuple[int, str], ...]]:
    """The train pull request's own evidence, and its ``(part number, merged sha)`` pairs."""
    payload = _view(repo, number, "reviews,comments,headRefOid,body,commits", run)
    reviews, comments, commits = payload.get("reviews"), payload.get("comments"), payload.get("commits")
    if not isinstance(reviews, list) or not isinstance(comments, list):
        raise EvidenceError("gh printed a thread without reviews and comments")
    if not isinstance(commits, list):
        raise EvidenceError("gh printed a train without commits")
    head, body = payload.get("headRefOid"), payload.get("body")
    evidence = Evidence(
        reviews=tuple(r for r in reviews if isinstance(r, dict)),
        comments=tuple(c for c in comments if isinstance(c, dict)),
        head=head if isinstance(head, str) else "",
        body=body if isinstance(body, str) else "",
        commits=tuple(c for c in commits if isinstance(c, dict)),
    )
    parts: list[tuple[int, str]] = []
    for commit in evidence.commits:
        message = commit.get("messageHeadline")
        match = TRAIN_MERGE.match(message) if isinstance(message, str) else None
        if not match:
            continue
        sha = _merged_parent(commit, resolve=resolve)
        if not sha:
            raise EvidenceError(f"cannot read the merged parent of train commit #{match.group(1)}")
        parts.append((int(match.group(1)), sha))
    if not parts:
        raise EvidenceError("the train pull request names no merged pull request")
    return evidence, tuple(parts)


def _merged_parent(commit: Mapping[str, object], *, resolve: Callable[[str], str] | None = None) -> str:
    """The sha merged into the train for one train commit (``<merge>^2``)."""
    oid = commit.get("oid")
    if not isinstance(oid, str):
        return ""
    if resolve is not None:
        return resolve(oid)
    done = subprocess.run(
        ["git", "rev-parse", f"{oid}^2"],
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def check_train(
    repo: str,
    number: int,
    paths: Iterable[str],
    *,
    run: Runner | None = None,
    resolve: Callable[[str], str] | None = None,
) -> tuple[bool, list[str]]:
    """Evaluate every part at the sha merged into the train, then the train itself."""
    train, parts = collect_train(repo, number, run=run, resolve=resolve)
    lines: list[str] = []
    ok = True
    for part, sha in parts:
        evidence = collect(repo, part, run=run)
        at_merge = Evidence(
            reviews=evidence.reviews,
            comments=evidence.comments,
            head=sha,
            body=evidence.body,
        )
        part_paths = paths_of(repo, part, run=run)
        part_diff = ""
        if any(p.strip().endswith(MODE_PATH) for p in part_paths):
            part_diff = _diff_text(part, repo, run=run)
        verdict = evaluate(at_merge, part_paths or paths, diff=part_diff)
        ok = ok and verdict.mergeable
        state = "ok" if verdict.mergeable else "refused"
        lines.append(f"#{part} {state} at {sha[:12]}: {'; '.join(verdict.report())}")
    own = evaluate(train, paths)
    # The train itself carries the human or delegated approval (ADR-0061); the parts
    # carry their own reviews, so the train needs one, not the money requirement.
    human = [a for a in own.approvers if a.source != "independent-review"]
    if not human:
        ok = False
        lines.append(f"train refused: {'; '.join(own.report())}")
    else:
        lines.append(f"train ok: {human[0].reviewer} ({human[0].source})")
    return ok, lines


def paths_of(repo: str, number: int, *, run: Runner | None = None) -> tuple[str, ...]:
    """A pull request's changed paths, through gh; an unreadable diff is a refusal."""
    argv = ["pr", "diff", str(number), "-R", repo, "--name-only"]
    return read_paths((run or _gh)(argv).splitlines())


def main(
    argv: Sequence[str] | None = None,
    *,
    run: Runner | None = None,
    resolve: Callable[[str], str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Check the review a pull request needs.")
    parser.add_argument("pr", type=int, help="pull request number")
    parser.add_argument("--repo", "-R", default="0xJ1nn/ezchain", help="owner/repository")
    parser.add_argument(
        "--diff",
        default="-",
        help="file of changed paths, one per line (default: stdin, as `git diff --name-only`)",
    )
    parser.add_argument("--json", action="store_true", help="print the machine-readable verdict")
    parser.add_argument("--train", action="store_true", help="check a train against its parts")
    args = parser.parse_args(argv)

    if args.diff == "-":
        paths = read_paths(sys.stdin)
    else:
        try:
            paths = read_paths(Path(args.diff).read_text(encoding="utf-8").splitlines())
        except OSError as exc:
            print(f"reviews: refused — cannot read the diff: {exc}", file=sys.stderr)
            return 1

    try:
        if args.train:
            ok, lines = check_train(args.repo, args.pr, paths, run=run, resolve=resolve)
            for line in lines:
                print(f"reviews: {line}")
            return 0 if ok else 1
        evidence = collect(args.repo, args.pr, run=run)
        diff_text = ""
        if any(p.strip().endswith(MODE_PATH) for p in paths):
            diff_text = _diff_text(args.pr, args.repo, run=run)
    except EvidenceError as exc:
        print(f"reviews: refused — {exc}", file=sys.stderr)
        return 1

    verdict = evaluate(evidence, paths, diff=diff_text)
    if args.json:
        print(
            json.dumps(
                {
                    "pr": args.pr,
                    "repo": args.repo,
                    "money_path": list(verdict.money_path),
                    "required": verdict.required,
                    "approvers": [
                        {"reviewer": a.reviewer, "source": a.source} for a in verdict.approvers
                    ],
                    "machine_ignored": list(verdict.machine_ignored),
                    "owner_only": list(verdict.owner_only),
                    "satisfied": verdict.satisfied,
                    "mergeable": verdict.mergeable,
                },
                sort_keys=True,
            )
        )
    else:
        for line in verdict.report():
            print(f"reviews: {line}")
    return 0 if verdict.mergeable else 1


def _diff_text(pr: int, repo: str, *, run: Runner | None = None) -> str:
    """The diff of a pull request whose paths might touch the LIVE_EXECUTOR_SHIPPED line.

    An unreadable diff raises: a diff nobody could read is not a diff without the line.
    """
    return (run or _gh)(["pr", "diff", str(pr), "-R", repo])


if __name__ == "__main__":
    sys.exit(main())

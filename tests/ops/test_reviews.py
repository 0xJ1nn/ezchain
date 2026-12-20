# SPDX-License-Identifier: AGPL-3.0-or-later
"""The review gate, decided from a recorded thread and diff — no network.

Every case feeds a saved ``gh pr view --json`` document to the checker, so the decision is
reproducible and each refusal is a test rather than a hope.
"""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from tools.check_reviews import (
    MONEY_PATHS,
    Evidence,
    EvidenceError,
    Verdict,
    collect,
    evaluate,
    main,
    money_path,
)

MONEY = ["packages/core-py/src/ezchain/core/ledger.py"]
OTHER = ["apps/web/src/app/page.tsx"]
HEAD = "a" * 40
OTHER_HEAD = "b" * 40


def review(login: str, state: str = "APPROVED", *, bot: bool = False) -> dict[str, object]:
    return {"author": {"login": login, "is_bot": bot}, "state": state}


def comment(
    login: str, body: str = "approved", assoc: str = "OWNER", *, bot: bool = False
) -> dict[str, object]:
    return {
        "author": {"login": login, "is_bot": bot},
        "authorAssociation": assoc,
        "body": body,
    }


def machine_review(
    *,
    sha: str = HEAD,
    reviewer: str = "deepseek-v4.1-flash-1214",
    author: str = "subq-savant-free",
    findings: str = "none open",
    login: str = "0xJ1nn",
    assoc: str = "OWNER",
    first_line: str = "independent-review: approve",
) -> dict[str, object]:
    body = "\n".join(
        [
            first_line,
            f"sha: {sha}",
            f"reviewer-model: {reviewer}",
            f"author-model: {author}",
            "invariants: I1=ok I2=n/a I3=ok I4=ok I5=n/a I6=n/a I7=n/a I8=n/a I9=ok I10=n/a",
            f"findings: {findings}",
        ]
    )
    return comment(login, body=body, assoc=assoc)


def thread(
    reviews: Sequence[dict[str, object]] = (),
    comments: Sequence[dict[str, object]] = (),
    *,
    head: str = HEAD,
    body: str = "Authored-by-model: subq-savant-free",
) -> str:
    return json.dumps(
        {"reviews": list(reviews), "comments": list(comments), "headRefOid": head, "body": body}
    )


def verdict(
    reviews: Sequence[dict[str, object]] = (),
    comments: Sequence[dict[str, object]] = (),
    paths: Sequence[str] = MONEY,
    *,
    head: str = HEAD,
    body: str = "Authored-by-model: subq-savant-free",
) -> Verdict:
    document = thread(reviews, comments, head=head, body=body)
    return evaluate(collect("0xJ1nn/ezchain", 1, run=lambda argv: document), paths)


@pytest.mark.parametrize("prefix", MONEY_PATHS)
def test_every_protected_prefix_is_money_path(prefix: str) -> None:
    assert money_path([f"{prefix}some/file.py"]) == (prefix,)


@pytest.mark.parametrize(
    "path",
    [
        "apps/web/src/app/page.tsx",
        "docs/WORKFLOW.md",
        "apps/api/src/ezchain/api/routes.py",
        "packages/ui/button.tsx",
        "packages/adapters",
    ],
)
def test_a_path_outside_the_prefixes_is_not_money_path(path: str) -> None:
    assert money_path([path]) == ()


def test_a_money_diff_needs_two_and_another_diff_needs_one() -> None:
    evidence = Evidence()

    assert evaluate(evidence, MONEY).required == 2
    assert evaluate(evidence, OTHER).required == 1


def test_zero_approvals_is_refused() -> None:
    result = verdict()

    assert result.approvers == ()
    assert not result.satisfied
    assert "refused — 0 of 2" in " ".join(result.report())


def test_one_approval_fails_a_money_diff_and_passes_another() -> None:
    reviews = [review("reviewer-a")]

    assert not verdict(reviews).satisfied
    assert verdict(reviews, paths=OTHER).satisfied


def test_two_distinct_approvers_satisfy_a_money_diff() -> None:
    result = verdict([review("reviewer-a"), review("reviewer-b")])

    assert result.satisfied
    assert [a.reviewer for a in result.approvers] == ["reviewer-a", "reviewer-b"]


def test_the_same_reviewer_twice_is_one_approver() -> None:
    result = verdict([review("reviewer-a"), review("reviewer-a")], [comment("reviewer-a")])

    assert [a.reviewer for a in result.approvers] == ["reviewer-a"]
    assert not result.satisfied


def test_a_maintainer_comment_counts_once_however_many_it_says_approved() -> None:
    result = verdict(comments=[comment("0xJ1nn"), comment("0xJ1nn", body="approved again")])

    assert [a.source for a in result.approvers] == ["comment"]
    assert not result.satisfied


def test_a_comment_and_a_review_by_one_login_are_still_one_approver() -> None:
    assert len(verdict([review("reviewer-a")], [comment("reviewer-a")]).approvers) == 1


def test_two_maintainer_comments_satisfy_a_money_diff() -> None:
    assert verdict(comments=[comment("reviewer-a"), comment("reviewer-b")]).satisfied


@pytest.mark.parametrize(
    "body",
    [
        "not approved yet",
        "I read the diff and it is fine",
        "requested changes: approved flows still leak",
        "**approved**",
        "looks good, approved",
    ],
)
def test_a_comment_that_does_not_begin_a_line_with_approved_does_not_count(body: str) -> None:
    assert verdict(comments=[comment("reviewer-a", body=body)]).approvers == ()


def test_an_approved_line_inside_a_longer_comment_counts() -> None:
    body = "Read it.\n\napproved\n"

    assert len(verdict(comments=[comment("reviewer-a", body=body)]).approvers) == 1


def test_a_comment_without_a_maintainer_association_does_not_count() -> None:
    assert verdict(comments=[comment("stranger", assoc="NONE")]).approvers == ()


def test_a_bot_approval_never_counts() -> None:
    result = verdict(
        [review("reviewer-a"), review("automation[bot]", bot=True)],
        [comment("codex-connector", bot=True)],
    )

    assert [a.reviewer for a in result.approvers] == ["reviewer-a"]
    assert not result.satisfied


def test_a_changes_requested_or_dismissed_review_does_not_count() -> None:
    reviews = [review("reviewer-a", "CHANGES_REQUESTED"), review("reviewer-b", "DISMISSED")]

    assert verdict(reviews).approvers == ()


def test_an_unreadable_thread_is_refused_not_passed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")

    def broken(argv: Sequence[str]) -> str:
        raise EvidenceError("gh pr view failed: HTTP 503")

    with pytest.raises(EvidenceError, match="503"):
        collect("0xJ1nn/ezchain", 1, run=broken)

    code = main(["1", "--diff", str(changed)], run=broken)

    assert code == 1
    assert "refused" in capsys.readouterr().err


def test_malformed_json_is_refused() -> None:
    with pytest.raises(EvidenceError, match="no usable JSON"):
        collect("0xJ1nn/ezchain", 1, run=lambda argv: "not json")


def test_a_document_without_reviews_and_comments_is_refused() -> None:
    with pytest.raises(EvidenceError, match="without reviews and comments"):
        collect("0xJ1nn/ezchain", 1, run=lambda argv: json.dumps({"author": {"login": "x"}}))


def test_the_cli_reads_the_diff_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = thread([review("reviewer-a"), review("reviewer-b")])
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(MONEY) + "\n"))

    code = main(["1", "--json"], run=lambda argv: document)

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["money_path"] == ["packages/core-py/"]
    assert payload["required"] == 2
    assert payload["satisfied"] is True


def test_the_cli_reads_the_diff_from_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(OTHER) + "\n", encoding="utf-8")

    code = main(["1", "--diff", str(changed)], run=lambda argv: thread([review("reviewer-a")]))

    assert code == 0
    assert "no protected path" in capsys.readouterr().out


def test_the_cli_exits_one_when_a_money_diff_lacks_the_second_approval(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")

    code = main(["1", "--diff", str(changed)], run=lambda argv: thread([review("reviewer-a")]))

    assert code == 1
    assert "refused — 1 of 2" in capsys.readouterr().out


def test_the_cli_refuses_an_unreadable_diff_file(tmp_path: Path) -> None:
    code = main(["1", "--diff", str(tmp_path / "absent.txt")])

    assert code == 1


# --- ADR-0061: the independent machine review -------------------------------------------------


def test_a_machine_review_alone_is_refused_on_a_money_diff() -> None:
    result = verdict(comments=[machine_review()])

    assert [a.reviewer for a in result.approvers] == ["machine:deepseek-v4.1-flash-1214"]
    assert not result.satisfied
    assert "refused" in " ".join(result.report())


def test_a_human_approval_plus_a_machine_review_satisfies_a_money_diff() -> None:
    result = verdict([review("reviewer-a")], [machine_review()])

    assert result.satisfied
    assert [a.source for a in result.approvers] == ["review", "independent-review"]


def test_two_machine_reviews_count_once() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(), machine_review(reviewer="another-model")],
        paths=MONEY,
    )

    assert [a.reviewer for a in result.approvers] == [
        "reviewer-a",
        "machine:deepseek-v4.1-flash-1214",
    ]


def test_a_machine_review_does_not_approve_a_non_money_diff() -> None:
    result = verdict(comments=[machine_review()], paths=OTHER)

    assert result.approvers == ()
    assert not result.satisfied
    assert "not a money-path change" in " ".join(result.report())


def test_a_valid_machine_review_then_a_new_push_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review()],
        head=OTHER_HEAD,
    )

    assert not result.satisfied
    assert "stale sha" in result.report()[-1]


def test_a_machine_review_by_the_author_model_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(reviewer="subq-savant-free")],
    )

    assert not result.satisfied
    assert "same model" in result.report()[-1]


def test_a_machine_review_whose_author_disagrees_with_the_pr_body_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(author="another-model")],
    )

    assert not result.satisfied
    assert "missing author line" in result.report()[-1]


def test_a_machine_review_with_open_findings_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(findings="1 open")],
    )

    assert not result.satisfied
    assert "open findings" in result.report()[-1]


def test_a_machine_review_from_a_non_maintainer_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(assoc="NONE")],
    )

    assert not result.satisfied


def test_a_machine_review_that_requests_changes_is_refused() -> None:
    result = verdict(
        [review("reviewer-a")],
        [machine_review(first_line="independent-review: changes requested")],
    )

    assert not result.satisfied


def test_a_malformed_machine_review_is_refused() -> None:
    body = "independent-review: approve\nsha: short\n"

    assert not verdict([review("reviewer-a")], [comment("0xJ1nn", body=body)]).satisfied


def test_a_delegated_approval_counts_as_the_human_approver() -> None:
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)\n\nci.sh: 0"
    )

    result = verdict(comments=[delegated, machine_review()])

    assert result.satisfied
    assert [a.source for a in result.approvers] == ["delegated", "independent-review"]


# --- ADR-0061: the train mode ------------------------------------------------------------------


def train_document(
    parts: Sequence[tuple[int, str]], *, approvals: Sequence[dict[str, object]] = ()
) -> str:
    return json.dumps(
        {
            "reviews": [],
            "comments": list(approvals),
            "headRefOid": HEAD,
            "body": "train 1218-1200: #1 #2\n\nAuthored-by-model: subq-savant-free",
            "commits": [
                {"oid": str(number) * 40, "messageHeadline": f"train 1218-1200: merge #{number} (x)"}
                for index, (number, _) in enumerate(parts, start=1)
            ],
        }
    )


def test_a_train_with_one_unreviewed_money_pr_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")
    document = train_document([(1, "a"), (2, "b")], approvals=[comment("0xJ1nn")])

    def run(argv: Sequence[str]) -> str:
        if any("commits" in arg for arg in argv):
            return document
        if "diff" in argv:
            return "\n".join(MONEY) + "\n"
        number = int(argv[2])
        if number == 1:
            return thread([review("reviewer-a")], [machine_review(sha="1" * 40)], head="1" * 40)
        return thread([review("reviewer-a")], head="2" * 40)

    code = main(["9", "--train", "--diff", str(changed)], run=run, resolve=lambda oid: oid)

    captured = capsys.readouterr()
    assert code == 1, captured.err
    assert "#1 ok" in captured.out and "#2 refused" in captured.out


def test_a_train_whose_parts_pass_with_a_delegated_approval_is_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    document = train_document([(1, "a")], approvals=[delegated])

    def run(argv: Sequence[str]) -> str:
        if any("commits" in arg for arg in argv):
            return document
        if "diff" in argv:
            return "\n".join(MONEY) + "\n"
        return thread([review("reviewer-a")], [machine_review(sha="1" * 40)], head="1" * 40)

    code = main(["9", "--train", "--diff", str(changed)], run=run, resolve=lambda oid: oid)

    captured = capsys.readouterr()
    assert code == 0, captured.out + captured.err
    assert "#1 ok" in captured.out


def test_a_train_without_any_approval_on_itself_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")
    document = train_document([(1, "a")])

    def run(argv: Sequence[str]) -> str:
        if any("commits" in arg for arg in argv):
            return document
        if "diff" in argv:
            return "\n".join(MONEY) + "\n"
        return thread([review("reviewer-a")], [machine_review(sha="1" * 40)], head="1" * 40)

    assert main(["9", "--train", "--diff", str(changed)], run=run, resolve=lambda oid: oid) == 1
    assert "train refused" in capsys.readouterr().out


def test_a_train_part_that_flips_the_shipped_line_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("\n".join(MONEY) + "\n", encoding="utf-8")
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    document = train_document([(1, "a")], approvals=[delegated])
    mode_diff = (
        "--- a/apps/api/src/ezchain_api/mode.py\n"
        "+++ b/apps/api/src/ezchain_api/mode.py\n"
        "-LIVE_EXECUTOR_SHIPPED = False\n"
        "+LIVE_EXECUTOR_SHIPPED = True\n"
    )

    def run(argv: Sequence[str]) -> str:
        if any("commits" in arg for arg in argv):
            return document
        if "--name-only" in argv:
            return "apps/api/src/ezchain_api/mode.py\n"
        if "diff" in argv:
            return mode_diff
        return thread(comments=[delegated], head="1" * 40)

    code = main(["9", "--train", "--diff", str(changed)], run=run, resolve=lambda oid: oid)

    captured = capsys.readouterr()
    assert code == 1, captured.err
    assert "#1 refused" in captured.out
    assert "owner-only change" in captured.out


def test_an_unreadable_shipped_line_diff_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "changed.txt"
    changed.write_text("apps/api/src/ezchain_api/mode.py\n", encoding="utf-8")
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    document = thread(comments=[delegated, machine_review()])

    def run(argv: Sequence[str]) -> str:
        if argv[:2] == ["pr", "diff"]:
            raise EvidenceError("gh pr diff failed: HTTP 502")
        return document

    code = main(["1", "--diff", str(changed)], run=run)

    captured = capsys.readouterr()
    assert code == 1
    assert "refused — gh pr diff failed" in captured.err


# --- ADR-0061: the owner-only guard ------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "tools/check_reviews.py",
        "docs/CANARY.md",
        "docs/DECISIONS.md",
        "packages/core-py/src/ezchain_core/live_limits.py",
    ],
)
def test_a_delegated_approval_cannot_merge_an_owner_only_change(path: str) -> None:
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    result = verdict(comments=[delegated], paths=[path])

    assert not result.mergeable
    assert "owner-only change" in result.owner_only_reason


def test_a_delegated_approval_and_a_machine_review_cannot_raise_the_live_spend_defaults() -> None:
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    result = verdict(
        comments=[delegated, machine_review()],
        paths=["packages/core-py/src/ezchain_core/live_limits.py"],
    )

    assert result.satisfied
    assert not result.mergeable
    assert "owner-only change" in result.owner_only_reason


def test_an_approval_that_is_not_the_owner_s_cannot_merge_an_owner_only_change() -> None:
    result = verdict([review("reviewer-a")], paths=["tools/check_reviews.py"])

    assert result.satisfied
    assert not result.mergeable


def test_a_delegated_approval_cannot_merge_a_change_to_the_shipped_line() -> None:
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    document = thread(comments=[delegated])
    evidence = collect("0xJ1nn/ezchain", 1, run=lambda argv: document)
    diff = "--- a/apps/api/src/ezchain_api/mode.py\n+++ b/apps/api/src/ezchain_api/mode.py\n-LIVE_EXECUTOR_SHIPPED = False\n+LIVE_EXECUTOR_SHIPPED = True\n"

    result = evaluate(evidence, ["apps/api/src/ezchain_api/mode.py"], diff=diff)

    assert not result.mergeable
    assert "owner-only change" in result.owner_only_reason


def test_the_owner_s_own_approval_can_merge_an_owner_only_change() -> None:
    result = verdict(comments=[comment("0xJ1nn")], paths=["tools/check_reviews.py"])

    assert result.mergeable


def test_the_owner_s_own_approval_supersedes_a_delegated_one() -> None:
    delegated = comment(
        "0xJ1nn", body="approved (orchestrator, delegated by owner per ADR-0061)"
    )
    result = verdict(comments=[delegated, comment("0xJ1nn")], paths=["tools/check_reviews.py"])

    assert result.mergeable
    assert [a.source for a in result.approvers] == ["comment"]

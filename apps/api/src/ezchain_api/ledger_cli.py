# SPDX-License-Identifier: AGPL-3.0-or-later
"""``ezchain-ledger``: forensic verification of one ledger period.

The command re-derives a period from the persisted rows — its chained seal, every group's
balance and the book's end balances — and compares the digest with the seal recorded when
the period was locked. It never repairs a row: a difference is printed as evidence and the
exit code is non-zero. The report is canonical JSON, so the same tape prints the same bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from ezchain_core.ledger import BOOK_PAPER, BOOKS

from .config import get_settings
from .services import ledger_periods


def _parse_bound(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SystemExit(f"ezchain-ledger: {field} is not an ISO timestamp: {value!r}") from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _verify(args: argparse.Namespace) -> int:
    if args.book not in BOOKS:
        raise SystemExit(f"ezchain-ledger: unknown book {args.book!r}; expected one of {BOOKS}")
    starts_at = _parse_bound(args.starts_at, "--from")
    ends_at = _parse_bound(args.ends_at, "--to")
    url = args.database_url or get_settings().database_url
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            report = ledger_periods.verify_range(
                session, book=args.book, starts_at=starts_at, ends_at=ends_at
            )
    except ledger_periods.PeriodError as exc:
        print(f"ezchain-ledger: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0 if report["ok"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ezchain-ledger",
        description="Re-verify a ledger period from the persisted tape.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="re-derive and check one period")
    verify.add_argument("--from", dest="starts_at", required=True, help="inclusive start (ISO)")
    verify.add_argument("--to", dest="ends_at", required=True, help="exclusive end (ISO)")
    verify.add_argument(
        "--book",
        default=BOOK_PAPER,
        help=f"which book to verify (default {BOOK_PAPER})",
    )
    verify.add_argument(
        "--database-url",
        default=None,
        help="override EZCHAIN_DATABASE_URL; read-only use only",
    )
    args = parser.parse_args(argv)
    if args.command == "verify":
        return _verify(args)
    parser.error(f"unknown command: {args.command}")
    return 2  # pragma: no cover - argparse exits


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

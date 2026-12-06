# SPDX-License-Identifier: AGPL-3.0-or-later
"""``ezchain-ledger verify`` re-derives a period and refuses to repair it (GH-155)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session

from ezchain_api import ledger_cli
from ezchain_api.models import Base, LedgerEntryRow
from ezchain_api.services import ledger_periods, paper
from ezchain_core import utcnow


@pytest.fixture
def database(tmp_path, monkeypatch) -> tuple[str, object, object]:
    url = f"sqlite+pysqlite:///{tmp_path / 'period.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        paper.ensure_genesis(session, Decimal("100"))
        now = utcnow()
        period = ledger_periods.lock_period(
            session,
            book="paper",
            starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=1),
            actor_kind="human",
            actor_id="human:operator",
        )
    engine.dispose()
    return url, period, now


def _verify(url: str, now, capsys) -> tuple[int, str]:
    code = ledger_cli.main(
        [
            "verify",
            "--from",
            (now - timedelta(hours=1)).isoformat(),
            "--to",
            (now + timedelta(hours=1)).isoformat(),
            "--database-url",
            url,
        ]
    )
    return code, capsys.readouterr().out


def test_the_same_tape_prints_the_same_digest_twice(database, capsys) -> None:
    url, _period, now = database
    first_code, first = _verify(url, now, capsys)
    second_code, second = _verify(url, now, capsys)
    assert first_code == second_code == 0
    assert first == second
    assert '"ok":true' in first


def test_a_tampered_row_fails_the_command_and_is_left_as_it_is(database, capsys) -> None:
    url, period, now = database
    engine = create_engine(url)
    with Session(engine) as session:
        row = session.query(LedgerEntryRow).filter_by(account="cash:USD").one()
        changed = Decimal(str(row.usd_value)) + Decimal("1")
        session.execute(
            update(LedgerEntryRow).where(LedgerEntryRow.id == row.id).values(usd_value=changed)
        )
        session.commit()
        row_id = row.id
    engine.dispose()

    code, output = _verify(url, now, capsys)

    assert code == 1
    assert f"period {period.id}" not in output
    assert '"ok":false' in output
    engine = create_engine(url)
    with Session(engine) as session:
        assert Decimal(str(session.get(LedgerEntryRow, row_id).usd_value)) == changed
    engine.dispose()

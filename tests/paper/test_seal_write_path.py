"""The seal is checked on the write path, not only inside the verifier.

A persisted leg edited behind the ledger's back changes the tape's chained head. The next
journal commit must refuse, page the operator, and leave no order, fill or ledger leg
behind. This is the property the seal exists for (CONTRACT I1, LEDGER.md §4), so it is
tested through ``place_order`` and not by calling ``verify_seal`` directly.
"""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import func, select, text

from ezchain_api.models import LedgerEntryRow, LedgerSealRow, PaperFillRow, PaperOrderRow
from ezchain_api.services import ledger_seal
from ezchain_api.services.ledger_seal import LedgerSealError

from .conftest import make_request, place


def _count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)))


def test_a_tampered_row_refuses_the_next_journal_commit(
    session, settings, dex, jupiter, caplog
) -> None:
    first = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="seal-1"))
    assert first.status == "filled"

    recorded = session.get(LedgerSealRow, ledger_seal.SEAL_ID)
    assert recorded is not None
    assert recorded.count == _count(session, LedgerEntryRow)

    ledger_rows = _count(session, LedgerEntryRow)
    orders = _count(session, PaperOrderRow)
    fills = _count(session, PaperFillRow)

    # Edit a committed leg after it was sealed. Raw SQL bypasses the ORM, which is the
    # shape a tamper takes when it does not go through the application at all.
    session.execute(text("UPDATE ledger_entries SET amount = '1' WHERE seq = 1"))
    session.commit()

    with caplog.at_level(logging.CRITICAL, logger="ezchain.ledger.seal"):
        with pytest.raises(LedgerSealError) as refused:
            place(session, settings, dex, jupiter, make_request(amount_usd="50", key="seal-2"))

    assert refused.value.code == "LEDGER_SEAL_MISMATCH"
    assert "ledger_seal_mismatch" in caplog.text
    # The refused write left nothing behind: the claim, the snapshot and the journal all
    # rolled back together.
    assert _count(session, LedgerEntryRow) == ledger_rows
    assert _count(session, PaperOrderRow) == orders
    assert _count(session, PaperFillRow) == fills


def test_a_clean_commit_advances_the_recorded_seal(session, settings, dex, jupiter) -> None:
    first = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="seal-a"))
    assert first.status == "filled"
    after_first = session.get(LedgerSealRow, ledger_seal.SEAL_ID)
    assert after_first is not None
    count_before, head_before = after_first.count, after_first.head

    second = place(session, settings, dex, jupiter, make_request(amount_usd="50", key="seal-b"))
    assert second.status == "filled"
    session.expire_all()
    after_second = session.get(LedgerSealRow, ledger_seal.SEAL_ID)
    assert after_second is not None
    assert after_second.count == _count(session, LedgerEntryRow)
    assert after_second.count > count_before
    assert after_second.head != head_before
    assert ledger_seal.mismatch(session) is None

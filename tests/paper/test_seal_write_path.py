# SPDX-License-Identifier: AGPL-3.0-or-later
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
from sqlalchemy.orm import Session

from ezchain_api.models import LedgerEntryRow, LedgerSealRow, PaperFillRow, PaperOrderRow
from ezchain_api.native import NativeBridgeUnavailable
from ezchain_api.services import ledger_seal
from ezchain_api.services.ledger_seal import LedgerSealError

from .conftest import make_request, place


def test_the_seal_call_sites_route_through_the_bridge_client() -> None:
    """The write path calls the compiled kernel, never the Python oracle."""
    from ezchain_api import native

    assert ledger_seal.seal_entries is native.seal_entries
    assert ledger_seal.verify_seal is native.verify_seal


def _unavailable(*args, **kwargs):  # type: ignore[no-untyped-def]
    raise NativeBridgeUnavailable("ezchain_bridge is unavailable")


def test_the_write_path_seals_through_the_compiled_kernel(
    session, settings, dex, jupiter, monkeypatch
) -> None:
    """No silent Python fallback: a missing kernel refuses the journal."""
    first = place(
        session, settings, dex, jupiter, make_request(amount_usd="100", key="seal-native-1")
    )
    assert first.status == "filled"
    monkeypatch.setattr(ledger_seal, "seal_entries", _unavailable)
    with pytest.raises(NativeBridgeUnavailable):
        place(session, settings, dex, jupiter, make_request(amount_usd="50", key="seal-native-2"))


def test_the_write_path_verifies_through_the_compiled_kernel(
    session, settings, dex, jupiter, monkeypatch
) -> None:
    first = place(
        session, settings, dex, jupiter, make_request(amount_usd="100", key="seal-verify-1")
    )
    assert first.status == "filled"
    monkeypatch.setattr(ledger_seal, "verify_seal", _unavailable)
    with pytest.raises(NativeBridgeUnavailable):
        place(session, settings, dex, jupiter, make_request(amount_usd="50", key="seal-verify-2"))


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


def test_commit_locks_the_seal_row_before_verifying(session, monkeypatch) -> None:
    """The verify-and-seal step is serialized on the seal row, not left to chance."""
    locks: list[bool] = []
    original = Session.get

    def spy(self, entity, ident, **kwargs):  # type: ignore[no-untyped-def]
        if entity is LedgerSealRow:
            locks.append(bool(kwargs.get("with_for_update")))
        return original(self, entity, ident, **kwargs)

    monkeypatch.setattr(Session, "get", spy)
    ledger_seal.commit(session)

    assert locks
    assert locks[0] is True


def test_two_sessions_leave_one_head_covering_both_groups(session, settings, dex, jupiter) -> None:
    """Two writers commit in turn; the stored head still covers the whole tape.

    SQLite serializes writers, so this pins the single-writer path the engine uses. On
    PostgreSQL the same commit takes the seal row's lock before it verifies.
    """
    first = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="two-1"))
    assert first.status == "filled"

    with Session(session.get_bind()) as other:
        second = place(other, settings, dex, jupiter, make_request(amount_usd="50", key="two-2"))
        assert second.status == "filled"

    session.expire_all()
    recorded = session.get(LedgerSealRow, ledger_seal.SEAL_ID)
    assert recorded is not None
    assert recorded.count == _count(session, LedgerEntryRow)
    assert ledger_seal.mismatch(session) is None

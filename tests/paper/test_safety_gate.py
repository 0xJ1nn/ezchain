# SPDX-License-Identifier: AGPL-3.0-or-later
"""An unverified token warns a person, refuses automation, and never traps an exit.

Owner decision 3 names honeypot and rug signals as a choice check: the person sees the
warning where they act and proceeds on the normal hold, while an agent, strategy or plugin
is held at the limit.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import func, select

from ezchain_api.actor import ACTOR_AGENT, ACTOR_HUMAN, OrderActor
from ezchain_api.models import PaperFillRow, PaperOrderRow, StrategyRow
from ezchain_api.services import paper

from .conftest import TOKEN, make_request, make_router, make_settings, make_snapshot, place

PERSON = OrderActor(ACTOR_HUMAN, "person-1", owner="person-1")
AGENT = OrderActor(ACTOR_AGENT, "agent-key-1", owner="person-1")


def _place(session, settings, dex, jupiter, request, *, actor):
    return asyncio.run(
        paper.place_order(
            session,
            request,
            settings,
            dex,
            make_router(dex, jupiter),
            actor=actor,
        )
    )


def test_a_person_is_warned_and_the_buy_fills(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}))

    order = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="100", key="unknown-buy"),
        actor=PERSON,
    )

    assert order.status == "filled"
    codes = [warning["code"] for warning in order.policy_json["warnings"]]
    assert "SAFETY_UNVERIFIED" in codes
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1


def test_a_flagged_token_warns_and_fills_for_a_person(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(safety={"status": "flagged", "reason": "SELLS_BLOCKED"}))

    order = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="100", key="flagged-buy"),
        actor=PERSON,
    )

    assert order.status == "filled"
    codes = [warning["code"] for warning in order.policy_json["warnings"]]
    assert "SAFETY_UNVERIFIED" in codes


def test_an_agent_is_refused_the_same_buy(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}))

    order = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="100", key="agent-buy"),
        actor=AGENT,
    )

    assert order.status == "rejected"
    assert order.reason == "SAFETY_UNVERIFIED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_an_order_naming_a_strategy_and_no_actor_is_refused(
    session, settings, dex, jupiter
) -> None:
    """The engine path is automation: a strategy order is never the person's warning."""
    dex.set(make_snapshot(safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}))
    session.add(
        StrategyRow(
            id="strategy-1",
            name="strategy-1",
            chain="blast",
            token_address=TOKEN,
            token_symbol="TEST",
            kind="dca",
            params={},
            status="active",
        )
    )
    session.commit()

    order = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="100", key="strategy-buy", strategy_id="strategy-1"),
        actor=None,
    )

    assert order.status == "rejected"
    assert order.reason == "SAFETY_UNVERIFIED"


def test_an_integrity_finding_refuses_an_anonymous_caller(session, settings, dex, jupiter) -> None:
    """Only choice checks warn a person; an integrity finding still refuses every caller."""
    dex.set(make_snapshot(liquidity=None))

    order = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="100", key="anonymous-integrity"),
        actor=None,
    )

    assert order.status == "rejected"
    assert order.reason == "LIQUIDITY_UNKNOWN"


def test_an_unattributed_caller_passes_the_safety_warning_not_a_cap(session, dex, jupiter) -> None:
    """Paper mode owes an anonymous trader the safety warning, never the account's cap."""
    settings = make_settings(trade_risk_profile="low")
    dex.set(make_snapshot(safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}))

    over_cap = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="60", key="anonymous-cap"),
        actor=None,
    )
    within_cap = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd="40", key="anonymous-safety"),
        actor=None,
    )

    assert over_cap.status == "rejected"
    assert over_cap.reason == "SIZE_ABOVE_MAX"
    assert within_cap.status == "filled"
    assert "SAFETY_UNVERIFIED" in [
        warning["code"] for warning in within_cap.policy_json["warnings"]
    ]


def test_a_flagged_token_still_lets_a_position_exit(session, settings, dex, jupiter) -> None:
    bought = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="exit-buy"))
    assert bought.status == "filled"

    dex.set(make_snapshot(safety={"status": "flagged", "reason": "SELLS_BLOCKED"}))
    sold = _place(
        session,
        settings,
        dex,
        jupiter,
        make_request(
            side="sell",
            quantity="0.05",
            reduce_only=True,
            key="exit-sell",
        ),
        actor=PERSON,
    )

    assert sold.status == "filled"
    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 2
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 2

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only account projections from the append-only paper ledger.

No function here writes. Cash, positions and PnL are replayed from ``ledger_entries``
(CONTRACT I1); fills and orders are read only for counts and rejection alerts. A value
that cannot be proven from persisted rows stays ``None`` rather than becoming zero
(CONTRACT I3). Paper numbers are always labelled ``paper`` (CONTRACT I12).
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import utcnow

from ..actor import ACTOR_UNKNOWN
from ..config import Settings, get_settings
from ..models import LedgerEntryRow, PaperFillRow, PaperOrderRow
from . import onchain, paper, pnl, reconciliation
from .ledger_read import ledger_query
from .system_flags import read_kill_switch

ZERO = Decimal(0)
SHARE_QUANTUM = Decimal("0.01")
REJECTION_WINDOW = timedelta(hours=24)
EXPORT_LIMIT = 5000
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def _num(value: Decimal) -> str:
    """Canonical decimal string shared with the strategy surface."""
    return pnl.num(value)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _dt(value: datetime | None) -> str | None:
    aware = _aware(value)
    return None if aware is None else aware.isoformat()


# ---------------------------------------------------------------------------
# Ledger projection
# ---------------------------------------------------------------------------


def ledger(
    session: Session,
    *,
    limit: int = 200,
    offset: int = 0,
    account: str | None = None,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """Newest-first journal slice. Filters are exact so a caller cannot invent a query.

    ``seq`` is unique and monotonic, so ``offset`` pages deterministically past the newest
    slice: the owner can reach entries older than the first page.
    """
    query = ledger_query().order_by(LedgerEntryRow.seq.desc())
    if account is not None:
        query = query.where(LedgerEntryRow.account == account)
    if kind is not None:
        query = query.where(LedgerEntryRow.kind == kind)
    rows = session.scalars(query.offset(offset).limit(limit)).all()
    return [
        {
            "id": row.id,
            "seq": row.seq,
            "group_id": row.group_id,
            "account": row.account,
            "asset": row.asset,
            "amount": _num(Decimal(str(row.amount))),
            "usd_value": _num(Decimal(str(row.usd_value))),
            "kind": row.kind,
            "wallet_id": row.wallet_id,
            "bucket_id": row.bucket_id,
            "actor_kind": row.actor_kind or ACTOR_UNKNOWN,
            "actor_id": row.actor_id,
            "created_at": _dt(row.created_at),
        }
        for row in rows
    ]


@dataclass(frozen=True)
class _TokenBook:
    chain: str
    token_address: str
    symbol: str
    realized_usd: Decimal
    unrealized_usd: Decimal | None
    fees_usd: Decimal
    trades: int
    quantity: Decimal
    avg_cost_usd: Decimal | None
    mark_usd: Decimal | None
    market_value_usd: Decimal | None


def _token_books(
    projection: pnl.Projection,
    marks: dict[pnl.TokenKey, pnl.Mark],
    fills: list[PaperFillRow],
) -> list[_TokenBook]:
    """Decorate the shared projection with the account-only fields (symbol, fill count)."""
    fees: dict[pnl.TokenKey, Decimal] = defaultdict(Decimal)
    for group in projection.groups:
        if group.token is not None:
            fees[group.token] += group.fees_usd
    trades = Counter((fill.chain, fill.token_address) for fill in fills)

    books: list[_TokenBook] = []
    for position in projection.positions:
        token = (position.chain, position.token_address)
        mark = marks.get(token)
        books.append(
            _TokenBook(
                chain=position.chain,
                token_address=position.token_address,
                symbol=mark.symbol if mark is not None else position.token_address,
                realized_usd=position.realized_usd,
                unrealized_usd=position.unrealized_usd,
                fees_usd=fees.get(token, ZERO),
                trades=trades.get(token, 0),
                quantity=position.quantity,
                avg_cost_usd=position.avg_cost_usd,
                mark_usd=position.mark_usd,
                market_value_usd=position.market_value_usd,
            )
        )
    return books


def _book_dict(book: _TokenBook) -> dict[str, Any]:
    return {
        "chain": book.chain,
        "token_address": book.token_address,
        "symbol": book.symbol,
        "realized_usd": _num(book.realized_usd),
        "unrealized_usd": None if book.unrealized_usd is None else _num(book.unrealized_usd),
        "fees_usd": _num(book.fees_usd),
        "trades": book.trades,
        "quantity": _num(book.quantity),
        "avg_cost_usd": None if book.avg_cost_usd is None else _num(book.avg_cost_usd),
        "mark_usd": None if book.mark_usd is None else _num(book.mark_usd),
        "market_value_usd": (
            None if book.market_value_usd is None else _num(book.market_value_usd)
        ),
    }


def _daily_realized(
    groups: tuple[pnl.GroupProjection, ...], fallback: datetime
) -> list[dict[str, Any]]:
    totals: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for group in groups:
        if group.token is None:
            continue
        observed = group.observed_at or fallback
        day = observed.astimezone(UTC).date().isoformat()
        totals[day][0] += group.realized_usd
        totals[day][1] += group.fees_usd
    return [
        {"date": day, "realized_usd": _num(values[0]), "fees_usd": _num(values[1])}
        for day, values in sorted(totals.items())
    ]


def _ledger_view(
    session: Session,
    *,
    max_age_seconds: float | None = None,
    now: datetime | None = None,
) -> tuple[pnl.Projection, list[PaperFillRow], list[_TokenBook], dict[pnl.TokenKey, pnl.Mark]]:
    """The account view: every ledger group through the shared projector.

    ``max_age_seconds`` applies the account read's freshness policy to the marks, so a
    stale or unknown mark prices nothing here either (CONTRACT I3). The marks are
    returned so the caller can project the same table without a second read.
    """
    marks = pnl.mark_index(session, max_age_seconds=max_age_seconds, now=now)
    projection = pnl.project(pnl.ledger_lines(session), marks=pnl.prices(marks))
    fills = list(session.scalars(select(PaperFillRow).order_by(PaperFillRow.created_at)))
    return projection, fills, _token_books(projection, marks, fills), marks


# ---------------------------------------------------------------------------
# Performance and attribution
# ---------------------------------------------------------------------------


def _chain_group_ids(session: Session, chain: str) -> set[str]:
    """Ledger group ids (order ids) that touched the given chain."""
    rows = session.scalars(select(PaperFillRow.order_id).where(PaperFillRow.chain == chain))
    return set(rows)


def performance(
    session: Session, *, window: Any = None, chain: str | None = None
) -> dict[str, Any]:
    now = utcnow()
    max_age = get_settings().max_mark_age_seconds
    marks = pnl.mark_index(session, max_age_seconds=max_age, now=now)
    group_ids = _chain_group_ids(session, chain) if chain else None
    projection = pnl.project(
        pnl.ledger_lines(session), marks=pnl.prices(marks), group_ids=group_ids
    )
    fills = list(session.scalars(select(PaperFillRow).order_by(PaperFillRow.created_at)))
    if chain:
        fills = [fill for fill in fills if fill.chain == chain]
    books = _token_books(projection, marks, fills)
    if chain:
        books = [book for book in books if book.chain == chain]
    series = pnl.performance_series(
        pnl.ledger_lines(session),
        marks=pnl.prices(marks),
        group_ids=group_ids,
        window=window,
        now=now,
    )
    stats = pnl.performance_stats(projection, series=series, window=window, now=now)
    daily = _daily_realized(projection.groups, now)

    return {
        "mode": "paper",
        "as_of": now.astimezone(UTC).isoformat(),
        "cash_usd": _num(projection.cash_usd),
        "equity_usd": (None if projection.equity_usd is None else _num(projection.equity_usd)),
        "realized_usd": _num(projection.realized_usd),
        "unrealized_usd": (
            None if projection.unrealized_usd is None else _num(projection.unrealized_usd)
        ),
        "fees_usd": _num(projection.fees_usd),
        "trades": sum(1 for group in projection.groups if group.closed),
        "wins": projection.wins,
        "losses": projection.losses,
        "win_rate_pct": pnl.win_rate_pct(projection.wins, projection.losses),
        "open_positions": len(projection.open_positions),
        "complete": projection.complete,
        "marks_unknown": projection.marks_unknown,
        "by_token": [_book_dict(book) for book in books],
        "daily_realized": daily,
        "daily_pnl": [
            {"date": row["date"], "pnl_usd": row["realized_usd"], "fees_usd": row["fees_usd"]}
            for row in daily
        ],
        "window": series["window"],
        "source": series["source"],
        "reason": series["reason"],
        "change_24h_usd": series["change_24h_usd"],
        "change_24h_pct": series["change_24h_pct"],
        "change_7d_usd": series["change_7d_usd"],
        "change_7d_pct": series["change_7d_pct"],
        "equity_series": series["equity_series"],
        "realized_pnl_series": series["realized_pnl_series"],
        "drawdown_series": series["drawdown_series"],
        "series": {
            "equity": series["equity_series"],
            "realized_pnl": series["realized_pnl_series"],
            "drawdown": series["drawdown_series"],
        },
        "stats": stats,
        "chain": chain,
    }


def attribution(session: Session) -> list[dict[str, Any]]:
    now = utcnow()
    _, _, books, _ = _ledger_view(
        session, max_age_seconds=get_settings().max_mark_age_seconds, now=now
    )
    total_abs = sum((abs(book.realized_usd) for book in books), ZERO)
    rows: list[dict[str, Any]] = []
    for book in books:
        share = None
        if total_abs != 0:
            share = _num((abs(book.realized_usd) * 100 / total_abs).quantize(SHARE_QUANTUM))
        row = _book_dict(book)
        row["share_pct"] = share
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Limits and alerts
# ---------------------------------------------------------------------------


def limits(session: Session, settings: Settings) -> dict[str, Any]:
    """The UI-visible risk limits plus the persisted operator switch. No secrets.

    ``max_order_usd`` is the effective ceiling an order is actually measured against,
    resolved by the same function the order gate calls: a chosen profile owns its own
    bound, and the deployment setting is only the fallback when none is configured.
    """
    from ezchain_core import TRADE_RISK_PROFILES

    state = read_kill_switch(session, settings)
    profile_name = settings.trade_risk_profile
    profile = TRADE_RISK_PROFILES.get(profile_name) if profile_name is not None else None
    effective = paper.effective_max_order_usd(settings, profile)
    base = {
        "mode": "paper",
        "max_order_usd": _num(effective),
        "max_position_usd": _num(settings.max_position_usd),
        "max_open_positions": settings.max_open_positions,
        "max_daily_loss_usd": _num(settings.max_daily_loss_usd),
        "min_pair_age_minutes": settings.min_pair_age_minutes,
        "min_liquidity_usd": _num(settings.min_liquidity_usd),
        "paper_mark_max_order_usd": _num(settings.paper_mark_max_order_usd),
        "paper_fee_bps": settings.paper_fee_bps,
        "max_quote_age_seconds": settings.max_quote_age_seconds,
        "kill_switch": state.to_dict(),
    }
    if profile is None:
        return base
    base.update(
        {
            "risk_profile": profile_name,
            "trade_risk_profile": profile_name,
            "trade_profile": profile_name,
            "active_profile": profile_name,
            "profile": profile_name,
            "min_order_usd": _num(profile.min_order_usd),
            "max_trade_usd": _num(effective),
            "max_order_pct_of_equity": str(profile.max_order_pct_of_equity),
            "per_token_cap_usd": _num(profile.per_token_cap_usd),
            "max_slippage_bps": profile.max_slippage_bps,
        }
    )
    return base


def _alert(
    alert_id: str,
    code: str,
    severity: str,
    title: str,
    detail: str,
    created_at: str,
    resource: str,
) -> dict[str, Any]:
    return {
        "id": alert_id,
        "code": code,
        "severity": severity,
        "title": title,
        "detail": detail,
        "created_at": created_at,
        "resource": resource,
    }


def _mark_alerts(
    session: Session, settings: Settings, now: datetime, as_of: str
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    for view in paper.positions(session, max_age_seconds=settings.max_mark_age_seconds):
        chain = str(view["chain"])
        token = str(view["token_address"])
        source = view.get("source")
        observed = source.get("observed_at") if isinstance(source, dict) else None
        stamp = _aware(datetime.fromisoformat(observed) if isinstance(observed, str) else None)
        resource = f"position:{chain}:{token}"
        created = None if stamp is None else stamp.isoformat()
        # A future-dated source is reported first: beyond the tolerated skew the read
        # model withholds the mark, so a ``mark_usd is None`` check before this would
        # hide the clock fault behind a generic unknown. Either way the operator sees
        # the source clock disagreeing with ours.
        if stamp is not None and (now - stamp).total_seconds() < 0:
            ahead = int(-(now - stamp).total_seconds())
            beyond = ahead > paper.FUTURE_SKEW_SECONDS
            alerts.append(
                _alert(
                    f"mark.future.{chain}.{token}",
                    "POSITION_MARK_FUTURE",
                    "warning" if beyond else "info",
                    "Position mark is dated in the future",
                    f"{view['symbol']} on {chain} was observed {ahead}s ahead of the "
                    f"clock (tolerated skew {paper.FUTURE_SKEW_SECONDS:g}s); "
                    + (
                        "the mark is unknown to the order gate."
                        if beyond
                        else "the mark is labelled future, never fresh."
                    ),
                    as_of,
                    resource,
                )
            )
            continue
        if view["mark_usd"] is None:
            # A stale mark is withheld from every money number, so ``mark_usd`` is null
            # for it just as for a truly unknown mark. The status tells the operator
            # which one it is: an old observation is a stale mark, not a missing one.
            if str(view.get("mark_status")) == "stale":
                age_seconds = view.get("mark_age_seconds")
                alerts.append(
                    _alert(
                        f"mark.stale.{chain}.{token}",
                        "POSITION_MARK_STALE",
                        "warning",
                        "Position mark is stale",
                        f"{view['symbol']} on {chain} was last observed "
                        f"{age_seconds if age_seconds is not None else '?'}s ago; the "
                        f"order gate accepts at most {settings.max_mark_age_seconds}s.",
                        created or as_of,
                        resource,
                    )
                )
            else:
                alerts.append(
                    _alert(
                        f"mark.unknown.{chain}.{token}",
                        "POSITION_MARK_UNKNOWN",
                        "warning",
                        "Position has no known mark",
                        f"{view['symbol']} on {chain} is open but no price is known; "
                        "equity and unrealized PnL stay null.",
                        created or as_of,
                        resource,
                    )
                )
            continue
        if stamp is None:
            alerts.append(
                _alert(
                    f"mark.unknown.{chain}.{token}",
                    "POSITION_MARK_UNKNOWN",
                    "warning",
                    "Position mark has no observation time",
                    f"{view['symbol']} on {chain} has a price but no source freshness.",
                    as_of,
                    resource,
                )
            )
            continue
        age = (now - stamp).total_seconds()
        if age > settings.max_mark_age_seconds:
            alerts.append(
                _alert(
                    f"mark.stale.{chain}.{token}",
                    "POSITION_MARK_STALE",
                    "warning",
                    "Position mark is stale",
                    f"{view['symbol']} on {chain} was last observed {int(age)}s ago; "
                    f"the order gate accepts at most {settings.max_mark_age_seconds}s.",
                    created or as_of,
                    resource,
                )
            )
    return alerts


def _rejection_alerts(session: Session, now: datetime, as_of: str) -> list[dict[str, Any]]:
    cutoff = now - REJECTION_WINDOW
    rows = session.scalars(
        select(PaperOrderRow)
        .where(PaperOrderRow.status == "rejected", PaperOrderRow.created_at >= cutoff)
        .order_by(PaperOrderRow.created_at)
    ).all()
    grouped: dict[str, list[PaperOrderRow]] = defaultdict(list)
    for row in rows:
        grouped[row.reason or "UNKNOWN"].append(row)

    alerts: list[dict[str, Any]] = []
    for reason, orders in sorted(grouped.items()):
        digest = hashlib.sha256(reason.encode("utf-8")).hexdigest()[:12]
        latest: datetime | None = None
        for order in orders:
            stamp = _aware(order.created_at)
            if stamp is not None and (latest is None or stamp > latest):
                latest = stamp
        alerts.append(
            _alert(
                f"orders.rejected.{digest}",
                "ORDERS_REJECTED",
                "info",
                f"{len(orders)} rejected paper order(s)",
                f"Reason {reason} in the last 24h ({len(orders)} order(s)).",
                (latest or now).isoformat(),
                "paper_orders",
            )
        )
    return alerts


def _topup_cap_alerts(session: Session, now: datetime, as_of: str) -> list[dict[str, Any]]:
    """A dedicated operator alert for every paper top-up that hit the cap.

    The rejection is already in the generic rejection feed; this separate alert names the
    funding cap explicitly and carries the shortfall and cap from the order's audit record,
    so the person watching the deployment sees *why* a paper strategy stopped funding.
    """
    cutoff = now - REJECTION_WINDOW
    rows = session.scalars(
        select(PaperOrderRow)
        .where(
            PaperOrderRow.reason == "TOPUP_CAP_REACHED",
            PaperOrderRow.created_at >= cutoff,
        )
        .order_by(PaperOrderRow.created_at)
    ).all()
    alerts: list[dict[str, Any]] = []
    for row in rows:
        audit = row.funding_json or {}
        shortfall = audit.get("shortfall_usd", "unknown")
        cap = audit.get("cap_usd", "unknown")
        seen_at = _aware(row.created_at)
        alerts.append(
            _alert(
                f"paper.topup_cap.{row.id}",
                "PAPER_TOPUP_CAP_REACHED",
                "warning",
                "Paper no-risk funding cap reached",
                f"Order {row.id} needed {shortfall} USD, above the {cap} USD cap. "
                "It was refused without funding.",
                seen_at.isoformat() if seen_at is not None else as_of,
                f"paper_order:{row.id}",
            )
        )
    return alerts


def _provider_alerts(quote_router: Any, as_of: str) -> list[dict[str, Any]]:
    """Drain the quote router's fresh->stale transitions into the operator feed.

    The router owns the transition state, so it raises one alert per (chain, token,
    kind) outage rather than one per request. The state is process-local: a restart
    loses the "already stale" memory and the first read after it raises once more. That
    is deliberate and documented; a durable alert sink would be a different feature.
    """
    if quote_router is None:
        return []
    alerts: list[dict[str, Any]] = []
    for alert in quote_router.stale_alerts():
        alerts.append(
            _alert(
                f"provider.stale.{alert.dedupe_key}",
                "PROVIDER_STALE",
                str(alert.severity),
                "A price source went stale",
                alert.message,
                alert.observed_at or as_of,
                f"source:{alert.entity}",
            )
        )
    return alerts


def alerts(session: Session, settings: Settings, quote_router: Any = None) -> dict[str, Any]:
    """Derived alert feed. There is no alerts table and nothing is repaired here."""
    now = utcnow()
    as_of = now.astimezone(UTC).isoformat()
    report = reconciliation.reconciliation(session)
    totals = report["totals"]
    items: list[dict[str, Any]] = []

    if not report["ok"]:
        failed = [check["id"] for check in report["checks"] if not check["ok"]]
        items.append(
            _alert(
                "reconciliation.failed",
                "RECONCILIATION_FAILED",
                "critical",
                "Ledger reconciliation failed",
                f"{len(failed)} check(s) failed: {', '.join(failed)}.",
                str(report["as_of"]),
                "reconciliation",
            )
        )
    if int(totals["negative_cash"]) > 0:
        items.append(
            _alert(
                "cash.negative",
                "NEGATIVE_CASH",
                "critical",
                "Cash account is negative",
                f"cash:USD sums to {totals['cash_usd']}; the ledger says the account "
                "spent more than it holds.",
                str(report["as_of"]),
                "ledger",
            )
        )
    if int(totals["negative_positions"]) > 0:
        items.append(
            _alert(
                "positions.negative",
                "NEGATIVE_POSITION",
                "critical",
                "A position quantity is negative",
                f"{totals['negative_positions']} position account(s) hold a negative quantity.",
                str(report["as_of"]),
                "ledger",
            )
        )
    for quarantine in onchain.active_quarantines(session):
        items.append(
            _alert(
                f"quarantine.{quarantine.id}",
                quarantine.reason,
                "critical",
                "Ledger account quarantined",
                f"{quarantine.account} on {quarantine.chain} ({quarantine.book}) disagrees "
                "with the chain; new risk is blocked until an operator clears it.",
                _dt(quarantine.opened_at) or str(report["as_of"]),
                "reconciliation",
            )
        )

    kill = read_kill_switch(session, settings)
    if kill.active:
        state = kill.to_dict()
        items.append(
            _alert(
                "kill_switch.active",
                "KILL_SWITCH_ACTIVE",
                "warning",
                "Kill switch is armed",
                "New risk-increasing orders are blocked for every caller; exits still settle. "
                f"Reason: {kill.reason or 'none given'}.",
                str(state["updated_at"] or as_of),
                "kill_switch",
            )
        )

    items.extend(_mark_alerts(session, settings, now, as_of))
    items.extend(_provider_alerts(quote_router, as_of))
    items.extend(_rejection_alerts(session, now, as_of))
    items.extend(_topup_cap_alerts(session, now, as_of))

    items.sort(key=lambda item: (SEVERITY_ORDER[str(item["severity"])], str(item["id"])))
    return {"as_of": as_of, "alerts": items}


# ---------------------------------------------------------------------------
# CSV exports
# ---------------------------------------------------------------------------


def export_orders(session: Session) -> list[dict[str, Any]]:
    rows = paper.orders(session, EXPORT_LIMIT)
    return [
        {
            "id": row.id,
            "chain": row.chain,
            "token_address": row.token_address,
            "side": row.side,
            "amount_usd": str(row.amount_usd),
            "status": row.status,
            "reason": row.reason,
            "quote_kind": row.quote_kind,
            "actor_kind": row.actor_kind or ACTOR_UNKNOWN,
            "actor_id": row.actor_id,
            "created_at": _dt(row.created_at),
            "filled_at": _dt(row.filled_at),
        }
        for row in rows
    ]


def export_fills(session: Session) -> list[dict[str, Any]]:
    rows = paper.fills(session, EXPORT_LIMIT)
    return [
        {
            "id": row.id,
            "order_id": row.order_id,
            "chain": row.chain,
            "token_address": row.token_address,
            "side": row.side,
            "quantity": str(row.quantity),
            "price_usd": str(row.price_usd),
            "notional_usd": str(row.notional_usd),
            "fee_usd": str(row.fee_usd),
            "quote_kind": row.quote_kind,
            "created_at": _dt(row.created_at),
        }
        for row in rows
    ]


def export_ledger(session: Session) -> list[dict[str, Any]]:
    return ledger(session, limit=EXPORT_LIMIT)

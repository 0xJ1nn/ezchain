# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live market browsing and persisted observations."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_adapters import (
    AdapterError,
    DexScreenerClient,
    GeckoTerminalClient,
    QuoteRouter,
    get_chain,
)
from ezchain_adapters.safety import (
    FREEZE_CHECK,
    HOLDERS_CHECK,
    LP_CHECK,
    MINT_CHECK,
    TAX_CHECK,
    SafetyCheckValue,
    SafetyReport,
    TokenSafetyChecker,
)
from ezchain_core import (
    DEFAULT_STALENESS_SECONDS,
    MarketRow,
    SourceRef,
    TokenSnapshot,
    preview_cost,
    ratio_to_bps,
)
from ezchain_core.paper_price import cap_paper_quote
from ezchain_core.reason_codes import message_for
from ezchain_core.risk import price_conflict

from ..config import Settings, get_settings
from ..deps import (
    get_dexscreener,
    get_geckoterminal,
    get_market_browse,
    get_market_monitor,
    get_quote_router,
    get_safety_checker,
    get_session,
)
from ..errors import adapter_http_error, candles_http_error, refuse_unknown_query
from ..models import MarketSnapshotRow
from ..schemas import (
    CandlesOut,
    MarketCoverageOut,
    MarketFiltersOut,
    MarketListOut,
    MarketOverviewOut,
    MarketPopulationOut,
    MarketRowOut,
    MarketSort,
    MarketSortSemantics,
    QuoteOut,
    SourceOut,
    StoredMarketListOut,
    StoredSnapshotOut,
    TokenOut,
    WatchlistMissingOut,
)
from ..services import watchlist as watchlist_service
from ..services.candles import get_candles
from ..services.market_browse import MarketBrowse
from ..services.market_monitor import (
    MarketMonitor,
    StoredFilters,
    build_overview,
    stored_snapshot_page,
    stored_snapshot_position,
    stored_snapshot_totals,
    stored_snapshot_with_id,
)
from ..services.market_reads import provenance, source_ref

router = APIRouter(tags=["markets"])

BROWSE_DISCOVERY_ROWS = 1000

# A filter is echoed back in ``applied_filters``. Without a bound, Decimal accepts
# ``1e1000000`` and ``format(value, "f")`` expands it to a megabyte of digits before any
# provider work happens. The supported range covers every realistic USD/percent filter
# and caps both the magnitude and the number of significant digits.
FILTER_MAX_ABS = Decimal("1e18")
FILTER_MIN_ABS = Decimal("1e-18")
FILTER_MAX_DIGITS = 30


def _invalid_cursor(message: str) -> NoReturn:
    raise HTTPException(
        status_code=400,
        detail={"code": "INVALID_CURSOR", "message": message, "retryable": False},
    )


def _encode_cursor(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(token: str) -> dict[str, object]:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        _invalid_cursor("cursor is not a valid ezchain cursor")
        raise AssertionError from exc
    if not isinstance(data, dict) or data.get("v") != 1:
        _invalid_cursor("cursor version is not supported")
    return data


def _market_anchor(row: MarketRow) -> str:
    return f"{row.chain}:{row.pair_address}"


def _stored_anchor(row: MarketSnapshotRow) -> str:
    return str(row.id)


CandleTimeframe = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


def _invalid_filter(message: str) -> NoReturn:
    raise HTTPException(
        status_code=422,
        detail={"code": "INVALID_FILTER", "message": message, "retryable": False},
    )


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _validate_decimal_filter(name: str, value: Decimal | None, *, non_negative: bool) -> None:
    if value is None:
        return
    if not value.is_finite():
        _invalid_filter(f"{name} must be finite")
    if value.is_zero():
        return
    if non_negative and value.as_tuple().sign:
        _invalid_filter(f"{name} must be greater than or equal to zero")
    adjusted = value.adjusted()
    if adjusted > 18 or (adjusted == 18 and value > FILTER_MAX_ABS):
        _invalid_filter(f"{name} must not exceed {FILTER_MAX_ABS:f}")
    if adjusted < -18:
        _invalid_filter(f"{name} must be zero or at least {FILTER_MIN_ABS:f}")
    if len(value.as_tuple().digits) > FILTER_MAX_DIGITS:
        _invalid_filter(f"{name} must have at most {FILTER_MAX_DIGITS} significant digits")


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value.is_zero():
        return "0"
    if not value.is_finite():
        return str(value)
    digits = value.as_tuple().digits
    adjusted = value.adjusted()
    if (
        len(digits) > FILTER_MAX_DIGITS
        or adjusted > 18
        or adjusted < -18
        or (adjusted == 18 and (value > FILTER_MAX_ABS or value < -FILTER_MAX_ABS))
    ):
        return str(value)
    return format(value, "f")


def _apply_filters(
    rows: list[MarketRow],
    *,
    dex: str | None,
    min_liquidity_usd: Decimal | None,
    min_volume_24h_usd: Decimal | None,
    min_change_h24: Decimal | None,
    max_change_h24: Decimal | None,
    min_pair_age_minutes: int | None,
    max_pair_age_minutes: int | None,
    now: datetime,
) -> tuple[list[MarketRow], dict[str, int]]:
    unknown: dict[str, int] = {}
    kept: list[MarketRow] = []
    dex_casefold = None if dex is None else dex.casefold()
    for row in rows:
        unknown_fields: set[str] = set()
        if min_liquidity_usd is not None and row.liquidity_usd is None:
            unknown_fields.add("liquidity_usd")
        if min_volume_24h_usd is not None and row.volume_24h_usd is None:
            unknown_fields.add("volume_24h_usd")
        if (min_change_h24 is not None or max_change_h24 is not None) and (
            row.price_change_h24 is None
        ):
            unknown_fields.add("price_change_h24")
        if (min_pair_age_minutes is not None or max_pair_age_minutes is not None) and (
            row.pair_created_at is None
        ):
            unknown_fields.add("pair_created_at")
        if unknown_fields:
            for field in unknown_fields:
                unknown[field] = unknown.get(field, 0) + 1
            continue

        if min_liquidity_usd is not None and row.liquidity_usd is not None:
            if row.liquidity_usd < min_liquidity_usd:
                continue
        if min_volume_24h_usd is not None and row.volume_24h_usd is not None:
            if row.volume_24h_usd < min_volume_24h_usd:
                continue
        if min_change_h24 is not None and row.price_change_h24 is not None:
            if row.price_change_h24 < min_change_h24:
                continue
        if max_change_h24 is not None and row.price_change_h24 is not None:
            if row.price_change_h24 > max_change_h24:
                continue
        if row.pair_created_at is not None:
            age_minutes = max(0.0, (now - _aware(row.pair_created_at)).total_seconds() / 60.0)
            if min_pair_age_minutes is not None and age_minutes < min_pair_age_minutes:
                continue
            if max_pair_age_minutes is not None and age_minutes > max_pair_age_minutes:
                continue
        if dex_casefold is not None and row.dex.casefold() != dex_casefold:
            continue
        kept.append(row)
    return kept, unknown


def _sort_semantics(chain: str, q: str | None, coverage: Any) -> MarketSortSemantics:
    """Name the ordering the read actually produced.

    An all-chain browse is a per-chain round robin. A feed-wide query ranks the matching
    rows globally. A single-chain read only ranks inside that chain, so calling it global
    would claim an all-chain ordering that never happened.
    """
    if q is not None:
        return "global_sort" if chain == "all" else "per_chain_sort"
    if chain == "all":
        return "per_chain_round_robin" if coverage is not None else "global_sort"
    return "per_chain_sort"


def _population(
    *,
    rows: list[MarketRow],
    coverage: Any,
    total: int,
    returned: int,
    sort: MarketSort,
    semantics: MarketSortSemantics,
) -> MarketPopulationOut:
    if coverage is None:
        discovered = len(rows)
        truncated = False
        chains_scanned = None
        addresses_requested = None
    else:
        discovered = sum(item.returned for item in coverage)
        truncated = discovered > len(rows)
        # A chain with no seed or hint address was never asked, so it is not scanned.
        chains_scanned = sum(1 for item in coverage if item.reason != "no_seeds")
        addresses_requested = sum(item.requested for item in coverage)
    return MarketPopulationOut(
        chains_scanned=chains_scanned,
        addresses_requested=addresses_requested,
        rows_discovered=discovered,
        rows_after_filters=total,
        rows_returned=returned,
        truncated=truncated,
        sort=sort,
        sort_semantics=semantics,
    )


def _live_row(row: MarketRow, now: datetime) -> MarketRowOut:
    """One discovery row plus the contract's own source, age and verdict at read time."""
    freshness = provenance(row.source, now=now)
    body = row.to_dict()
    return MarketRowOut.model_validate(
        {
            **body,
            "source": SourceOut.model_validate(row.source.to_dict()),
            "age_seconds": freshness.age_seconds,
            "stale": freshness.stale,
        }
    )


def _evidence_unknown(source: SourceRef | None, *, age_seconds: int | None) -> dict[str, Any]:
    return {
        "value": None,
        "known": False,
        "status": "unknown",
        "source": None if source is None else source.to_dict(),
        "observed_at": None if source is None else source.observed_at.astimezone(UTC).isoformat(),
        "age_seconds": age_seconds,
    }


def _evidence_from_value(
    value: str | None,
    source: SourceRef | None,
    *,
    stale: bool | None,
    now: datetime,
) -> dict[str, Any]:
    if value is None or source is None:
        return _evidence_unknown(
            source,
            age_seconds=None if source is None else provenance(source, now=now).age_seconds,
        )
    if stale is True:
        return {
            "value": None,
            "known": False,
            "status": "stale",
            "source": source.to_dict(),
            "observed_at": source.observed_at.astimezone(UTC).isoformat(),
            "age_seconds": int(source.age_seconds(now)),
        }
    return {
        "value": value,
        "known": True,
        "status": "known",
        "source": source.to_dict(),
        "observed_at": source.observed_at.astimezone(UTC).isoformat(),
        "age_seconds": int(source.age_seconds(now)),
    }


def _observed_part(observed: str | None, name: str) -> str | None:
    """The named part of a check's observed text, else the whole text.

    A #667 check reports one display string (``buy=5%, sell=3%``); a field named after one
    part reads that part, and a check with no named parts (an authority block, a Solana
    transfer fee) keeps its whole answer.
    """
    if observed is None:
        return None
    for part in observed.split(","):
        key, separator, value = part.strip().partition("=")
        if separator and key.strip() == name:
            return value.strip()
    return observed.strip()


def _evidence_from_check(
    check: SafetyCheckValue,
    source: SourceRef,
    *,
    stale: bool | None,
    now: datetime,
    part: str | None = None,
) -> dict[str, Any]:
    """One #667 check as a provenance-carrying field. An unanswered check is unknown."""
    if check.status == "unknown":
        return _evidence_unknown(source, age_seconds=provenance(source, now=now).age_seconds)
    value = _observed_part(check.observed, part) if part is not None else check.observed
    return _evidence_from_value(value or check.reason, source, stale=stale, now=now)


def _token_safety_report(
    snapshot: TokenSnapshot,
    now: datetime,
    *,
    max_age_seconds: float,
    safety: SafetyReport | None = None,
) -> dict[str, Any]:
    """Build the per-token safety/informatics report.

    The safety fields are read from #667's GoPlus report, the one ``data_source`` evidence
    the platform already has; a field that source does not answer stays unknown with the
    snapshot's provenance. A stale observation is reported as unknown (TTL rule).
    """
    origin = snapshot.source
    freshness = provenance(origin, max_age_seconds=max_age_seconds, now=now)
    checks: dict[str, SafetyCheckValue] = {}
    evidence_source: SourceRef | None = None
    evidence_stale: bool | None = None
    if safety is not None:
        checks = {check.name: check for check in safety.checks}
        evidence_source = safety.source
        evidence_stale = provenance(safety.source, max_age_seconds=max_age_seconds, now=now).stale

    def field(
        name: str,
        value: str | None = None,
        *,
        check_name: str | None = None,
        part: str | None = None,
    ) -> dict[str, Any]:
        check = checks.get(check_name) if check_name is not None else None
        if check is not None and evidence_source is not None:
            return _evidence_from_check(
                check, evidence_source, stale=evidence_stale, now=now, part=part
            )
        return _evidence_from_value(value, origin, stale=freshness.stale, now=now)

    token_age = None
    if snapshot.pair_created_at is not None:
        token_age = str(max(0, int((now - _aware(snapshot.pair_created_at)).total_seconds())))

    def social(name: str) -> dict[str, Any]:
        return _evidence_unknown(origin, age_seconds=freshness.age_seconds)

    return {
        "mint_authority": field("mint_authority", check_name=MINT_CHECK),
        "freeze_authority": field("freeze_authority", check_name=FREEZE_CHECK),
        "lp_burned_or_locked": field("lp_burned_or_locked", check_name=LP_CHECK),
        "buy_tax_pct": field("buy_tax_pct", check_name=TAX_CHECK, part="buy"),
        "sell_tax_pct": field("sell_tax_pct", check_name=TAX_CHECK, part="sell"),
        "top10_holder_share_pct": field("top10_holder_share_pct", check_name=HOLDERS_CHECK),
        "dev_holding_pct": field("dev_holding_pct"),
        "dev_sold": field("dev_sold"),
        "bundlers_pct": field("bundlers_pct"),
        "snipers_pct": field("snipers_pct"),
        "insiders_pct": field("insiders_pct"),
        "holder_count": field("holder_count"),
        "holder_trend": field("holder_trend"),
        "token_age_seconds": field("token_age_seconds", token_age),
        "socials": {
            "website": social("website"),
            "twitter": social("twitter"),
            "telegram": social("telegram"),
        },
    }


def _token_out(
    snapshot: TokenSnapshot,
    now: datetime,
    *,
    max_age_seconds: float = DEFAULT_STALENESS_SECONDS,
    safety: SafetyReport | None = None,
) -> TokenOut:
    """The token header, with freshness derived here instead of trusting the adapter.

    The snapshot's ``stale`` flag is what the adapter believed when it answered. The API
    reports the contract's verdict at this read's clock, so an old observation cannot be
    presented as fresh. ``TokenOut.stale`` is a boolean, so an unknown verdict behind a
    known source (a timestamp beyond the tolerated future skew, ADR-0036) reports stale:
    it must not read as fresh. A token with no source at all keeps the documented ``False``.
    """
    origin = snapshot.source
    freshness = provenance(origin, max_age_seconds=max_age_seconds, now=now)
    stale = bool(freshness.stale) if freshness.stale is not None else origin is not None
    body = snapshot.to_dict()
    # A pool whose price is not known is evidence for the server, not a market to show.
    body["pairs"] = [pair for pair in body["pairs"] if pair["price_usd"] is not None]
    body["safety_report"] = _token_safety_report(
        snapshot, now, max_age_seconds=max_age_seconds, safety=safety
    )
    return TokenOut.model_validate(
        {
            **body,
            "stale": stale,
            "age_seconds": freshness.age_seconds,
        }
    )


@router.get("/api/v1/markets/overview", response_model=MarketOverviewOut)
def market_overview(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    monitor: MarketMonitor | None = Depends(get_market_monitor),
) -> MarketOverviewOut:
    """What this process can see right now, one row per registered chain."""
    return MarketOverviewOut.model_validate(build_overview(session, monitor, settings))


def _stored(row: MarketSnapshotRow, now: datetime) -> StoredSnapshotOut:
    observed = (
        row.observed_at.astimezone(UTC)
        if row.observed_at.tzinfo is not None
        else row.observed_at.replace(tzinfo=UTC)
    )
    origin = source_ref(row.source, observed)
    freshness = provenance(origin, now=now)
    return StoredSnapshotOut(
        chain=row.chain,
        token_address=row.token_address,
        symbol=row.symbol,
        name=row.name,
        price_usd=None if row.price_usd is None else str(row.price_usd),
        liquidity_usd=None if row.liquidity_usd is None else str(row.liquidity_usd),
        volume_24h_usd=None if row.volume_24h_usd is None else str(row.volume_24h_usd),
        price_change_m5=None if row.price_change_m5 is None else str(row.price_change_m5),
        price_change_h1=None if row.price_change_h1 is None else str(row.price_change_h1),
        price_change_h6=None if row.price_change_h6 is None else str(row.price_change_h6),
        price_change_h24=None if row.price_change_h24 is None else str(row.price_change_h24),
        source=None if origin is None else SourceOut.model_validate(origin.to_dict()),
        observed_at=observed.isoformat(),
        age_seconds=freshness.age_seconds,
        stale=freshness.stale,
        pair_address=row.pair_address,
        dex=row.dex,
        base_token_address=row.base_token_address,
        quote_token_address=row.quote_token_address,
        pair_created_at=(
            None if row.pair_created_at is None else _aware(row.pair_created_at).isoformat()
        ),
        url=row.url,
        pair_age_seconds=None
        if row.pair_created_at is None
        else int(max(0.0, (observed - _aware(row.pair_created_at)).total_seconds())),
    )


def _stored_filters_payload(
    chain: str,
    q: str | None,
    dex: str | None,
    min_liquidity_usd: Decimal | None,
    min_volume_24h_usd: Decimal | None,
    min_change_h24: Decimal | None,
    max_change_h24: Decimal | None,
    min_pair_age_minutes: int | None,
    max_pair_age_minutes: int | None,
    unknown: dict[str, int],
    watchlist: bool = False,
) -> MarketFiltersOut:
    return MarketFiltersOut(
        chain=chain,
        q=q,
        dex=dex,
        min_liquidity_usd=_decimal_text(min_liquidity_usd),
        min_volume_24h_usd=_decimal_text(min_volume_24h_usd),
        min_change_h24=_decimal_text(min_change_h24),
        max_change_h24=_decimal_text(max_change_h24),
        min_pair_age_minutes=min_pair_age_minutes,
        max_pair_age_minutes=max_pair_age_minutes,
        unknown_excluded=unknown,
        watchlist=watchlist,
    )


def _market_filters_payload(
    chain: str,
    q: str | None,
    dex: str | None,
    min_liquidity_usd: Decimal | None,
    min_volume_24h_usd: Decimal | None,
    min_change_h24: Decimal | None,
    max_change_h24: Decimal | None,
    min_pair_age_minutes: int | None,
    max_pair_age_minutes: int | None,
    unknown: dict[str, int],
    watchlist: bool = False,
) -> MarketFiltersOut:
    return _stored_filters_payload(
        chain,
        q,
        dex,
        min_liquidity_usd,
        min_volume_24h_usd,
        min_change_h24,
        max_change_h24,
        min_pair_age_minutes,
        max_pair_age_minutes,
        unknown,
        watchlist,
    )


def _cursor_market_matches(
    data: dict[str, object],
    *,
    chain: str,
    sort: MarketSort,
    q: str | None,
    dex: str | None,
    min_liquidity_usd: Decimal | None,
    min_volume_24h_usd: Decimal | None,
    min_change_h24: Decimal | None,
    max_change_h24: Decimal | None,
    min_pair_age_minutes: int | None,
    max_pair_age_minutes: int | None,
) -> bool:
    if data.get("kind") != "markets" or data.get("chain") != chain or data.get("sort") != sort:
        return False
    if data.get("q") != q:
        return False
    if data.get("dex") != dex:
        return False
    if data.get("min_liquidity_usd") != _decimal_text(min_liquidity_usd):
        return False
    if data.get("min_volume_24h_usd") != _decimal_text(min_volume_24h_usd):
        return False
    if data.get("min_change_h24") != _decimal_text(min_change_h24):
        return False
    if data.get("max_change_h24") != _decimal_text(max_change_h24):
        return False
    if data.get("min_pair_age_minutes") != min_pair_age_minutes:
        return False
    if data.get("max_pair_age_minutes") != max_pair_age_minutes:
        return False
    return True


@router.get("/api/v1/markets/stored", response_model=StoredMarketListOut)
def market_stored(
    chain: str = Query(default="all"),
    cursor: str | None = Query(default=None),
    page_cursor: str | None = Query(default=None, alias="page_cursor"),
    after: str | None = Query(default=None, alias="after"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    min_liquidity_usd: Decimal | None = Query(default=None, ge=0),
    min_volume_24h_usd: Decimal | None = Query(default=None, ge=0),
    min_change_h24: Decimal | None = Query(default=None),
    max_change_h24: Decimal | None = Query(default=None),
    min_pair_age_minutes: int | None = Query(default=None, ge=0),
    max_pair_age_minutes: int | None = Query(default=None, ge=0),
    dex: str | None = Query(default=None, max_length=80),
    session: Session = Depends(get_session),
) -> StoredMarketListOut:
    if chain != "all" and get_chain(chain) is None:
        raise HTTPException(
            status_code=404, detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"}
        )
    _validate_decimal_filter("min_liquidity_usd", min_liquidity_usd, non_negative=True)
    _validate_decimal_filter("min_volume_24h_usd", min_volume_24h_usd, non_negative=True)
    _validate_decimal_filter("min_change_h24", min_change_h24, non_negative=False)
    _validate_decimal_filter("max_change_h24", max_change_h24, non_negative=False)
    if (
        min_change_h24 is not None
        and max_change_h24 is not None
        and min_change_h24 > max_change_h24
    ):
        _invalid_filter("min_change_h24 must be less than or equal to max_change_h24")
    if (
        min_pair_age_minutes is not None
        and max_pair_age_minutes is not None
        and min_pair_age_minutes > max_pair_age_minutes
    ):
        _invalid_filter("min_pair_age_minutes must be less than or equal to max_pair_age_minutes")
    if dex is not None:
        dex = dex.strip() or None

    now = datetime.now(UTC)
    effective_cursor = cursor or page_cursor or after
    filters = StoredFilters(
        chain=chain,
        dex=dex,
        min_liquidity_usd=min_liquidity_usd,
        min_volume_24h_usd=min_volume_24h_usd,
        min_change_h24=min_change_h24,
        max_change_h24=max_change_h24,
        min_pair_age_minutes=min_pair_age_minutes,
        max_pair_age_minutes=max_pair_age_minutes,
    )
    total, unknown = stored_snapshot_totals(session, filters, now)

    if effective_cursor is not None:
        data = _decode_cursor(effective_cursor)
        if data.get("kind") != "stored" or data.get("chain") != chain:
            _invalid_cursor("cursor does not match this request")
        # filter match
        if data.get("dex") != dex:
            _invalid_cursor("cursor does not match this request")
        if data.get("min_liquidity_usd") != _decimal_text(min_liquidity_usd):
            _invalid_cursor("cursor does not match this request")
        if data.get("min_volume_24h_usd") != _decimal_text(min_volume_24h_usd):
            _invalid_cursor("cursor does not match this request")
        if data.get("min_change_h24") != _decimal_text(min_change_h24):
            _invalid_cursor("cursor does not match this request")
        if data.get("max_change_h24") != _decimal_text(max_change_h24):
            _invalid_cursor("cursor does not match this request")
        if data.get("min_pair_age_minutes") != min_pair_age_minutes:
            _invalid_cursor("cursor does not match this request")
        if data.get("max_pair_age_minutes") != max_pair_age_minutes:
            _invalid_cursor("cursor does not match this request")
        anchor_id = data.get("id")
        if not isinstance(anchor_id, str):
            _invalid_cursor("cursor is missing its anchor")
        # The anchor has to be a row this request still shows. A row that was deleted, or
        # one a filter now excludes, no longer names a position, so the cursor is refused
        # rather than silently resuming from a different row.
        anchor = stored_snapshot_with_id(session, filters, now, anchor_id)
        if anchor is None:
            _invalid_cursor("cursor refers to a row that no longer exists")
        start = stored_snapshot_position(session, filters, now, anchor)
        page_rows = stored_snapshot_page(session, filters, now, limit=limit, after=anchor)
    else:
        start = offset
        page_rows = stored_snapshot_page(session, filters, now, limit=limit, offset=offset)

    returned = len(page_rows)
    has_more = start + returned < total
    next_cursor = None
    if has_more and page_rows:
        next_cursor = _encode_cursor(
            {
                "v": 1,
                "kind": "stored",
                "chain": chain,
                "id": _stored_anchor(page_rows[-1]),
                "dex": dex,
                "min_liquidity_usd": _decimal_text(min_liquidity_usd),
                "min_volume_24h_usd": _decimal_text(min_volume_24h_usd),
                "min_change_h24": _decimal_text(min_change_h24),
                "max_change_h24": _decimal_text(max_change_h24),
                "min_pair_age_minutes": min_pair_age_minutes,
                "max_pair_age_minutes": max_pair_age_minutes,
            }
        )

    return StoredMarketListOut(
        rows=[_stored(row, now) for row in page_rows],
        as_of=now.isoformat(),
        offset=start,
        limit=limit,
        total=total,
        has_more=has_more,
        next_offset=start + returned if has_more else None,
        next_cursor=next_cursor,
        applied_filters=_stored_filters_payload(
            chain,
            None,
            dex,
            min_liquidity_usd,
            min_volume_24h_usd,
            min_change_h24,
            max_change_h24,
            min_pair_age_minutes,
            max_pair_age_minutes,
            unknown,
        ),
    )


@router.get("/api/v1/markets", response_model=MarketListOut)
async def markets(
    chain: str = Query(default="all"),
    q: str | None = Query(default=None, max_length=80),
    sort: MarketSort = Query(default="trending"),
    cursor: str | None = Query(default=None),
    page_cursor: str | None = Query(default=None, alias="page_cursor"),
    after: str | None = Query(default=None, alias="after"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    min_liquidity_usd: Decimal | None = Query(default=None, ge=0),
    min_volume_24h_usd: Decimal | None = Query(default=None, ge=0),
    min_change_h24: Decimal | None = Query(default=None),
    max_change_h24: Decimal | None = Query(default=None),
    min_pair_age_minutes: int | None = Query(default=None, ge=0),
    max_pair_age_minutes: int | None = Query(default=None, ge=0),
    dex: str | None = Query(default=None, max_length=80),
    watchlist: bool = Query(default=False),
    browse: MarketBrowse = Depends(get_market_browse),
    session: Session = Depends(get_session),
) -> MarketListOut:
    if chain != "all" and get_chain(chain) is None:
        raise HTTPException(
            status_code=404, detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"}
        )
    _validate_decimal_filter("min_liquidity_usd", min_liquidity_usd, non_negative=True)
    _validate_decimal_filter("min_volume_24h_usd", min_volume_24h_usd, non_negative=True)
    _validate_decimal_filter("min_change_h24", min_change_h24, non_negative=False)
    _validate_decimal_filter("max_change_h24", max_change_h24, non_negative=False)
    if q is not None:
        q = q.strip() or None
    if dex is not None:
        dex = dex.strip() or None
    if (
        min_change_h24 is not None
        and max_change_h24 is not None
        and min_change_h24 > max_change_h24
    ):
        _invalid_filter("min_change_h24 must be less than or equal to max_change_h24")
    if (
        min_pair_age_minutes is not None
        and max_pair_age_minutes is not None
        and min_pair_age_minutes > max_pair_age_minutes
    ):
        _invalid_filter("min_pair_age_minutes must be less than or equal to max_pair_age_minutes")

    try:
        rows, source, coverage = await browse.read(
            chain=chain, query=q, sort=sort, limit=BROWSE_DISCOVERY_ROWS
        )
    except AdapterError as exc:
        raise adapter_http_error(exc) from exc

    now = datetime.now(UTC)
    filtered, unknown = _apply_filters(
        rows,
        dex=dex,
        min_liquidity_usd=min_liquidity_usd,
        min_volume_24h_usd=min_volume_24h_usd,
        min_change_h24=min_change_h24,
        max_change_h24=max_change_h24,
        min_pair_age_minutes=min_pair_age_minutes,
        max_pair_age_minutes=max_pair_age_minutes,
        now=now,
    )
    # The watchlist filter narrows the read to stored identities. A watched pair whose
    # token has no market row is not dropped: it is reported with its own reason below,
    # because an absent observation is unknown, not a zero price and not a disappeared row.
    watchlist_missing: list[WatchlistMissingOut] = []
    if watchlist:
        watched = watchlist_service.watched_pairs(session)
        if chain != "all":
            watched = {pair for pair in watched if pair[0] == chain}
        present = {
            (row.chain, watchlist_service.normalize_token(row.base_token)) for row in filtered
        }
        filtered = [
            row
            for row in filtered
            if (row.chain, watchlist_service.normalize_token(row.base_token)) in watched
        ]
        for row in watchlist_service.rows(session):
            if (row.chain, row.base_token) in watched and (
                row.chain,
                row.base_token,
            ) not in present:
                watchlist_missing.append(
                    WatchlistMissingOut(
                        chain=row.chain,
                        base_token=row.base_token,
                        symbol=row.symbol,
                    )
                )

    total = len(filtered)

    effective_cursor = cursor or page_cursor or after
    if effective_cursor is not None:
        data = _decode_cursor(effective_cursor)
        if not _cursor_market_matches(
            data,
            chain=chain,
            sort=sort,
            q=q,
            dex=dex,
            min_liquidity_usd=min_liquidity_usd,
            min_volume_24h_usd=min_volume_24h_usd,
            min_change_h24=min_change_h24,
            max_change_h24=max_change_h24,
            min_pair_age_minutes=min_pair_age_minutes,
            max_pair_age_minutes=max_pair_age_minutes,
        ):
            _invalid_cursor("cursor does not match this request")
        anchor_id = data.get("id")
        if not isinstance(anchor_id, str):
            _invalid_cursor("cursor is missing its anchor")
        anchor_index = next(
            (index for index, row in enumerate(filtered) if _market_anchor(row) == anchor_id), None
        )
        if anchor_index is None:
            _invalid_cursor("cursor refers to a row that no longer exists")
        start = anchor_index + 1
        page_rows = filtered[start : start + limit]
    else:
        start = offset
        if start < 0:
            start = 0
        if start > total:
            start = total
        page_rows = filtered[start : start + limit]

    returned = len(page_rows)
    has_more = start + returned < total
    semantics = _sort_semantics(chain, q, coverage)

    next_cursor = None
    if has_more and page_rows:
        next_cursor = _encode_cursor(
            {
                "v": 1,
                "kind": "markets",
                "chain": chain,
                "sort": sort,
                "q": q,
                "dex": dex,
                "min_liquidity_usd": _decimal_text(min_liquidity_usd),
                "min_volume_24h_usd": _decimal_text(min_volume_24h_usd),
                "min_change_h24": _decimal_text(min_change_h24),
                "max_change_h24": _decimal_text(max_change_h24),
                "min_pair_age_minutes": min_pair_age_minutes,
                "max_pair_age_minutes": max_pair_age_minutes,
                "id": _market_anchor(page_rows[-1]),
            }
        )

    return MarketListOut(
        rows=[_live_row(row, now) for row in page_rows],
        source=SourceOut.model_validate(source.to_dict()),
        stale=source.is_stale(DEFAULT_STALENESS_SECONDS),
        coverage=None
        if coverage is None
        else [MarketCoverageOut.model_validate(item.to_dict()) for item in coverage],
        ordered_by="chain_round_robin" if semantics == "per_chain_round_robin" else semantics,
        sort=sort,
        sort_semantics=semantics,
        offset=start,
        limit=limit,
        total=total,
        has_more=has_more,
        next_offset=start + returned if has_more else None,
        next_cursor=next_cursor,
        truncated=coverage is not None and sum(item.returned for item in coverage) > len(rows),
        applied_filters=_market_filters_payload(
            chain,
            q,
            dex,
            min_liquidity_usd,
            min_volume_24h_usd,
            min_change_h24,
            max_change_h24,
            min_pair_age_minutes,
            max_pair_age_minutes,
            unknown,
            watchlist,
        ),
        population=_population(
            rows=rows,
            coverage=coverage,
            total=total,
            returned=returned,
            sort=sort,
            semantics=semantics,
        ),
        watchlist_missing=watchlist_missing,
    )


@router.get("/api/v1/tokens/{chain}/{address}", response_model=TokenOut)
async def token(
    chain: str,
    address: str,
    adapter: DexScreenerClient = Depends(get_dexscreener),
    checker: TokenSafetyChecker | None = Depends(get_safety_checker),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    meta = get_chain(chain)
    if meta is None:
        raise HTTPException(
            status_code=404, detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"}
        )
    try:
        snapshot = await adapter.get_token(
            chain, address, max_age_seconds=settings.max_mark_age_seconds
        )
    except AdapterError as exc:
        raise adapter_http_error(exc) from exc
    # Reuse the one safety source (#667) the platform has; no checker is no evidence,
    # which the report shows as unknown with the snapshot's provenance.
    safety = None if checker is None else await checker.check(meta, address)
    return _token_out(
        snapshot,
        datetime.now(UTC),
        max_age_seconds=settings.max_mark_age_seconds,
        safety=safety,
    )


@router.get("/api/v1/tokens/{chain}/{address}/candles", response_model=CandlesOut)
async def token_candles(
    chain: str,
    address: str,
    timeframe: CandleTimeframe = Query(default="5m"),
    limit: int = Query(default=300, ge=1, le=1000),
    session: Session = Depends(get_session),
    snapshot_source: DexScreenerClient = Depends(get_dexscreener),
    candle_source: GeckoTerminalClient = Depends(get_geckoterminal),
    settings: Settings = Depends(get_settings),
) -> CandlesOut:
    """Closed OHLCV history for one token, oldest bar first.
    Read-only and unauthenticated like every other GET. The series is served from
    ``market_candles`` when it is current; only a missing range reaches the provider.
    """
    if get_chain(chain) is None:
        raise HTTPException(
            status_code=404, detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"}
        )
    try:
        series = await get_candles(
            session,
            candle_source,
            snapshot_source,
            chain,
            address,
            timeframe,
            limit,
            datetime.now(UTC),
            data_mode=settings.data_mode,
            max_mark_age_seconds=settings.max_mark_age_seconds,
        )
    except AdapterError as exc:
        raise candles_http_error(exc) from exc
    return CandlesOut.model_validate(series.to_dict())


_QUOTE_QUERY_FIELDS = frozenset(
    {"chain", "token", "side", "amount_usd", "quantity", "slippage_bps"}
)


@router.get("/api/v1/quotes", response_model=QuoteOut)
async def quote(
    request: Request,
    chain: str,
    token: str,
    side: Literal["buy", "sell"],
    amount_usd: Decimal = Query(gt=0),
    quantity: Decimal | None = Query(default=None, gt=0),
    slippage_bps: int | None = Query(default=None, ge=0, le=10000),
    quotes: QuoteRouter = Depends(get_quote_router),
    settings: Settings = Depends(get_settings),
) -> QuoteOut:
    refuse_unknown_query(request, _QUOTE_QUERY_FIELDS)
    if get_chain(chain) is None:
        raise HTTPException(
            status_code=404, detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"}
        )
    if amount_usd > settings.max_quote_notional_usd:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "QUOTE_NOTIONAL_TOO_LARGE",
                "message": "quote notional exceeds the configured maximum",
                "retryable": False,
            },
        )
    if slippage_bps is not None and slippage_bps > settings.max_quote_slippage_bps:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "QUOTE_SLIPPAGE_TOO_HIGH",
                "message": "requested slippage exceeds the configured maximum",
                "retryable": False,
            },
        )
    try:
        result = await quotes.quote(
            chain=chain,
            token_address=token,
            side=side,
            amount_usd=amount_usd,
            quantity=quantity,
        )
    except AdapterError as exc:
        raise adapter_http_error(exc) from exc
    market: DexScreenerClient | None = getattr(request.app.state, "dexscreener", None)
    if settings.execution_mode == "paper" and market is not None:
        # The ticket shows the price a paper fill would book (ADR-0063). An unreadable
        # market leaves the quote as it is, exactly as the fill does.
        try:
            snapshot = await market.get_token(
                chain, token, max_age_seconds=settings.max_mark_age_seconds
            )
        except AdapterError:
            snapshot = None
        max_mark_age = float(settings.max_mark_age_seconds)
        conflict = price_conflict(result, snapshot, max_mark_age_seconds=max_mark_age)
        if conflict is not None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": str(conflict),
                    "message": message_for(str(conflict)),
                    "retryable": True,
                },
            )
        result, _ = cap_paper_quote(result, snapshot, max_mark_age_seconds=max_mark_age)
    if result.price_impact_pct is not None:
        # One conversion for the whole codebase: the ambient decimal context never decides
        # whether a quote clears the slippage ceiling (CONTRACT I7). A missing impact stays
        # unknown here, never a zero that would pass the check.
        impact_bps = ratio_to_bps(result.price_impact_pct)
        if impact_bps > settings.max_quote_slippage_bps:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "QUOTE_SLIPPAGE_TOO_HIGH",
                    "message": "quoted price impact exceeds the configured maximum",
                    "retryable": False,
                },
            )
    notional = result.amount_in if side == "buy" else result.amount_out
    payload = result.to_dict()
    payload["cost_preview"] = preview_cost(
        kind=result.kind,
        notional_usd=notional,
        venue_fee_usd=result.fee_usd,
        network_fee_usd=result.network_fee_usd,
        price_impact_pct=result.price_impact_pct,
        amount_out=result.amount_out,
        fee_bps=settings.paper_fee_bps,
        source=result.source,
    ).to_dict()
    return QuoteOut.model_validate(payload)

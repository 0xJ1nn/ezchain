# SPDX-License-Identifier: AGPL-3.0-or-later
"""The discovery router: the new-pairs feed with its coverage and safety evidence.

One request ranks one bounded market read. The read model is
:mod:`ezchain_api.services.discovery`; this module owns the HTTP shape and the honesty
rules the response makes:

* every displayed number carries the source it came from and the age of that observation;
  an unknown value is ``null`` with ``known: false``, never a zero;
* every dropped row is counted under its own reason, so a reader can see why the feed is
  short instead of guessing, and the adapter's per-chain coverage is carried through so "the
  source failed" is never flattened into "there was nothing new";
* ``truncated`` says the page was cut by ``limit`` rather than the population ending;
* a row is ``tradeable`` only with positive safety evidence from the GoPlus token-security
  read (ADR-0047); a flagged or unknown row is never ``tradeable``, and a person who may
  still act on it is warned with the reason code they must acknowledge.

An empty answer carries a reason code and never a filler row.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_adapters import AdapterError, DexScreenerClient, QuoteRouter, get_chain
from ezchain_adapters.safety import SafetyCheckValue, TokenSafetyChecker
from ezchain_core import MarketRow

from ..actor import from_principal
from ..config import Settings, get_settings
from ..deps import get_dexscreener, get_quote_router, get_safety_checker, get_session
from ..errors import adapter_http_error
from ..offload import provider_wait
from ..schemas import (
    DiscoveryAppliedFiltersOut,
    DiscoveryAppliedOut,
    DiscoveryBondingOut,
    DiscoveryCoverageOut,
    DiscoveryFilterPresetIn,
    DiscoveryFilterPresetOut,
    DiscoveryMetricOut,
    DiscoveryNewPairOut,
    DiscoverySafetyCheckOut,
    DiscoverySafetyOut,
    MarketCoverageOut,
    NewPairsOut,
    SourceOut,
)
from ..services import discovery_presets, risk
from ..services.discovery import (
    DISCOVERY_CANDIDATE_ROWS,
    DISCOVERY_DEFAULT_ROWS,
    DISCOVERY_MAX_PAIR_AGE_SECONDS,
    DISCOVERY_MAX_ROWS,
    REASON_NO_MARKET_ROWS,
    REASON_NO_QUALIFIED_MOVERS,
    UNKNOWN_SAFETY,
    MetricUnit,
    NewPair,
    rank_new_pairs,
    token_key,
)
from ..services.market_reads import provenance
from ..services.safety import check_page, deferred_safety

router = APIRouter(tags=["discovery"])


def _decimal_text(value: Decimal | None) -> str | None:
    """Plain decimal text, never exponent notation. Unknown stays null."""
    if value is None:
        return None
    if value == 0:
        return "0"
    if not value.is_finite():
        return None
    return format(value, "f")


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _metric(
    value: Decimal | None, row: MarketRow, *, age_seconds: int, unit: MetricUnit
) -> DiscoveryMetricOut:
    """One displayed number with the source it came from and how old it is.

    A missing value keeps ``value`` null and reports ``known: false``, but still names the
    source: "the provider was asked and did not answer" is different from "nobody asked".
    The source and age are the row's, because every number on a pair row comes from the
    same provider answer.
    """
    text = _decimal_text(value)
    return DiscoveryMetricOut(
        value=text,
        known=text is not None,
        unit=unit,
        source=SourceOut.model_validate(row.source.to_dict()),
        age_seconds=age_seconds,
    )


def _check_out(check: SafetyCheckValue) -> DiscoverySafetyCheckOut:
    return DiscoverySafetyCheckOut(
        name=check.name,
        status=check.status,
        reason=check.reason,
        observed=check.observed,
    )


def _row_out(pair: NewPair, now: datetime, *, max_mark_age_seconds: int) -> DiscoveryNewPairOut:
    row = pair.row
    freshness = provenance(row.source, max_age_seconds=max_mark_age_seconds, now=now)
    age_seconds = pair.mark_age_seconds
    return DiscoveryNewPairOut(
        chain=row.chain,
        token_address=row.base_token,
        pair_address=row.pair_address,
        dex=row.dex,
        symbol=row.symbol,
        name=row.name,
        url=row.url,
        pair_created_at=(
            None if row.pair_created_at is None else _utc(row.pair_created_at).isoformat()
        ),
        pair_age_seconds=pair.pair_age_seconds,
        price_usd=_metric(row.price_usd, row, age_seconds=age_seconds, unit="usd"),
        liquidity_usd=_metric(row.liquidity_usd, row, age_seconds=age_seconds, unit="usd"),
        volume_24h_usd=_metric(row.volume_24h_usd, row, age_seconds=age_seconds, unit="usd"),
        price_change_h24_pct=_metric(
            row.price_change_h24, row, age_seconds=age_seconds, unit="percent"
        ),
        source=SourceOut.model_validate(row.source.to_dict()),
        observed_at=_utc(row.source.observed_at).isoformat(),
        age_seconds=age_seconds,
        stale=True if freshness.stale is None else freshness.stale,
        safety=DiscoverySafetyOut(
            status=pair.safety.status,
            reason=pair.safety.reason,
            checked_at=(
                None if pair.safety.checked_at is None else _utc(pair.safety.checked_at).isoformat()
            ),
            source=(
                None
                if pair.safety.source is None
                else SourceOut.model_validate(pair.safety.source.to_dict())
            ),
            checks=[
                _check_out(check)
                for check in pair.safety.checks
                if isinstance(check, SafetyCheckValue)
            ],
        ),
        tradeable=pair.tradeable,
        not_tradeable_reason=pair.not_tradeable_reason,
        bonding=DiscoveryBondingOut(
            progress_pct=None,
            progress_known=False,
            migration_state="unknown",
            source=None,
            observed_at=None,
        ),
        trade_warning=pair.trade_warning,
    )


def _decimal_param(value: str | None, *, name: str) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(value)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_FILTER", "message": f"{name} must be a decimal number"},
        ) from exc
    if not parsed.is_finite():
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_FILTER", "message": f"{name} must be a finite number"},
        )
    return parsed


def _matches_filters(
    pair: NewPair,
    *,
    min_age_seconds: int | None,
    max_age_seconds: int | None,
    min_liquidity_usd: Decimal | None,
    min_volume_usd: Decimal | None,
    min_change_pct: Decimal | None,
    max_change_pct: Decimal | None,
    source_name: str | None,
) -> bool:
    row = pair.row
    if min_age_seconds is not None and (
        pair.pair_age_seconds is None or pair.pair_age_seconds < min_age_seconds
    ):
        return False
    if max_age_seconds is not None and (
        pair.pair_age_seconds is None or pair.pair_age_seconds > max_age_seconds
    ):
        return False
    if min_liquidity_usd is not None:
        if row.liquidity_usd is None or row.liquidity_usd < min_liquidity_usd:
            return False
    if min_volume_usd is not None:
        if row.volume_24h_usd is None or row.volume_24h_usd < min_volume_usd:
            return False
    if min_change_pct is not None:
        if row.price_change_h24 is None or row.price_change_h24 < min_change_pct:
            return False
    if max_change_pct is not None:
        if row.price_change_h24 is None or row.price_change_h24 > max_change_pct:
            return False
    if source_name is not None:
        if row.source.name.strip().lower() != source_name.strip().lower():
            return False
    return True


@router.get("/api/v1/discovery/new-pairs", response_model=NewPairsOut)
async def new_pairs(
    request: Request,
    chain: str = Query(default="all"),
    limit: int = Query(default=DISCOVERY_DEFAULT_ROWS, ge=1, le=DISCOVERY_MAX_ROWS),
    min_age_seconds: int | None = Query(default=None, ge=0),
    max_age_seconds: int | None = Query(default=None, ge=0),
    min_liquidity_usd: str | None = Query(default=None),
    min_volume_usd: str | None = Query(default=None),
    min_change_pct: str | None = Query(default=None),
    max_change_pct: str | None = Query(default=None),
    source: str | None = Query(default=None, max_length=64),
    safety_status: str | None = Query(default=None),
    adapter: DexScreenerClient = Depends(get_dexscreener),
    checker: TokenSafetyChecker | None = Depends(get_safety_checker),
    quote_router: QuoteRouter | None = Depends(get_quote_router),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> NewPairsOut:
    """The new-pairs feed for one chain, or every registered chain.

    The answer is bounded: at most ``DISCOVERY_CANDIDATE_ROWS`` discovery rows are ranked
    and at most ``DISCOVERY_MAX_ROWS`` rows are returned. The response carries the coverage
    of the pass — candidates, deduped, per-reason drops and whether the page was cut — plus
    the source and the read clock.
    """
    if chain != "all" and get_chain(chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"},
        )
    if safety_status is not None and safety_status not in {"verified", "flagged", "unknown"}:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_FILTER",
                "message": "safety_status must be verified, flagged, or unknown",
            },
        )

    min_liq_filter = _decimal_param(min_liquidity_usd, name="min_liquidity_usd")
    min_vol_filter = _decimal_param(min_volume_usd, name="min_volume_usd")
    min_change_filter = _decimal_param(min_change_pct, name="min_change_pct")
    max_change_filter = _decimal_param(max_change_pct, name="max_change_pct")

    try:
        async with provider_wait(session, commit=False):
            rows, market_source, coverage = await adapter.discover_markets(
                chain=chain, sort="new", limit=DISCOVERY_CANDIDATE_ROWS
            )
    except AdapterError as exc:
        raise adapter_http_error(exc) from exc

    now = datetime.now(UTC)
    min_pair_age_seconds = settings.min_pair_age_minutes * 60
    # Rank first so the safety source is asked about the page that will be shown, not the
    # whole candidate set. The safety filter is applied after the evidence is attached: at
    # filter time every row is still unknown, so filtering here would make a row the
    # response reports as flagged unselectable as flagged.
    ranking = rank_new_pairs(
        rows,
        now=now,
        min_pair_age_seconds=min_pair_age_seconds,
        max_pair_age_seconds=DISCOVERY_MAX_PAIR_AGE_SECONDS,
        min_liquidity_usd=settings.min_liquidity_usd,
        max_mark_age_seconds=settings.max_mark_age_seconds,
    )
    matching = [
        pair
        for pair in ranking.rows
        if _matches_filters(
            pair,
            min_age_seconds=min_age_seconds,
            max_age_seconds=max_age_seconds,
            min_liquidity_usd=min_liq_filter,
            min_volume_usd=min_vol_filter,
            min_change_pct=min_change_filter,
            max_change_pct=max_change_filter,
            source_name=source,
        )
    ]
    page = matching[:limit]
    evidence = {}
    if checker is not None:
        async with provider_wait(session, commit=False):
            evidence = await check_page(
                [pair.row for pair in page],
                checker=checker,
                router=quote_router,
                settings=settings,
                now=now,
            )
    # A row the source did not answer for is deferred and not tradeable. No checker means
    # this build has no safety source, which is unknown with the room's own reason.
    fallback = deferred_safety() if checker is not None else UNKNOWN_SAFETY
    # The person's saved ``warn | stop`` settings are read once and carried on every row,
    # so the feed's warning and the order gate's verdict cannot disagree for one code.
    owner = from_principal(getattr(request.state, "principal", None)).principal
    policy = risk.choice_policy(settings, session=session, owner=owner)
    selected = [
        replace(pair, safety=evidence.get(token_key(pair.row), fallback), policy=policy)
        for pair in page
    ]
    if safety_status is not None:
        selected = [pair for pair in selected if pair.safety.status == safety_status]

    if not rows:
        reason: str | None = REASON_NO_MARKET_ROWS
    elif not selected:
        reason = REASON_NO_QUALIFIED_MOVERS
    else:
        reason = None

    # The population total is only known when every matching row reached the page, so the
    # safety filter saw all of them. On a cut page ``total`` counts what this answer proved
    # and ``truncated`` says the rest was not examined.
    truncated = len(matching) > len(page)
    total = len(matching) if safety_status is None else len(selected)

    return NewPairsOut(
        chain=chain,
        as_of=now.isoformat(),
        rows=[
            _row_out(pair, now, max_mark_age_seconds=settings.max_mark_age_seconds)
            for pair in selected
        ],
        total=total,
        limit=limit,
        truncated=truncated,
        reason=reason,
        tradeable_on_page=sum(1 for pair in selected if pair.tradeable),
        coverage=DiscoveryCoverageOut(
            candidates=ranking.candidates,
            deduped=ranking.deduped,
            dropped=dict(ranking.exclusions),
            truncated=truncated,
            # Carried through rather than defaulted: a chain with ``error`` or ``no_seeds``
            # means the source failed or was never asked, which is not "no new pairs".
            chains=(
                None
                if coverage is None
                else [MarketCoverageOut.model_validate(item.to_dict()) for item in coverage]
            ),
        ),
        applied=DiscoveryAppliedOut(
            chain=chain,
            min_pair_age_seconds=min_pair_age_seconds,
            max_pair_age_seconds=DISCOVERY_MAX_PAIR_AGE_SECONDS,
            min_liquidity_usd=_decimal_text(settings.min_liquidity_usd) or "0",
            max_mark_age_seconds=settings.max_mark_age_seconds,
            safety_probe_usd=_decimal_text(settings.safety_probe_order_usd) or "0",
            candidate_rows=DISCOVERY_CANDIDATE_ROWS,
            candidate_sort="new",
            limit=limit,
            filters=DiscoveryAppliedFiltersOut(
                min_age_seconds=min_age_seconds,
                max_age_seconds=max_age_seconds,
                min_liquidity_usd=_decimal_text(min_liq_filter),
                min_volume_usd=_decimal_text(min_vol_filter),
                min_change_pct=_decimal_text(min_change_filter),
                max_change_pct=_decimal_text(max_change_filter),
                source=source,
                safety_status=safety_status,
            ),
        ),
        source=SourceOut.model_validate(market_source.to_dict()),
        stale=market_source.is_stale(settings.max_mark_age_seconds, now),
        safety_policy="fail_closed",
    )


@router.get("/api/v1/discovery/filter-presets", response_model=list[DiscoveryFilterPresetOut])
def list_filter_presets(session: Session = Depends(get_session)) -> list[DiscoveryFilterPresetOut]:
    return [
        DiscoveryFilterPresetOut.model_validate(discovery_presets.to_dict(row))
        for row in discovery_presets.list_presets(session)
    ]


@router.post(
    "/api/v1/discovery/filter-presets", response_model=DiscoveryFilterPresetOut, status_code=201
)
def create_filter_preset(
    payload: DiscoveryFilterPresetIn,
    session: Session = Depends(get_session),
) -> DiscoveryFilterPresetOut:
    for name in ("min_liquidity_usd", "min_volume_usd", "min_change_pct", "max_change_pct"):
        _decimal_param(getattr(payload, name), name=name)
    row = discovery_presets.create_preset(session, payload.model_dump())
    session.commit()
    session.refresh(row)
    return DiscoveryFilterPresetOut.model_validate(discovery_presets.to_dict(row))


@router.delete("/api/v1/discovery/filter-presets/{preset_id}", response_model=dict[str, bool])
def delete_filter_preset(
    preset_id: str,
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    deleted = discovery_presets.delete_preset(session, preset_id)
    if not deleted:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "filter preset not found"}
        )
    session.commit()
    return {"deleted": True}


__all__ = ["router"]

# SPDX-License-Identifier: AGPL-3.0-or-later
"""API schemas. Money is returned as decimal strings; the web formats only."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .services.discovery import MetricUnit, SafetyStatus
from .services.system_flags import KILL_SWITCH_SCOPES


class ErrorBody(BaseModel):
    code: str
    message: str
    retryable: bool = False
    detail: str | None = None


class CapabilitiesOut(BaseModel):
    browse: bool
    paper_execute: bool
    live_execute: bool
    # The primary provider a chain's badge names, plus the full fallback ladder.
    quote_kind: str
    quote_providers: list[str]
    executable_quotes: bool
    candles: bool


class ChainOut(BaseModel):
    id: str
    name: str
    family: str
    native_asset: str
    tier: str
    capabilities: CapabilitiesOut
    venues: list[str]
    notes: str = ""


class SourceOut(BaseModel):
    name: str
    url: str | None = None
    observed_at: str


class MarketRowOut(BaseModel):
    """One live pair row with the contract's own source and read-time age.

    ``age_seconds`` and ``stale`` come from the row's ``SourceRef`` against the read
    clock, not from a freshness flag the adapter wrote.
    """

    chain: str
    pair_address: str
    dex: str
    base_token: str
    quote_token: str
    symbol: str
    name: str
    price_usd: str
    liquidity_usd: str | None = None
    volume_24h_usd: str | None = None
    price_change_m5: str | None = None
    price_change_h1: str | None = None
    price_change_h6: str | None = None
    price_change_h24: str | None = None
    pair_created_at: str | None = None
    url: str | None = None
    source: SourceOut
    age_seconds: int | None = None
    stale: bool | None = None


MarketSort = Literal["trending", "liquidity", "new", "change_h24", "pair_age"]
MarketSortSemantics = Literal["global_sort", "per_chain_sort", "per_chain_round_robin"]


class WatchlistIn(BaseModel):
    """A watched token identity. No price, route or balance may be supplied."""

    model_config = ConfigDict(extra="forbid")

    chain: str = Field(min_length=2, max_length=40)
    base_token: str = Field(min_length=2, max_length=160)
    symbol: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=120)


class WatchlistOut(BaseModel):
    id: str
    chain: str
    base_token: str
    symbol: str | None = None
    name: str | None = None
    added_at: str


class WatchlistMissingOut(BaseModel):
    """A watched token with no matching market row; unknown, never dropped."""

    chain: str
    base_token: str
    symbol: str | None = None
    reason: Literal["NO_SNAPSHOT"] = "NO_SNAPSHOT"


class MarketCoverageOut(BaseModel):
    """One chain's contribution to a discovery pass; counts are pre-slice.

    ``no_seeds`` means no address existed for the chain, so the pass did not ask the
    provider and its population is unknown — never an empty observation.
    """

    chain: str
    requested: int
    returned: int
    reason: Literal["pairs", "no_pairs", "no_seeds", "error", "timeout"]


class MarketFiltersOut(BaseModel):
    """The validated filters actually applied to this request.

    ``unknown_excluded`` names every active filter that dropped a row because the
    provider value was unknown. Unknown is never treated as zero.
    """

    chain: str
    q: str | None = None
    dex: str | None = None
    min_liquidity_usd: str | None = None
    min_volume_24h_usd: str | None = None
    min_change_h24: str | None = None
    max_change_h24: str | None = None
    min_pair_age_minutes: int | None = None
    max_pair_age_minutes: int | None = None
    unknown_excluded: dict[str, int] = Field(default_factory=dict)
    watchlist: bool = False


class MarketPopulationOut(BaseModel):
    """What the discovery pass saw before this page was sliced from it."""

    chains_scanned: int | None = None
    addresses_requested: int | None = None
    rows_discovered: int
    rows_after_filters: int
    rows_returned: int
    truncated: bool = False
    sort: MarketSort = "trending"
    sort_semantics: MarketSortSemantics = "global_sort"


class MarketListOut(BaseModel):
    rows: list[MarketRowOut]
    source: SourceOut
    stale: bool
    coverage: list[MarketCoverageOut] | None = None
    ordered_by: Literal["chain_round_robin", "per_chain_sort", "global_sort"] = "global_sort"
    sort: MarketSort = "trending"
    sort_semantics: MarketSortSemantics = "global_sort"
    offset: int = 0
    limit: int = 50
    total: int = 0
    has_more: bool = False
    next_offset: int | None = None
    next_cursor: str | None = None
    truncated: bool = False
    applied_filters: MarketFiltersOut | None = None
    population: MarketPopulationOut | None = None
    watchlist_missing: list[WatchlistMissingOut] = Field(default_factory=list)


class StoredMarketListOut(BaseModel):
    """One page of persisted observations with the same paging contract as live rows."""

    rows: list[StoredSnapshotOut]
    as_of: str
    offset: int = 0
    limit: int = 50
    total: int = 0
    has_more: bool = False
    next_offset: int | None = None
    next_cursor: str | None = None
    applied_filters: MarketFiltersOut | None = None


class MarketChainOut(BaseModel):
    """One registered chain as the market monitor currently sees it."""

    id: str
    name: str
    family: str
    quote_kind: str
    status: Literal["ok", "stale", "no_data", "error", "scanning"]
    rows: int
    last_observed_at: str | None = None
    age_seconds: int | None = None
    last_attempt_at: str | None = None
    last_error: str | None = None


class MarketTotalsOut(BaseModel):
    chains: int
    covered: int
    stale: int
    no_data: int
    error: int
    snapshots: int


class MarketOverviewOut(BaseModel):
    as_of: str
    chains: list[MarketChainOut]
    totals: MarketTotalsOut


class StoredSnapshotOut(BaseModel):
    """A persisted token observation with the contract's source and read-time age.

    ``source`` is null when the row carries no usable provenance (a blank name or the
    writer's ``unknown`` sentinel), and then ``age_seconds`` and ``stale`` are null too:
    there is no observation to age, and an unprovenanced row is never reported as fresh.
    """

    chain: str
    token_address: str
    symbol: str
    name: str
    price_usd: str | None = None
    liquidity_usd: str | None = None
    volume_24h_usd: str | None = None
    price_change_m5: str | None = None
    price_change_h1: str | None = None
    price_change_h6: str | None = None
    price_change_h24: str | None = None
    source: SourceOut | None = None
    observed_at: str
    age_seconds: int | None = None
    stale: bool | None = None
    pair_address: str | None = None
    dex: str | None = None
    base_token_address: str | None = None
    quote_token_address: str | None = None
    pair_created_at: str | None = None
    url: str | None = None
    pair_age_seconds: int | None = None


class PairOut(BaseModel):
    pair_address: str
    dex: str
    quote_token: str
    price_usd: str
    liquidity_usd: str | None = None
    volume_24h_usd: str | None = None
    url: str | None = None


class EvidenceFieldOut(BaseModel):
    """One token informatics/safety value with provenance.

    Missing or stale evidence is reported as unknown (known=false, value=None), never as zero.
    """

    value: str | None = None
    known: bool = False
    status: Literal["known", "unknown", "stale"] = "unknown"
    source: SourceOut | None = None
    observed_at: str | None = None
    age_seconds: int | None = None


class TokenSocialsOut(BaseModel):
    website: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    twitter: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    telegram: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)


class TokenSafetyReportOut(BaseModel):
    """Per-token safety/informatics evidence.

    Every field carries source and observation time. Missing values are unknown, never fake zeros.
    """

    mint_authority: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    freeze_authority: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    lp_burned_or_locked: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    buy_tax_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    sell_tax_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    top10_holder_share_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    dev_holding_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    dev_sold: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    bundlers_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    snipers_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    insiders_pct: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    holder_count: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    holder_trend: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    token_age_seconds: EvidenceFieldOut = Field(default_factory=EvidenceFieldOut)
    socials: TokenSocialsOut = Field(default_factory=TokenSocialsOut)


class TokenOut(BaseModel):
    """Token header whose source and age come from the contract, not the adapter.

    ``age_seconds`` is measured at read time from ``source``. ``stale`` is the contract's
    verdict at the same clock; when there is no source the age is null and ``stale`` is
    ``False`` because the token page treats a missing observation as unknown, not stale.
    """

    chain: str
    address: str
    symbol: str
    name: str
    price_usd: str | None = None
    liquidity_usd: str | None = None
    volume_24h_usd: str | None = None
    price_change_m5: str | None = None
    price_change_h1: str | None = None
    price_change_h6: str | None = None
    price_change_h24: str | None = None
    pairs: list[PairOut]
    safety: dict[str, Any]
    safety_report: TokenSafetyReportOut = Field(default_factory=TokenSafetyReportOut)
    source: SourceOut | None = None
    stale: bool
    age_seconds: int | None = None
    pair_address: str | None = None
    dex: str | None = None
    base_token_address: str | None = None
    quote_token_address: str | None = None
    pair_created_at: str | None = None
    url: str | None = None
    pair_age_seconds: int | None = None


class CandleOut(BaseModel):
    """One closed OHLCV bar. Prices are decimal strings; unknown volume is null."""

    open_time: str
    close_time: str
    timeframe_seconds: int
    open: str
    high: str
    low: str
    close: str
    volume: str | None = None


class CandlesOut(BaseModel):
    chain: str
    token_address: str
    timeframe: Literal["1m", "5m", "15m", "1h", "4h", "1d"]
    pool_address: str | None = None
    candles: list[CandleOut]
    source: SourceOut
    stale: bool
    reason: str | None = None


class CostPreviewOut(BaseModel):
    """The pre-trade cost sheet. Nulls are unknowns ("—"), never zeros."""

    platform_fee_usd: str
    venue_fee_usd: str
    network_fee_usd: str | None = None
    price_impact_pct: str | None = None
    slippage_bps: int | None = None
    worst_case_out: str | None = None
    fill_fee_usd: str
    source: SourceOut


class QuoteOut(BaseModel):
    chain: str
    token_in: str
    token_out: str
    side: str
    amount_in: str
    amount_out: str
    price: str
    price_impact_pct: str | None = None
    fee_usd: str
    network_fee_usd: str | None = None
    min_amount_out: str | None = None
    kind: str
    route: str | None = None
    source: SourceOut
    # Same sheet the journal records on the intent; the preview and the journal agree.
    cost_preview: CostPreviewOut


class TakeProfitTargetIn(BaseModel):
    """One rung of a take-profit ladder: a gain percent and the share it sells."""

    model_config = ConfigDict(extra="forbid")

    gain_pct: Decimal = Field(gt=0)
    # The share of the position this rung sells. Left blank, the server splits the
    # position equally across the rungs.
    fraction: Decimal | None = Field(default=None, gt=0, le=1)


class PaperOrderIn(BaseModel):
    """A manual paper order.

    Deliberately has no ``strategy_id``: strategy attribution is internal to the engine,
    which reaches the order service through ``KillSwitchExecutor``. It also has no
    ``actor``: the placing principal is resolved from the authenticated caller and a body
    that tries to supply it is refused. Unknown fields are refused (``422``, with the
    field named in ``loc``), so a hand-written request can neither claim strategy or
    principal attribution nor have a misspelt limit silently dropped. The refusal happens
    before the quote or any journal write.
    """

    model_config = ConfigDict(extra="forbid")

    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    side: Literal["buy", "sell"]
    # A buy may omit it: the server resolves the size from the effective profile and the
    # current equity. A sell needs an explicit amount or quantity, since an exit is sized
    # by the position rather than by a policy.
    amount_usd: Decimal | None = Field(default=None, gt=0)
    # Two more ways a buy may ask the server to size it. ``equity_pct`` is that share of
    # the account's equity; ``risk_usd`` is the price loss the buy may take at the stop
    # named by ``stop_loss_pct`` (fees are on top). At most one of amount_usd,
    # equity_pct and risk_usd is allowed.
    equity_pct: Decimal | None = Field(default=None, gt=0, le=100)
    risk_usd: Decimal | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=8, max_length=120)
    # The exact token quantity of a sell. The service bounds it to the open position.
    quantity: Decimal | None = Field(default=None, gt=0)
    # Sell a percentage of the live position (1-100). The server computes the quantity
    # from the held quantity, so the caller never sizes an exit by a stale mark.
    sell_percent: Decimal | None = Field(default=None, gt=0, le=100)
    # Sell the initial cost basis back, keeping any profit in the position.
    sell_initials: bool = False
    # A sell that exists to reduce the open position. Entry-only risk gates do not apply;
    # the position bound, quote freshness and an executable route still do.
    reduce_only: bool = False
    # Limit order: when set, the order is stored as "open" at this price instead of
    # filling immediately. None means a market order.
    limit_price: Decimal | None = Field(default=None, gt=0)
    # Protection arms created at entry and linked to the resulting position/order:
    # stop loss percent, take profit percent (single rung) or a ladder of up to
    # three targets, and trailing stop percent.
    stop_loss_pct: Decimal | None = Field(default=None, gt=0)
    take_profit_pct: Decimal | None = Field(default=None, gt=0)
    take_profit_levels: list[TakeProfitTargetIn] = Field(default_factory=list, max_length=3)
    trailing_pct: Decimal | None = Field(default=None, gt=0)
    # Optional requested risk profile. Precedence is the gate's: a strategy's pinned
    # profile is the bound, this request may only tighten it, and the deployment profile is
    # the default when neither names one. An unknown name and a looser-than-pinned entry
    # are both typed rejections.
    risk_profile: str | None = None
    trade_risk_profile: str | None = None
    profile: str | None = None

    @model_validator(mode="after")
    def sell_only_fields(self) -> PaperOrderIn:
        if self.side == "buy" and (
            self.reduce_only
            or self.quantity is not None
            or self.sell_percent is not None
            or self.sell_initials
        ):
            raise ValueError(
                "reduce_only, quantity, sell_percent and sell_initials are only valid for a sell"
            )
        if (
            self.side == "sell"
            and self.amount_usd is None
            and self.quantity is None
            and self.sell_percent is None
            and not self.sell_initials
        ):
            raise ValueError("a sell needs amount_usd, quantity, sell_percent or sell_initials")
        return self

    @model_validator(mode="after")
    def sizing_fields(self) -> PaperOrderIn:
        """One sizing input per buy, and the risk mode needs the stop it risks to."""
        named = [
            name
            for name, value in (
                ("amount_usd", self.amount_usd),
                ("equity_pct", self.equity_pct),
                ("risk_usd", self.risk_usd),
            )
            if value is not None
        ]
        if len(named) > 1:
            raise ValueError(f"name one of amount_usd, equity_pct and risk_usd, not {named}")
        if self.side == "sell" and (self.equity_pct is not None or self.risk_usd is not None):
            raise ValueError("equity_pct and risk_usd are only valid for a buy")
        if self.risk_usd is not None and self.stop_loss_pct is None:
            raise ValueError("risk_usd needs stop_loss_pct: the distance the risk is measured to")
        return self

    @model_validator(mode="after")
    def entry_protection_fields(self) -> PaperOrderIn:
        """Protection is set on the entry that opens a position, never on an exit."""
        has_protection = (
            self.stop_loss_pct is not None
            or self.take_profit_pct is not None
            or self.take_profit_levels
            or self.trailing_pct is not None
        )
        if self.side == "sell" and has_protection:
            raise ValueError(
                "stop_loss_pct, take_profit_pct, take_profit_levels and trailing_pct "
                "are only valid for a buy"
            )
        if self.take_profit_pct is not None and self.take_profit_levels:
            raise ValueError("name take_profit_pct or take_profit_levels, not both")
        if self.take_profit_levels:
            fractions = [level.fraction for level in self.take_profit_levels]
            if all(fraction is not None for fraction in fractions):
                total = sum(
                    (fraction for fraction in fractions if fraction is not None), Decimal(0)
                )
                if total > 1:
                    raise ValueError("take_profit_levels fractions must sum to at most 1")
            elif any(fraction is not None for fraction in fractions):
                raise ValueError(
                    "take_profit_levels must name every fraction or leave every fraction blank"
                )
        return self

    @field_validator("quantity", mode="before")
    @classmethod
    def finite_quantity(cls, value: object) -> object:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("quantity must be finite")
        if isinstance(value, Decimal) and not value.is_finite():
            raise ValueError("quantity must be finite")
        return value

    @field_validator("amount_usd", mode="before")
    @classmethod
    def finite_before_parse(cls, value: object) -> object:
        """Reject `1e400` (a JSON float that becomes infinity) before Decimal parsing."""
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("amount_usd must be finite")
        if isinstance(value, Decimal) and not value.is_finite():
            raise ValueError("amount_usd must be finite")
        return value

    @field_validator("amount_usd")
    @classmethod
    def cents(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        if not value.is_finite():
            raise ValueError("amount_usd must be finite")
        try:
            quantized = value.quantize(Decimal("0.01"))
        except InvalidOperation as exc:
            raise ValueError("amount_usd is outside the supported range") from exc
        if quantized <= 0:
            raise ValueError("amount_usd must be > 0")
        return quantized

    @field_validator("idempotency_key")
    @classmethod
    def ascii_key(cls, value: str) -> str:
        """Keys cross process and log boundaries; non-ASCII/control bytes are refused."""
        if not value.isascii():
            raise ValueError("idempotency_key must be ASCII")
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("idempotency_key must not contain control characters")
        return value


class RiskReasonOut(BaseModel):
    code: str
    message: str
    detail: Any = None


class FundingOut(BaseModel):
    """The audit of a paper no-risk top-up, as persisted on the order.

    Money stays a decimal string. ``cash_after_usd`` equals ``cash_before_usd`` on a
    cap-refused order: nothing was funded.
    """

    trigger: str
    shortfall_usd: str
    cash_before_usd: str
    cash_after_usd: str
    cap_usd: str
    group_id: str


class PolicyOut(BaseModel):
    """The trade-policy decision the order gate enforced (GH-107).

    The limits are the snapshot taken when the order was placed, not a live lookup: a later
    settings change must not rewrite what the order was measured against.
    """

    resolved_amount_usd: str
    profile: str | None = None
    limits: dict[str, Any]
    source: str
    # Choice findings the person passed before the fill, with the code and copy from the
    # one taxonomy. Rows written before warnings existed simply have an empty list.
    warnings: list[RiskReasonOut] = Field(default_factory=list)


class ActorOut(BaseModel):
    """Who placed an order, as the server recorded it.

    ``kind`` is ``human`` (the deployment operator), ``agent`` (a scoped key), ``strategy``
    (the engine) or ``unknown``. ``id`` addresses that kind: the operator subject, the agent
    key id, or the strategy id. It is null exactly when the kind is unknown, which is what a
    row written before the actor was recorded reports. A client can never supply this.
    """

    kind: str
    id: str | None = None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chain: str
    token_address: str
    side: str
    amount_usd: str
    status: str
    reason: str | None = None
    # The display text for ``reason``, derived from the one reason-code taxonomy so the
    # risk page never shows a bare code or a second, drifting copy of the messages.
    reason_message: str | None = None
    reasons: list[RiskReasonOut] = Field(default_factory=list)
    funding: FundingOut | None = None
    policy: PolicyOut | None = None
    quote_kind: str | None = None
    actor: ActorOut = Field(default_factory=lambda: ActorOut(kind="unknown"))
    # The approval this order waits in or was decided by. Null for a person's own order,
    # an engine order, and an agent order under the ``full_auto`` tier.
    approval_id: str | None = None
    approval_status: str | None = None
    created_at: str
    filled_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _derive_reasons(cls, data: Any) -> Any:
        if isinstance(data, dict):
            reason = data.get("reason")
            reasons = data.get("reasons")
            if reason is not None:
                from ezchain_core.reason_codes import message_for

                data = dict(data)
                data["reason_message"] = message_for(reason)
            if not reasons and reason is not None:
                from ezchain_core.reason_codes import message_for

                data = dict(data)
                data["reasons"] = [
                    {
                        "code": reason,
                        "message": message_for(reason),
                        "detail": None,
                    }
                ]
            elif reasons is None:
                data = dict(data)
                data["reasons"] = []
        return data


class FillOut(BaseModel):
    id: str
    order_id: str
    chain: str
    token_address: str
    side: str
    quantity: str
    price_usd: str
    notional_usd: str
    fee_usd: str
    quote_kind: str
    created_at: str


class ApprovalIntentOut(BaseModel):
    """The stored order request a person is approving, exactly as the agent proposed it."""

    model_config = ConfigDict(extra="allow")

    chain: str
    token_address: str
    side: str
    amount_usd: str
    idempotency_key: str
    strategy_id: str | None = None
    quantity: str | None = None
    reduce_only: bool = False
    risk_profile: str | None = None


class ApprovalDecisionOut(BaseModel):
    """The server's own risk evidence for an approval. Never text from the agent."""

    model_config = ConfigDict(extra="allow")

    stage: str | None = None
    allowed: bool | None = None
    reasons: list[RiskReasonOut] = Field(default_factory=list)
    warnings: list[RiskReasonOut] = Field(default_factory=list)


class ApprovalOut(BaseModel):
    """One agent order waiting for a person, and the record of what was decided.

    ``status`` is one declared lifecycle value and ``next_action`` names what a reader may
    do in it (``approve_or_reject`` while pending, ``execute`` for the one claim an
    approval takes, ``none`` once terminal). ``decided_by`` is the person; a null means no
    person has decided yet.
    """

    id: str
    order_id: str
    status: Literal[
        "pending", "approved", "rejected", "expired", "superseded", "executed", "failed"
    ]
    next_action: Literal["approve_or_reject", "execute", "none"]
    intent: ApprovalIntentOut
    risk_decision: ApprovalDecisionOut
    execution_reason: str | None = None
    decided_by: ActorOut | None = None
    decision_note: str | None = None
    created_at: str
    expires_at: str | None = None
    decided_at: str | None = None
    executed_at: str | None = None
    mode: str = "paper"


class ApprovalDecisionIn(BaseModel):
    """A person's decision. It carries a note, never an order: the stored intent executes."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


class ApprovalRejectIn(BaseModel):
    """A rejection requires the person's reason."""

    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=1, max_length=1000)


class AutomationTierIn(BaseModel):
    """Switch a user's automation tier. ``full_auto`` requires the acknowledgement."""

    model_config = ConfigDict(extra="forbid")

    tier: Literal["manual", "full_auto"]
    acknowledge_risk: bool = False

    @model_validator(mode="after")
    def full_auto_needs_acknowledgement(self) -> AutomationTierIn:
        if self.tier == "full_auto" and not self.acknowledge_risk:
            raise ValueError("switching to full_auto requires acknowledge_risk")
        return self


class AutomationDisclosureOut(BaseModel):
    version: str
    text: str
    acknowledged_at: str | None = None


class AutomationOut(BaseModel):
    """The per-user automation tier and the disclosure behind it.

    ``agent_orders`` is the plain-language consequence: ``wait_for_a_person`` under
    ``manual``, ``execute_automatically`` under ``full_auto``.
    """

    user_id: str
    tier: Literal["manual", "full_auto"]
    tiers: list[Literal["manual", "full_auto"]]
    updated_at: str | None = None
    updated_by: ActorOut | None = None
    disclosure: AutomationDisclosureOut
    agent_orders: Literal["wait_for_a_person", "execute_automatically"]


class AgentBucketCapIn(BaseModel):
    """Set one agent's cap. The cap is the most net cash that agent may deploy.

    Nothing else is settable: the bucket has no balance to write, because its deployment
    is the ledger's. An unknown field is refused (``422``), so a caller cannot smuggle a
    balance or a different agent id into the body — the agent id is in the path.
    """

    model_config = ConfigDict(extra="forbid")

    cap_usd: Decimal = Field(ge=0)


class AgentBucketOut(BaseModel):
    """One agent's bucket: the cap its owner set and what the ledger says it deployed.

    ``deployed_usd`` is the net cash this agent's journal legs moved, and
    ``available_usd`` is what is left of the cap (null when the cap is null, which no
    stored row produces). A deployment above the cap is a legitimate state after a
    lowering: it refuses new entries and never traps an exit.
    """

    agent_id: str
    cap_usd: str | None = None
    deployed_usd: str
    available_usd: str | None = None
    capped: bool = True
    owner: str | None = None
    updated_at: str | None = None
    updated_by: ActorOut | None = None
    mode: str = "paper"


class AgentBucketsOut(BaseModel):
    """Every agent whose owner set a cap. An uncapped agent is absent, not a zero row."""

    mode: str = "paper"
    as_of: str
    buckets: list[AgentBucketOut]


class PositionOut(BaseModel):
    """One open position, with the server's own verdict on its mark's freshness.

    ``mark_age_seconds`` is null when there is no usable observation, and ``mark_status``
    says why, so no client has to re-derive staleness from a timestamp.
    """

    chain: str
    token_address: str
    symbol: str
    quantity: str
    avg_cost_usd: str
    mark_usd: str | None = None
    market_value_usd: str | None = None
    unrealized_usd: str | None = None
    realized_usd: str
    source: SourceOut | None = None
    mark_status: Literal["fresh", "stale", "unknown", "future"] = "unknown"
    mark_age_seconds: int | None = None
    mode: str = "paper"
    name: str | None = None
    unrealized_pct: str | None = None


class PaperUnpricedPositionOut(BaseModel):
    """An open position whose mark is unknown: it is never valued at zero."""

    chain: str
    token_address: str
    symbol: str
    quantity: str


class PaperAssetCompositionOut(BaseModel):
    """One asset's server-computed contribution to the paper account.

    ``share_pct`` is null whenever equity is incomplete or non-positive. Cash is the USD
    settlement row (``kind = "cash"``); its value is always known, but its share is still
    withheld while the equity denominator is unknown.
    """

    chain: str
    token_address: str | None = None
    symbol: str
    kind: Literal["position", "cash"]
    quantity: str
    mark_usd: str | None = None
    market_value_usd: str | None = None
    share_pct: str | None = None
    source: SourceOut | None = None
    mark_status: Literal["fresh", "stale", "unknown", "future"]


class PaperWalletOut(BaseModel):
    """A paper wallet, or the unallocated cash bucket, and its ledger-derived cash.

    The row stores no balance: ``balance_usd`` is the sum of the cash legs attributed to
    it. ``mode`` travels with the number so a wallet read can never be mistaken for a live
    balance. ``id`` is null only for the ``unallocated`` row, which keeps cash whose
    attributed wallet id no longer has a row; it is a bucket, not a wallet, and it exists
    so the list is a complete partition of ``cash_usd``.
    """

    id: str | None = None
    chain: str
    asset: str
    label: str
    balance_usd: str
    mode: str = "paper"


class PaperWalletCompositionOut(BaseModel):
    """One wallet's contribution to equity: settled cash and its chain's positions.

    ``market_value_usd`` is null when any position on the wallet's chain is unpriced; the
    chain is never valued at zero. ``settled_usd`` is always known because it is a ledger
    sum. ``wallet_id`` is null only for the ``unallocated`` row that keeps positions on a
    chain with no wallet from disappearing out of the total.
    """

    wallet_id: str | None = None
    chain: str
    asset: str
    label: str
    settled_usd: str
    positions_usd: str | None = None
    market_value_usd: str | None = None
    share_pct: str | None = None
    mark_status: Literal["known", "unknown"]


class PaperChainCompositionOut(BaseModel):
    """One chain's server-computed total. Native quantity lives on the asset row.

    ``market_value_usd`` is null when any asset on the chain is unpriced: a partial chain
    total is never presented as the chain's value.
    """

    chain: str
    assets: int
    unpriced_assets: int = 0
    market_value_usd: str | None = None
    share_pct: str | None = None
    mark_status: Literal["fresh", "stale", "unknown", "future"]


class PaperAccountOut(BaseModel):
    """The paper account read model. Equity is withheld when any open mark is unknown."""

    cash_usd: str
    equity_usd: str | None = None
    realized_usd: str
    unrealized_usd: str | None = None
    complete: bool
    marks_unknown: bool
    known_market_value_usd: str
    unpriced_positions: list[PaperUnpricedPositionOut]
    by_chain: list[PaperChainCompositionOut]
    by_asset: list[PaperAssetCompositionOut]
    wallets: list[PaperWalletOut]
    by_wallet: list[PaperWalletCompositionOut]
    positions: list[PositionOut]
    mode: str = "paper"


class ReconciliationCheckOut(BaseModel):
    id: str
    ok: bool
    detail: str


class ReconciliationTotalsOut(BaseModel):
    genesis_usd: str
    cash_usd: str
    fills_cash_usd: str
    open_positions: int
    fills: int
    filled_orders: int
    orphan_fills: int
    filled_orders_without_single_fill: int
    negative_cash: int
    negative_positions: int
    quote_kinds: dict[str, int]


class ReconciliationOut(BaseModel):
    ok: bool
    checks: list[ReconciliationCheckOut]
    as_of: str
    totals: ReconciliationTotalsOut


class OpsSourceFreshnessOut(BaseModel):
    """Newest observation for one source class, as the ops sampler can prove it."""

    source: str
    source_class: str
    age_seconds: float | None = None


class OpsBreakerOut(BaseModel):
    """Live circuit breaker state for one provider."""

    provider: str
    state: str


class OpsQueueOut(BaseModel):
    """Depth of one bounded queue, with its configured capacity when one exists."""

    queue: str
    depth: int
    capacity: int | None = None


class OpsReadModelOut(BaseModel):
    """The four operational families the alerts and the ops page read.

    Every value comes from live state sampled by the API process. A family is absent only
    when the backing state cannot be read; the endpoint reports that absence explicitly so
    a broken read is never rendered as a healthy zero.
    """

    available: bool
    source_freshness: list[OpsSourceFreshnessOut] = Field(default_factory=list)
    freshness_budgets: dict[str, float] = Field(default_factory=dict)
    breakers: list[OpsBreakerOut] = Field(default_factory=list)
    queues: list[OpsQueueOut] = Field(default_factory=list)
    ledger_drift_entries: int | None = None


class KillSwitchOut(BaseModel):
    """One flag, one level: global, and it applies to every caller."""

    active: bool
    reason: str | None = None
    updated_at: str | None = None
    scope: Literal["global"] = "global"
    scopes: list[Literal["global"]] = Field(default_factory=lambda: list(KILL_SWITCH_SCOPES))


class KillSwitchIn(BaseModel):
    """One switch, one step, in either direction.

    Arming and releasing are symmetric: both accept an optional reason and both store it
    when supplied. The reason is operator bookkeeping, not a protection for a key or an
    outsider, so requiring it on release alone gated the owner's own trading.
    """

    model_config = ConfigDict(extra="forbid")

    active: bool
    reason: str | None = Field(default=None, max_length=200)


class AgentControlOut(BaseModel):
    """The operator's stop signal for running agent sessions, with its attribution."""

    armed: bool
    reason: str | None = None
    armed_by: str | None = None
    updated_at: str | None = None


class AgentControlIn(BaseModel):
    """One step of the agent control plane, in either direction."""

    model_config = ConfigDict(extra="forbid")

    active: bool
    reason: str | None = Field(default=None, max_length=200)


class StrategyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    token_symbol: str = Field(min_length=1, max_length=40)
    kind: Literal["momentum", "dip", "dca", "threshold", "graph", "plugin"]
    params: dict[str, Any] = Field(default_factory=dict)
    plugin_id: str | None = Field(default=None, min_length=3, max_length=128)
    plugin_version: str | None = Field(default=None, max_length=32)
    # A new strategy is always paused: only a person's arming decision makes it schedulable.
    status: Literal["active", "paused"] = "paused"

    @model_validator(mode="after")
    def plugin_identity(self) -> StrategyIn:
        if self.kind == "plugin" and not self.plugin_id:
            raise ValueError("plugin_id is required when kind is plugin")
        if self.kind != "plugin" and (
            self.plugin_id is not None or self.plugin_version is not None
        ):
            raise ValueError("plugin_id/plugin_version are only valid when kind is plugin")
        return self


class StrategyPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    params: dict[str, Any] | None = None
    status: Literal["active", "paused"] | None = None


class StrategyArmIn(BaseModel):
    """A person's arming decision: the limits, the evidence and the exact strategy."""

    notional_cap_usd: Decimal = Field(gt=0)
    max_positions: int = Field(ge=0)
    daily_loss_limit_usd: Decimal = Field(gt=0)
    approval_mode: Literal["auto", "confirm"] = "auto"
    backtest_id: str = Field(min_length=1, max_length=36)
    paper_forward_started_at: datetime
    paper_forward_ended_at: datetime
    # The exact strategy the person approved: its parameter hash and template version.
    graph_hash: str = Field(min_length=64, max_length=64)
    template_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def window_is_ordered(self) -> StrategyArmIn:
        if self.paper_forward_started_at >= self.paper_forward_ended_at:
            raise ValueError("the paper-forward window must end after it starts")
        return self


class StrategyOut(BaseModel):
    id: str
    name: str
    chain: str
    token_address: str
    token_symbol: str
    kind: str
    params: dict[str, Any]
    plugin_id: str | None = None
    plugin_version: str | None = None
    status: str
    # A per-strategy trade-policy override. Null inherits the deployment default.
    risk_profile: str | None = None
    last_run_at: str | None = None
    created_at: str


class StrategyRunOut(BaseModel):
    id: str
    strategy_id: str
    action: str
    reason: str
    inputs: dict[str, Any]
    order_id: str | None = None
    created_at: str


class GraphValidateIn(BaseModel):
    """The document is checked by the core validator, not by Pydantic here.

    ``Any`` is deliberate: a malformed document must produce the graph's own
    ``STRATEGY_GRAPH_INVALID`` envelope, not Pydantic's field-error list.
    """

    graph: Any = None


class GraphDryRunIn(BaseModel):
    graph: Any = None
    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    max_position_usd: Decimal | None = Field(default=None, gt=0)


class BacktestIn(BaseModel):
    """A backtest request. Exactly one of ``graph`` / ``strategy_id`` names the graph."""

    graph: Any = None
    strategy_id: str | None = Field(default=None, min_length=1, max_length=36)
    chain: str | None = Field(default=None, min_length=2, max_length=40)
    token_address: str | None = Field(default=None, min_length=8, max_length=160)
    timeframe: Literal["1m", "5m", "15m", "1h", "4h", "1d"]
    bars: int = Field(ge=1, le=1000)
    fee_bps: int = Field(ge=0, le=10_000)
    slippage_bps: int = Field(ge=0, le=10_000)
    starting_cash_usd: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def one_graph_source(self) -> BacktestIn:
        if (self.graph is None) == (self.strategy_id is None):
            raise ValueError("provide exactly one of graph or strategy_id")
        return self


class BacktestOut(BaseModel):
    id: str
    created_at: str
    label: str
    request: dict[str, Any]
    data_source: str
    fill_model: str
    data_mode: str | None = None
    metrics: dict[str, Any]
    equity: list[dict[str, Any]]
    trades: list[dict[str, Any]]
    node_hits: dict[str, int]
    final_cash_usd: str | None = None
    final_quantity: str | None = None
    final_equity_usd: str | None = None
    warmup_bars: dict[str, int] | None = None


class ProtectionArmIn(BaseModel):
    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    token_symbol: str = Field(min_length=1, max_length=40)
    kind: Literal["stop_loss", "trailing_stop", "take_profit"]
    params: dict[str, Any] = Field(default_factory=dict)
    profile_id: str | None = Field(default=None, min_length=1, max_length=36)
    expires_at: str | None = None


class ProtectionArmSetArmIn(BaseModel):
    kind: Literal["stop_loss", "trailing_stop", "take_profit"]
    params: dict[str, Any] = Field(default_factory=dict)
    profile_id: str | None = Field(default=None, min_length=1, max_length=36)
    expires_at: str | None = None


class ProtectionArmExpectIn(BaseModel):
    """One armed exit the panel read, with the params it read (#877 review)."""

    id: str = Field(min_length=1, max_length=36)
    params: dict[str, Any]


class ProtectionArmSetIn(BaseModel):
    """One screen's whole exit set for one position, saved in one transaction.

    ``source`` is the schema's own closed list, never a caller-supplied
    string: only the Trade screen saves a whole set today. ``expected_armed``
    is the armed set the panel last read, ids and params. A save whose
    baseline no longer matches is refused, so a panel can never replace an
    armed exit it has not seen; the engine raises a stop in place by
    rewriting its params, which is exactly such a change.
    """

    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    token_symbol: str = Field(min_length=1, max_length=40)
    source: Annotated[Literal["trade_screen"], Field(min_length=1, max_length=40)]
    profile_id: str | None = Field(default=None, min_length=1, max_length=36)
    expected_armed: list[ProtectionArmExpectIn] = Field(max_length=16)
    arms: list[ProtectionArmSetArmIn] = Field(min_length=1, max_length=16)


class ProtectionArmPatch(BaseModel):
    params: dict[str, Any]
    expected_version: int | None = Field(default=None, ge=1)


class ProtectionArmCancelIn(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)


class ProtectionArmOut(BaseModel):
    id: str
    chain: str
    token_address: str
    token_symbol: str
    kind: str
    status: str
    params: dict[str, Any]
    peak_usd: str | None = None
    triggered_levels: list[int] = Field(default_factory=list)
    triggered_at: str | None = None
    order_id: str | None = None
    expires_at: str | None = None
    profile_id: str | None = None
    origin: str | None = None
    version: int = 1
    last_evaluation: dict[str, Any] | None = None
    created_at: str
    updated_at: str
    mode: str = "paper"


class ProtectionArmSetOut(BaseModel):
    arms: list[ProtectionArmOut]
    replaced_arm_ids: list[str] = Field(default_factory=list)
    untouched_arm_ids: list[str] = Field(default_factory=list)


class ProtectionProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    chain: str | None = Field(default=None, min_length=2, max_length=40)
    kind: Literal["manual", "smart"]
    params: dict[str, Any] = Field(default_factory=dict)
    rules: list[str] = Field(default_factory=list)


class ProtectionProfilePatch(BaseModel):
    """Every field optional; an absent field keeps the row's value.

    ``chain`` is the one field where null is meaningful (make the profile
    global), so the router reads ``model_fields_set`` rather than the value.
    """

    name: str | None = Field(default=None, min_length=1, max_length=120)
    chain: str | None = Field(default=None, min_length=2, max_length=40)
    kind: Literal["manual", "smart"] | None = None
    params: dict[str, Any] | None = None
    rules: list[str] | None = None


class ProtectionProfileTargetOut(BaseModel):
    gain_pct: str
    size_pct: str


class ProtectionProfileMatchOut(BaseModel):
    chain: str | None = None
    type: str | None = None
    ages: list[str] = Field(default_factory=list)
    liquidity: str | None = None
    risk: str | None = None


class ProtectionProfileOut(BaseModel):
    id: str
    name: str
    chain: str | None = None
    kind: str
    stop_loss_pct: str | None = None
    trailing_pct: str | None = None
    take_profit_pct: str | None = None
    targets: list[ProtectionProfileTargetOut] = Field(default_factory=list)
    match: ProtectionProfileMatchOut = Field(default_factory=ProtectionProfileMatchOut)
    move_stop_to_entry: bool = False
    builtin: bool = False
    used_by_arms: int = 0
    rules: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str
    mode: str = "paper"


class ExitProfileDraftIn(BaseModel):
    """A profile an agent proposes, with the request it answered."""

    request: str = Field(min_length=1, max_length=500)
    name: str = Field(min_length=1, max_length=120)
    chain: str | None = Field(default=None, min_length=2, max_length=40)
    kind: Literal["manual", "smart"] = "smart"
    params: dict[str, Any] = Field(default_factory=dict)
    rules: list[str] = Field(default_factory=list)


class ExitProfileDraftOut(BaseModel):
    id: str
    request: str
    payload: dict[str, Any]
    status: str
    source: str
    profile_id: str | None = None
    decided_by_kind: str | None = None
    decided_by_id: str | None = None
    decided_at: str | None = None
    reason: str | None = None
    created_at: str
    updated_at: str
    mode: str = "paper"


class ExitProfileDraftRejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class ExitProfilePolicyIn(BaseModel):
    policy: Literal["ask", "allow"]


class ExitProfilePolicyOut(BaseModel):
    policy: Literal["ask", "allow"]
    policies: list[str] = Field(default_factory=lambda: ["ask", "allow"])


class ProtectionEvaluateOut(BaseModel):
    arm: ProtectionArmOut
    action: str
    reason: str
    sell_fraction: str
    order_id: str | None = None


class ProtectionEffectiveOut(BaseModel):
    chain: str
    profile: ProtectionProfileOut | None = None
    smart: ProtectionProfileOut | None = None
    source: Literal["choice", "chain", "smart", "default"] | None = None


class ProtectionEventOut(BaseModel):
    id: str
    arm_id: str
    seq: int
    action: str
    reason: str | None = None
    rule_snapshot: dict[str, Any] | None = None
    mark: str | None = None
    observed_at: str
    order_id: str | None = None
    created_at: str | None = None


SignalWindow = Literal["m5", "h1", "h6", "h24"]
SignalDirection = Literal["up", "down"]


class SignalMoverOut(BaseModel):
    """One ranked mover. The change is the window's own price change, as a decimal string."""

    rank: int
    chain: str
    token_address: str
    pair_address: str
    dex: str
    symbol: str
    name: str
    price_usd: str
    liquidity_usd: str
    volume_24h_usd: str | None = None
    change_pct: str
    source: SourceOut
    observed_at: str
    age_seconds: int


class SignalExclusionsOut(BaseModel):
    """Why rows did not reach the table.

    Every dropped row is counted under the first reason that applies to it. Unknown is
    its own bucket: an unknown value is never counted as a zero that failed a filter.
    """

    unknown_token: int = 0
    duplicate_token: int = 0
    stale: int = 0
    unknown_change: int = 0
    unknown_liquidity: int = 0
    below_liquidity_floor: int = 0
    wrong_direction: int = 0


class SignalAppliedOut(BaseModel):
    """The filters and the bounds this response was produced under."""

    chain: str
    window: SignalWindow
    direction: SignalDirection
    min_liquidity_usd: str
    max_age_seconds: int
    candidate_rows: int
    candidate_sort: str
    limit: int


class SignalMoversOut(BaseModel):
    """The movers read model for one window and one direction.

    An empty ``rows`` list carries a ``reason`` code. No mover is invented to fill it.
    """

    window: SignalWindow
    direction: SignalDirection
    as_of: str
    rows: list[SignalMoverOut]
    total: int
    limit: int
    truncated: bool = False
    reason: str | None = None
    rows_read: int = 0
    exclusions: SignalExclusionsOut = Field(default_factory=SignalExclusionsOut)
    applied: SignalAppliedOut
    source: SourceOut
    stale: bool = False


class PerformanceStatsOut(BaseModel):
    """Ledger-derived performance stats. A stat is ``insufficient_data`` when the ledger
    does not contain enough evidence to define it."""

    profit_factor: str
    expectancy_usd: str
    max_drawdown_pct: str
    return_pct: str = "insufficient_data"
    best_trade_usd: str = "insufficient_data"
    worst_trade_usd: str = "insufficient_data"
    avg_win_usd: str
    avg_loss_usd: str
    avg_hold_time_seconds: str
    sharpe_ratio: str
    closed_trades: int
    decided_trades: int
    win_rate_pct: str | None = None


class DailyPnlOut(BaseModel):
    """One UTC day of net P&L for a calendar heatmap."""

    date: str
    pnl_usd: str
    fees_usd: str


class StrategyPerformanceOut(BaseModel):
    """PAPER performance for one strategy, from the account ledger.

    ``realized_pnl_usd`` is net of fees and books a buy fee when the ledger pays it.
    ``market_value_usd`` is the strategy's contribution to account equity. An unknown
    mark leaves ``market_value_usd`` and ``unrealized_pnl_usd`` null and sets
    ``complete`` false; it is never valued at zero.
    """

    strategy_id: str
    label: Literal["PAPER"] = "PAPER"
    realized_pnl_usd: str
    unrealized_pnl_usd: str | None = None
    fees_usd: str
    trades: int
    wins: int
    losses: int
    win_rate_pct: str | None = None
    open_quantity: str | None = None
    avg_cost_usd: str | None = None
    mark_usd: str | None = None
    market_value_usd: str | None = None
    complete: bool = False
    marks_unknown: bool = False
    equity_curve: list[dict[str, str]]
    window: str = "all"
    source: str = "ledger"
    reason: str | None = None
    equity_series: list[dict[str, Any]] = []
    realized_pnl_series: list[dict[str, Any]] = []
    drawdown_series: list[dict[str, Any]] = []
    series: dict[str, Any] = {}
    stats: PerformanceStatsOut | None = None
    daily_pnl: list[DailyPnlOut] = []
    chain: str | None = None


class DiscoveryMetricOut(BaseModel):
    """One displayed number, its source and the age of that observation.

    ``known`` is explicit so a client cannot read a missing value as a zero: ``value`` is
    null exactly when nothing was measured, and then the source still says who was asked.
    """

    value: str | None = None
    known: bool = False
    unit: MetricUnit = "usd"
    source: SourceOut
    age_seconds: int | None = None


class DiscoverySafetyCheckOut(BaseModel):
    """One named safety check and what it proved.

    ``observed`` carries the source's own value so a reader can audit the verdict; it is
    null when the check had nothing to read, never a zero.
    """

    name: str
    status: SafetyStatus
    reason: str
    observed: str | None = None


class DiscoverySafetyOut(BaseModel):
    """The safety evidence behind a row's ``tradeable`` flag.

    ``status`` is ``verified`` only when every check is positive. ``unknown`` means a check
    went unanswered (a source outage, an unreadable field, or a row the read's safety budget
    did not reach), and ``reason`` names which; ``checked_at`` is null when no source
    answered, never a timestamp that would imply a check happened. ``checks`` is the
    per-check evidence, so a reader never has to trust the aggregate.
    """

    status: SafetyStatus
    reason: str
    checked_at: str | None = None
    source: SourceOut | None = None
    checks: list[DiscoverySafetyCheckOut] = Field(default_factory=list)


class DiscoveryBondingOut(BaseModel):
    """Bonding/migration state when the source provides it.

    Unknown means the source did not provide the value; it is never rendered as zero.
    """

    progress_pct: str | None = None
    progress_known: bool = False
    migration_state: Literal["unknown", "bonding", "migrated"] = "unknown"
    source: SourceOut | None = None
    observed_at: str | None = None


class DiscoveryNewPairOut(BaseModel):
    """One new pair: the token, its ages, its numbers and its safety verdict.

    ``tradeable`` is true only with positive safety evidence; it is the automation gate, so
    an agent, a strategy or a plugin may not open a position when it is false.
    ``not_tradeable_reason`` says why. A person is warned instead of refused: a flagged or
    unknown token carries that reason code in ``trade_warning``, is shown the warning where
    they act, and proceeds on the standard 650 ms hold (owner decision 3). A ``null``
    ``trade_warning`` on a non-tradeable row means the finding is an integrity refusal, not
    a warning. Every metric names its own source and age.
    """

    chain: str
    token_address: str
    pair_address: str
    dex: str
    symbol: str
    name: str
    url: str | None = None
    pair_created_at: str | None = None
    pair_age_seconds: int | None = None
    price_usd: DiscoveryMetricOut
    liquidity_usd: DiscoveryMetricOut
    volume_24h_usd: DiscoveryMetricOut
    price_change_h24_pct: DiscoveryMetricOut
    source: SourceOut
    observed_at: str
    age_seconds: int | None = None
    stale: bool = True
    safety: DiscoverySafetyOut
    tradeable: bool = False
    not_tradeable_reason: str | None = None
    bonding: DiscoveryBondingOut = Field(default_factory=DiscoveryBondingOut)
    trade_warning: str | None = None


class DiscoveryCoverageOut(BaseModel):
    """What the pass saw and what it dropped, so a short feed is explainable.

    ``candidates`` is every row read, ``deduped`` is how many tokens remained, and
    ``dropped`` counts each rejection under the first reason that applied to it.
    ``chains`` is the adapter's per-chain coverage, carried through unchanged: a chain with
    ``reason == "error"`` or ``"no_seeds"`` means the source failed or was never asked, which
    is not the same fact as a chain that answered and had nothing new. ``None`` means the
    pass made no per-chain claim (a global search), never "every chain was fine".
    """

    candidates: int = 0
    deduped: int = 0
    dropped: dict[str, int] = Field(default_factory=dict)
    truncated: bool = False
    chains: list[MarketCoverageOut] | None = None


class DiscoveryAppliedFiltersOut(BaseModel):
    """The request filters this page was produced under.

    Every field mirrors one query parameter; ``None`` means the filter was not set. They
    are kept apart from the floors above because a floor is a ``Settings`` bound the pass
    always applies, while a filter is a caller's choice for this one request.
    """

    min_age_seconds: int | None = None
    max_age_seconds: int | None = None
    min_liquidity_usd: str | None = None
    min_volume_usd: str | None = None
    min_change_pct: str | None = None
    max_change_pct: str | None = None
    source: str | None = None
    safety_status: str | None = None


class DiscoveryAppliedOut(BaseModel):
    """The floors, filters and bounds this response was produced under.

    The floors come from ``Settings`` where a field exists (`min_pair_age_minutes`,
    `min_liquidity_usd`, `max_mark_age_seconds`); only the feed window is still a module
    constant, and a Settings field for it is the documented follow-up. ``filters`` echoes
    the request's own filters. Echoing every bound here means a reader never has to guess
    which ones produced the page.
    """

    chain: str
    min_pair_age_seconds: int
    max_pair_age_seconds: int
    min_liquidity_usd: str
    max_mark_age_seconds: int
    safety_probe_usd: str
    candidate_rows: int
    candidate_sort: str
    limit: int
    filters: DiscoveryAppliedFiltersOut


class NewPairsOut(BaseModel):
    """The new-pairs read model: a bounded, deduplicated, safety-evidenced feed.

    An empty ``rows`` list carries a ``reason`` code. ``tradeable_on_page`` counts the rows
    of *this page* with positive safety evidence — ``total`` counts the population — which is
    zero in this build; a client must render the per-row ``safety`` rather than inferring
    from that count alone.
    """

    chain: str
    as_of: str
    rows: list[DiscoveryNewPairOut]
    total: int = 0
    limit: int = 20
    truncated: bool = False
    reason: str | None = None
    tradeable_on_page: int = 0
    coverage: DiscoveryCoverageOut
    applied: DiscoveryAppliedOut
    source: SourceOut
    stale: bool = False
    safety_policy: Literal["fail_closed"] = "fail_closed"


class DiscoveryFilterPresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    chain: str = Field(default="all", min_length=2, max_length=40)
    min_age_seconds: int | None = Field(default=None, ge=0)
    max_age_seconds: int | None = Field(default=None, ge=0)
    min_liquidity_usd: str | None = None
    min_volume_usd: str | None = None
    min_change_pct: str | None = None
    max_change_pct: str | None = None
    source: str | None = Field(default=None, max_length=64)
    safety_status: Literal["verified", "flagged", "unknown"] | None = None


class DiscoveryFilterPresetOut(BaseModel):
    id: str
    name: str
    chain: str
    min_age_seconds: int | None = None
    max_age_seconds: int | None = None
    min_liquidity_usd: str | None = None
    min_volume_usd: str | None = None
    min_change_pct: str | None = None
    max_change_pct: str | None = None
    source: str | None = None
    safety_status: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class LiveTradeIn(BaseModel):
    """What to trade live. No mode, actor, quote or key field exists, and extras refuse.

    A buy is sized in USD. A sell is sized by its token quantity; without one it closes
    the position.
    """

    model_config = ConfigDict(extra="forbid")

    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    side: Literal["buy", "sell"]
    amount_usd: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    quantity: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def one_size(self) -> LiveTradeIn:
        if self.side == "buy" and (self.amount_usd is None or self.quantity is not None):
            raise ValueError("a live buy is sized by amount_usd alone")
        if self.side == "sell" and self.amount_usd is not None:
            raise ValueError("a live sell is sized by quantity, or closes the position")
        return self


class LiveQuoteOut(BaseModel):
    """The quote a person confirms. The token is valid for this trade until it expires."""

    side: Literal["buy", "sell"]
    amount_in: str
    amount_out: str
    min_amount_out: str
    price_usd: str
    network_fee_usd: str | None
    max_priority_fee_lamports: int
    confirm_token: str
    expires_at: str
    # What a person accepts by confirming. A finding that is not listed here refuses.
    warnings: list[RiskReasonOut] = Field(default_factory=list)


class LiveOrderIn(LiveTradeIn):
    """A confirmed live order."""

    idempotency_key: str = Field(min_length=8, max_length=120)
    confirm_token: str = Field(min_length=16, max_length=1024)


class LiveAccountOut(BaseModel):
    """The live book, projected from its own ledger rows. Never summed with paper.

    ``opened`` is false until live execution first runs: there is then no live account, and
    every amount is null rather than zero.
    """

    mode: Literal["live"]
    opened: bool
    as_of: datetime
    cash_usd: str | None
    equity_usd: str | None
    realized_usd: str | None
    unrealized_usd: str | None
    complete: bool
    positions: list[PositionOut]


class SignerScopeOut(BaseModel):
    """What the signer may sign with nobody present. Set on the host, read only here."""

    owner: str
    chain: str
    token_allowlist: list[str]
    max_per_trade_usd: str
    max_per_day_usd: str
    expires_at: str


class SignerStateOut(BaseModel):
    """The signer process as a person may see it: public facts and never a key."""

    configured: bool
    reachable: bool
    unlocked: bool
    handle_id: str | None
    address: str | None
    fingerprint: str | None
    scopes: list[SignerScopeOut]
    reason: str | None


class LiveExecutionOut(BaseModel):
    """What the ledger and the outbox prove about one live order."""

    order_id: str
    mode: Literal["live"]
    status: Literal["filled", "pending", "refused", "failed", "unknown"]
    transaction_hash: str | None
    reason: str | None


class LivePrepareIn(BaseModel):
    """A live order request. It has no actor, quote, approval or key field.

    The actor is resolved from the authenticated principal at the edge, and the quote and
    approval come from the engine's priced order. Unknown fields are refused so a client
    cannot smuggle a mode, a venue or a signature into the prepare phase.
    """

    model_config = ConfigDict(extra="forbid")

    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=8, max_length=160)
    side: Literal["buy", "sell"]
    amount_usd: Decimal = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=120)

    @field_validator("amount_usd", mode="before")
    @classmethod
    def finite_amount(cls, value: object) -> object:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("amount_usd must be finite")
        if isinstance(value, Decimal) and not value.is_finite():
            raise ValueError("amount_usd must be finite")
        return value

    @field_validator("idempotency_key")
    @classmethod
    def ascii_key(cls, value: str) -> str:
        if not value.isascii() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("idempotency_key must be printable ASCII")
        return value


class LiveWalletTransactionOut(BaseModel):
    """The transaction object an EIP-1193 wallet signs and sends itself."""

    to: str
    value: str
    data: str
    chain_id: int
    gas: str | None = None
    max_fee_per_gas: str | None = None
    max_priority_fee_per_gas: str | None = None
    nonce: int | None = None


class LivePrepareOut(BaseModel):
    """Unsigned bytes and the two digests the wallet response must echo.

    ``transaction`` is present for a chain whose wallet signs and broadcasts itself; the
    bytes stay the approval's identity and the wallet returns a transaction hash.
    """

    order_id: str
    mode: Literal["live"]
    chain: str
    raw: str
    payload_digest: str
    approval_digest: str
    transaction: LiveWalletTransactionOut | None = None


class LiveSubmitIn(BaseModel):
    """The wallet's answer: a signature over the bytes, or a broadcast transaction hash."""

    model_config = ConfigDict(extra="forbid")

    raw: str | None = Field(default=None, min_length=2)
    signature: str | None = Field(default=None, min_length=2)
    payload_digest: str | None = Field(default=None, min_length=8)
    approval_digest: str | None = Field(default=None, min_length=8)
    transaction_hash: str | None = Field(default=None, min_length=2)


class LiveOrderStatusOut(BaseModel):
    """A mode-tagged order status. A paper read can never answer for a live order."""

    order_id: str
    mode: Literal["live"]
    status: str
    approval_digest: str | None = None
    transaction_hash: str | None = None
    reason: str | None = None
    replayed: bool = False


class KeyHandleIn(BaseModel):
    """The public facts of one signing handle.

    There is no field for a key, seed or passphrase: a handle names an opaque id, its
    owner, its custody tier, the chain, the public address and a SHA-256 fingerprint.
    """

    model_config = ConfigDict(extra="forbid")

    handle_id: str = Field(min_length=1, max_length=80)
    owner: str = Field(min_length=1, max_length=120)
    custody: str = Field(min_length=1, max_length=40)
    chain: str = Field(min_length=1, max_length=40)
    address: str = Field(min_length=1, max_length=160)
    fingerprint: str = Field(min_length=64, max_length=64)


class KeyRotationIn(BaseModel):
    """Rotate one owner's signing key. ``current`` is public metadata, never a key."""

    model_config = ConfigDict(extra="forbid")

    owner: str = Field(min_length=1, max_length=120)
    current: KeyHandleIn
    new: KeyHandleIn
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def non_blank_reason(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a Red key action needs a reason")
        return value.strip()


class KeyRevocationIn(BaseModel):
    """Revoke one owner's signing key without a replacement."""

    model_config = ConfigDict(extra="forbid")

    owner: str = Field(min_length=1, max_length=120)
    current: KeyHandleIn
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def non_blank_reason(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a Red key action needs a reason")
        return value.strip()


class KeyRotationOut(BaseModel):
    """One public audit line. Fingerprints are hashes; no key is ever returned."""

    action: str
    owner: str
    actor: str
    reason: str
    recorded_at: str
    old_handle_id: str | None = None
    old_fingerprint: str | None = None
    new_handle_id: str | None = None
    new_fingerprint: str | None = None


class KeyRotationAuditOut(KeyRotationOut):
    """A stored audit line, with its stable id."""

    id: str


class IdentityPolicyOut(BaseModel):
    """What one signing identity is for: a label, a chain and public USD bounds.

    There is no field for a key, a seed or a passphrase; the policy only describes what
    the identity may sign, never how to sign with it.
    """

    label: str
    chain: str
    max_per_trade_usd: str
    max_per_day_usd: str
    token_allowlist: list[str]
    enabled: bool


class SigningIdentityOut(BaseModel):
    """One public signing handle and the policy that says what it signs for.

    The fingerprint is a SHA-256 of the public key, the address is public, and the
    custody tier names where the key lives. None of these is key material.
    """

    handle_id: str
    owner: str
    custody: str
    chain: str
    address: str
    fingerprint: str
    policy: IdentityPolicyOut


class ReadinessCheckOut(BaseModel):
    """One live-readiness check: what it is, whether it passed, and why it did not."""

    id: str
    label: str
    ok: bool
    detail: str
    reason_code: str | None = None


class LiveReadinessOut(BaseModel):
    """Every check the live switch reads, plus the effective limits. No key material."""

    mode: str
    ready: bool
    failed_check: str | None = None
    checks: list[ReadinessCheckOut]
    limits: dict[str, str | list[str] | None]


class LiveSwitchIn(BaseModel):
    """A switch request. The mode is never a free field: only paper or live is targetable."""

    model_config = ConfigDict(extra="forbid")

    target: Literal["paper", "live"]
    acknowledge_risk: bool = False


class LiveSwitchOut(BaseModel):
    """The decision: whether it was granted, what mode resulted, and the first refusal."""

    target: Literal["paper", "live"]
    granted: bool
    ready: bool
    mode: str
    switched: bool
    failed_check: str | None = None
    reason_code: str | None = None
    message: str
    checks: list[ReadinessCheckOut]
    limits: dict[str, str | list[str] | None]

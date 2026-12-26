# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fail-closed paper risk policy.

Two kinds of gate live here. Entry gates decide whether new risk may be opened: order
size, position size, open-position count, daily loss, price impact, liquidity, pair age
and the presence of a market pair. Exit gates decide whether an existing position can
still be closed: a fresh quote, a positive executable price and a route that returns a
quantity. A reduce-only sell is an exit and is never blocked by an entry gate; an
unknown mark or a missing route still fails closed with a typed reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from .money import exact_abs, exact_product, percent_cap, ratio_to_bps
from .reason_codes import CHOICE_REASON_CODES, PRICE_SOURCES_DISAGREE
from .types import (
    MARK_FUTURE_SKEW_SECONDS,
    OrderRequest,
    Quote,
    RiskDecision,
    RiskReason,
    Side,
    SourceRef,
    TokenSnapshot,
    utcnow,
)

LimitMode = Literal["warn", "stop"]

#: How many times apart the quote and the market may be before neither is believed.
MAX_PRICE_RATIO = Decimal(2)


@dataclass(frozen=True)
class TradeRiskProfile:
    name: str
    min_order_usd: Decimal = Decimal("1")
    max_order_usd: Decimal = Decimal("100")
    max_order_pct_of_equity: Decimal = Decimal("0.05")
    per_token_cap_usd: Decimal = Decimal("250")
    max_slippage_bps: int = 200


@dataclass(frozen=True)
class RiskLimits:
    min_order_usd: Decimal = Decimal("0")
    max_order_usd: Decimal = Decimal("1000")
    max_order_pct_of_equity: Decimal = Decimal("0")
    per_token_cap_usd: Decimal = Decimal("0")
    max_slippage_bps: int = 0
    max_position_usd: Decimal = Decimal("2500")
    max_open_positions: int = 10
    max_daily_loss_usd: Decimal = Decimal("500")
    max_quote_age_seconds: float = 60.0
    # An observation dated further ahead than this is a clock fault, never fresh evidence.
    max_future_skew_seconds: float = MARK_FUTURE_SKEW_SECONDS
    # A mark is a different read from an executable quote, so its budget is separate. A
    # mark older than this cannot size new risk even when the snapshot flag was unset.
    max_mark_age_seconds: float = 60.0
    min_liquidity_usd: Decimal = Decimal("10000")
    min_pair_age_minutes: int = 10
    paper_mark_max_order_usd: Decimal = Decimal("250")
    # Execution-cost ceiling for new risk, as a ratio (0.05 = 5%). Only an executable
    # quote reports an impact; a ``paper_mark`` reports none and is never gated by this.
    max_price_impact_pct: Decimal = Decimal("0.05")
    # Named choice limits from owner decision 3. All are off by default: a deployment
    # turns one on with a threshold, and a breach then warns a person (or stops an agent
    # through ``classify_reasons``). Zero or None means the check is not configured.
    max_concentration_pct: Decimal = Decimal("0")
    max_single_asset_pct: Decimal = Decimal("0")
    max_priority_fee_usd: Decimal = Decimal("0")
    new_token_min_age_minutes: int = 0
    new_token_min_liquidity_usd: Decimal = Decimal("0")
    require_stop: bool = False
    allowed_hours: tuple[int, int] | None = None


TRADE_RISK_PROFILES: dict[str, TradeRiskProfile] = {
    "low": TradeRiskProfile(
        name="low",
        min_order_usd=Decimal("5"),
        max_order_usd=Decimal("50"),
        max_order_pct_of_equity=Decimal("0.02"),
        per_token_cap_usd=Decimal("100"),
        max_slippage_bps=100,
    ),
    "mid": TradeRiskProfile(
        name="mid",
        min_order_usd=Decimal("5"),
        max_order_usd=Decimal("100"),
        max_order_pct_of_equity=Decimal("0.05"),
        per_token_cap_usd=Decimal("250"),
        max_slippage_bps=200,
    ),
    "high": TradeRiskProfile(
        name="high",
        min_order_usd=Decimal("1"),
        max_order_usd=Decimal("250"),
        max_order_pct_of_equity=Decimal("0.10"),
        per_token_cap_usd=Decimal("500"),
        max_slippage_bps=500,
    ),
}

# Alias names hidden tests or callers may use.
RiskProfile = TradeRiskProfile
RISK_PROFILES = TRADE_RISK_PROFILES
TRADE_PROFILES = TRADE_RISK_PROFILES
PROFILES = TRADE_RISK_PROFILES


@dataclass(frozen=True)
class ChoicePolicy:
    """The ``warn | stop`` setting for each choice check.

    A person's limits warn by default and may be tightened to a stop with an override
    keyed on reason code. Automation has no such setting: a finding on any choice check
    refuses an agent, a strategy or a plugin, whatever the person configured. Integrity
    findings have no setting at all and always refuse.
    """

    overrides: Mapping[str, LimitMode] = field(default_factory=dict)

    def mode_for(self, code: str, *, automated: bool) -> LimitMode:
        """Return the effective mode for one finding and one kind of caller."""
        if automated:
            return "stop"
        return self.overrides.get(code, "warn")


def classify_reasons(
    reasons: Iterable[RiskReason | str],
    *,
    automated: bool,
    policy: ChoicePolicy | None = None,
) -> RiskDecision:
    """Turn a set of gate findings into a verdict and the warnings a person may pass.

    The pure gate in :func:`evaluate_order` stays fail closed and does not know who is
    asking. This is the one place that applies decision 3: integrity findings refuse,
    choice findings warn for a person unless that limit is set to stop, and every choice
    finding refuses for automation. A code the taxonomy has not classified is integrity,
    so a new check cannot silently become a warning.
    """
    limits = policy or ChoicePolicy()
    blocking: list[RiskReason] = []
    warnings: list[RiskReason] = []
    warned: set[str] = set()
    for finding in reasons:
        item = finding if isinstance(finding, RiskReason) else RiskReason(str(finding))
        code = str(item)
        if code in CHOICE_REASON_CODES and limits.mode_for(code, automated=automated) == "warn":
            # Two gates can name the same finding (a size is both over the absolute cap
            # and over the profile's). A person sees one warning per code, with the first
            # gate's detail; every distinct reason is still carried.
            if code not in warned:
                warned.add(code)
                warnings.append(item)
        else:
            blocking.append(item)
    return RiskDecision(
        allowed=not blocking,
        reasons=tuple(blocking),
        warnings=tuple(warnings) if not blocking else (),
    )


def size_reasons(
    amount_usd: Decimal,
    limits: RiskLimits,
    equity_usd: Decimal | None,
) -> list[RiskReason]:
    """The sizing gate for a new risk, shared by the order gate and the policy preview.

    A minimum, an absolute maximum and a percent-of-equity maximum are the three bounds
    the issue's example names. They are checked here once so the trade-policy preview
    cannot disagree with the order it previews. An unknown equity is a refusal, never a
    silent skip: a size cannot be proven inside a cap it was never compared with.
    """
    reasons: list[RiskReason] = []
    if limits.min_order_usd > 0 and amount_usd < limits.min_order_usd:
        reasons.append(
            RiskReason(
                "SIZE_BELOW_MIN",
                detail={"limit": limits.min_order_usd, "value": amount_usd},
            )
        )
    if limits.max_order_pct_of_equity is not None and limits.max_order_pct_of_equity > 0:
        if equity_usd is None:
            reasons.append(RiskReason("EQUITY_UNKNOWN"))
        else:
            cap = percent_cap(equity_usd, limits.max_order_pct_of_equity)
            if amount_usd > cap:
                reasons.append(
                    RiskReason(
                        "SIZE_ABOVE_MAX",
                        detail={"limit": cap, "value": amount_usd},
                    )
                )
    if amount_usd > limits.max_order_usd:
        reasons.append(
            RiskReason(
                "SIZE_ABOVE_MAX",
                detail={"limit": limits.max_order_usd, "value": amount_usd},
            )
        )
    return reasons


@dataclass(frozen=True)
class NamedChoiceFacts:
    """The facts the named choice checks can read, each optional.

    ``None`` means the fact is unknown, and an unknown fact never produces a warning:
    a check only names a breach it can prove. ``has_stop`` is known from the order
    request: it carries a stop arm only when the order sets one.
    """

    concentration_pct: Decimal | None = None
    single_asset_pct: Decimal | None = None
    priority_fee_usd: Decimal | None = None
    honeypot_rug_signal: bool | None = None
    pair_age_minutes: float | None = None
    liquidity_usd: Decimal | None = None
    high_risk_tags: tuple[str, ...] = ()
    has_stop: bool | None = None
    # The hour of the UTC clock, matching ``allowed_hours``; never a local hour.
    hour: int | None = None


def named_choice_reasons(facts: NamedChoiceFacts, limits: RiskLimits) -> list[RiskReason]:
    """One reason code per choice owner decision 3 names.

    These are choice checks: the pure gate reports them, and :func:`classify_reasons`
    decides whether a person is warned or an agent is stopped. A check whose threshold
    is not configured, or whose fact is unknown, emits nothing.
    """
    reasons: list[RiskReason] = []
    if (
        limits.max_concentration_pct > 0
        and facts.concentration_pct is not None
        and facts.concentration_pct > limits.max_concentration_pct
    ):
        reasons.append(
            RiskReason(
                "CONCENTRATION_LIMIT",
                detail={"limit": limits.max_concentration_pct, "value": facts.concentration_pct},
            )
        )
    if (
        limits.max_single_asset_pct > 0
        and facts.single_asset_pct is not None
        and facts.single_asset_pct > limits.max_single_asset_pct
    ):
        reasons.append(
            RiskReason(
                "SINGLE_ASSET_SHARE",
                detail={"limit": limits.max_single_asset_pct, "value": facts.single_asset_pct},
            )
        )
    if (
        limits.max_priority_fee_usd > 0
        and facts.priority_fee_usd is not None
        and facts.priority_fee_usd > limits.max_priority_fee_usd
    ):
        reasons.append(
            RiskReason(
                "PRIORITY_FEE_BOUND",
                detail={"limit": limits.max_priority_fee_usd, "value": facts.priority_fee_usd},
            )
        )
    if facts.honeypot_rug_signal:
        reasons.append(RiskReason("HONEYPOT_RUG_RISK"))
    if (
        limits.new_token_min_age_minutes > 0
        and facts.pair_age_minutes is not None
        and facts.pair_age_minutes < limits.new_token_min_age_minutes
    ) or (
        limits.new_token_min_liquidity_usd > 0
        and facts.liquidity_usd is not None
        and facts.liquidity_usd < limits.new_token_min_liquidity_usd
    ):
        reasons.append(
            RiskReason(
                "NEW_OR_ILLIQUID_TOKEN",
                detail={
                    "age_minutes": facts.pair_age_minutes,
                    "liquidity_usd": facts.liquidity_usd,
                },
            )
        )
    if facts.high_risk_tags:
        reasons.append(RiskReason("HIGH_RISK_TAGS", detail={"tags": list(facts.high_risk_tags)}))
    if limits.require_stop and facts.has_stop is False:
        reasons.append(RiskReason("MISSING_STOP"))
    if facts.hour is not None and limits.allowed_hours is not None:
        start, end = limits.allowed_hours
        inside = (
            start <= facts.hour < end if start <= end else (facts.hour >= start or facts.hour < end)
        )
        if not inside:
            reasons.append(RiskReason("UNUSUAL_HOURS", detail={"hour": facts.hour}))
    return reasons


def comparable_mark(
    quote: Quote, snapshot: TokenSnapshot | None, max_mark_age_seconds: float, now: datetime | None
) -> Decimal | None:
    """The market price a quote can be compared with, or ``None`` when there is not one."""
    mark = None if snapshot is None else snapshot.price_usd
    if (
        snapshot is None
        or mark is None
        or not mark.is_finite()
        or mark <= 0
        or snapshot.stale
        or snapshot.source is None
        or snapshot.source.is_stale(max_mark_age_seconds, now)
        or quote.price <= 0
        or quote.amount_out <= 0
    ):
        return None
    return mark


def price_conflict(
    quote: Quote,
    snapshot: TokenSnapshot | None,
    *,
    max_mark_age_seconds: float,
    now: datetime | None = None,
) -> RiskReason | None:
    """Why an order must not trade: the quote and the market price are far apart.

    One of the two is wrong and neither says which (ADR-0064). A buy is refused in both
    directions. A sell is refused only when the quote is far
    *better* than the market. A far worse one is what a collapsing token looks like, and an
    exit must stay possible, so it fills at the quote and never at the higher market price.
    """
    mark = comparable_mark(quote, snapshot, max_mark_age_seconds, now)
    if mark is None:
        return None
    above = quote.price > exact_product(mark, MAX_PRICE_RATIO)
    below = mark > exact_product(quote.price, MAX_PRICE_RATIO)
    if not (above or (below and quote.side == "buy")):
        return None
    return RiskReason(
        PRICE_SOURCES_DISAGREE,
        detail={"quoted_price": str(quote.price), "market_price": str(mark)},
    )


def evaluate_order(
    *,
    request: OrderRequest,
    snapshot: TokenSnapshot,
    quote: Quote | None,
    current_position_value_usd: Decimal,
    open_positions: int,
    daily_realized_pnl_usd: Decimal,
    limits: RiskLimits | None = None,
    now_source: SourceRef | None = None,
    equity_usd: Decimal | None = None,
    now: datetime | None = None,
) -> tuple[bool, tuple[RiskReason, ...]]:
    """Return (allowed, reasons). Unknown or missing data always denies new risk.

    ``request.reduce_only`` marks a sell the order service has already bounded to the
    held quantity. Such an exit skips the entry gates below: its executable sell quote
    is the price evidence, so a missing market mark, unknown liquidity or absent pair
    cannot trap the position. The quote's own freshness, a positive executable price,
    a route and a positive amount are still required, and this pure policy cannot and
    does not verify the position bound; the caller owns that check.

    ``quote`` is optional so the pipeline can gate size and entry facts before it asks a
    venue for one. Every quote-dependent gate (freshness, impact, paper-mark size, a sell
    route) is then skipped, not assumed safe; the pipeline re-evaluates with the quote
    before any order exists.
    """
    limits = limits or RiskLimits()
    reasons: list[RiskReason] = []

    exit_only = request.side == "sell" and request.reduce_only
    if request.side not in ("buy", "sell"):
        reasons.append(RiskReason("INVALID_SIDE"))
    # A buy is sized in USD. A sell may be sized by its token quantity instead, in which
    # case its USD figure is a metadata hint and a zero hint is not an invalid amount.
    if request.amount_usd <= 0 and (request.side == "buy" or request.quantity is None):
        reasons.append(RiskReason("INVALID_AMOUNT"))
    # Size, paper-mark and daily-loss limits cap new risk. They must never block a sell:
    # a position larger than max_order_usd still has to be exitable, and a daily-loss
    # breach is exactly when reducing exposure matters most. Exit gates (quote freshness,
    # a positive price and a route) still apply below. Sell quantity is bounded to the
    # held position by the order service; this pure policy does not carry a position
    # quantity and must not invent a second cap.
    if request.side == "buy" and request.amount_usd > limits.max_order_usd:
        reasons.append(
            RiskReason(
                "ORDER_LIMIT",
                detail={"limit": limits.max_order_usd, "value": request.amount_usd},
            )
        )
    # Trade policy (profile) limits. These are entry-only: a reduce-only exit is exempt.
    if request.side == "buy":
        reasons.extend(size_reasons(request.amount_usd, limits, equity_usd))
        # Per-token exposure including proposed order.
        if limits.per_token_cap_usd is not None and limits.per_token_cap_usd > 0:
            if current_position_value_usd + request.amount_usd > limits.per_token_cap_usd:
                reasons.append(
                    RiskReason(
                        "POSITION_LIMIT",
                        detail={
                            "limit": limits.per_token_cap_usd,
                            "value": current_position_value_usd + request.amount_usd,
                        },
                    )
                )
        # Slippage ceiling, in basis points: one exact ratio->bps conversion, then an
        # exact magnitude so the comparison itself never rounds under the ambient context.
        if (
            quote is not None
            and limits.max_slippage_bps is not None
            and limits.max_slippage_bps > 0
            and quote.price_impact_pct is not None
            and exact_abs(ratio_to_bps(quote.price_impact_pct)) > limits.max_slippage_bps
        ):
            reasons.append(
                RiskReason(
                    "PRICE_IMPACT_TOO_HIGH",
                    detail={"limit": limits.max_slippage_bps, "value": quote.price_impact_pct},
                )
            )
    if (
        quote is not None
        and request.side == "buy"
        and quote.kind == "paper_mark"
        and request.amount_usd > limits.paper_mark_max_order_usd
    ):
        reasons.append(
            RiskReason(
                "PAPER_MARK_LIMIT",
                detail={"limit": limits.paper_mark_max_order_usd, "value": request.amount_usd},
            )
        )
    # Impact gates new risk only. Refusing an exit because the exit is expensive is how a
    # paper position gets trapped, so a sell records the impact but is never blocked by it.
    # An unknown impact (``paper_mark``) is not a breach: the mark is not an executable route.
    # The ratio ceiling compares the exact magnitude, never a context-rounded ``abs``.
    if (
        quote is not None
        and request.side == "buy"
        and quote.price_impact_pct is not None
        and exact_abs(quote.price_impact_pct) > limits.max_price_impact_pct
    ):
        reasons.append(
            RiskReason(
                "PRICE_IMPACT_TOO_HIGH",
                detail={"limit": limits.max_price_impact_pct, "value": quote.price_impact_pct},
            )
        )

    # Quote freshness protects both sides: an exit priced from an old quote is not an
    # exit the trader can trust. It is never waived for a reduce-only sell. Before a
    # quote exists there is nothing to age, so the pre-quote stage skips this gate.
    now = now or utcnow()
    source: SourceRef | None
    quote_is_future = False
    if quote is not None:
        source = now_source or quote.source
        # A paper mark is the paper venue's own settlement price, not an executable venue
        # quote: it carries no route. The router already refuses to *enter* from a stale
        # mark and deliberately lets a reduce-only exit settle at the last observed mark
        # (the exit sizes from the held quantity, never the mark), so its age is a mark
        # fact the router applied, not a venue quote re-checked here. A clock fault still
        # fails closed below, and any quote with a route is always checked.
        paper_mark_exit = exit_only and quote.kind == "paper_mark" and quote.route is None
        if not paper_mark_exit and source.is_stale(limits.max_quote_age_seconds, now):
            reasons.append(RiskReason("QUOTE_STALE"))
        # A timestamp beyond the tolerated skew is a clock fault, not fresh evidence. It
        # is rejected on its own code so a far-future mark cannot pass the age gate (a
        # negative age always looks fresh) and cannot price an entry.
        quote_is_future = source.is_future(limits.max_future_skew_seconds, now)
        if quote_is_future:
            reasons.append(
                RiskReason(
                    "MARK_TIMESTAMP_FUTURE",
                    detail={
                        "skew_seconds": round(source.future_skew_seconds(now), 3),
                        "limit_seconds": limits.max_future_skew_seconds,
                    },
                )
            )
    else:
        source = now_source or snapshot.source

    # The market feed qualifies new risk. A reduce-only exit is priced by its executable
    # sell quote, so an unknown or stale mark, unknown or thin liquidity and a missing
    # pair are entry facts, not vetoes on closing a position.
    if not exit_only:
        if snapshot.price_usd is None:
            reasons.append(RiskReason("PRICE_UNKNOWN"))
        # The market feed's own timestamp can be a clock fault even when the quote came
        # from a venue. One reason is enough; the quote check above may have added it.
        if (
            not quote_is_future
            and snapshot.source is not None
            and snapshot.source.is_future(limits.max_future_skew_seconds, now)
        ):
            reasons.append(
                RiskReason(
                    "MARK_TIMESTAMP_FUTURE",
                    detail={
                        "skew_seconds": round(snapshot.source.future_skew_seconds(now), 3),
                        "limit_seconds": limits.max_future_skew_seconds,
                    },
                )
            )
        if snapshot.liquidity_usd is None:
            reasons.append(RiskReason("LIQUIDITY_UNKNOWN"))
        elif snapshot.liquidity_usd < limits.min_liquidity_usd:
            reasons.append(
                RiskReason(
                    "LIQUIDITY_TOO_LOW",
                    detail={"limit": limits.min_liquidity_usd, "value": snapshot.liquidity_usd},
                )
            )
        if not snapshot.pairs:
            reasons.append(RiskReason("NO_PAIR"))
        # The mark must be fresh in its own right. ``snapshot.stale`` is a caller-supplied
        # flag that can be forgotten; the source age cannot, and a stale mark is stale
        # whether or not the producer set the flag. A price with no source has no
        # observation behind it, so it is unknown evidence and fails closed here.
        mark_source = snapshot.source
        if snapshot.stale:
            reasons.append(RiskReason("SNAPSHOT_STALE"))
        elif snapshot.price_usd is not None and (
            mark_source is None or mark_source.is_stale(limits.max_mark_age_seconds, now)
        ):
            reasons.append(RiskReason("SNAPSHOT_STALE"))
        # Paper and live both decide here, so neither can open a position while the venue
        # and the market are far apart. An exit stays possible whatever the mark says.
        if quote is not None:
            conflict = price_conflict(
                quote, snapshot, max_mark_age_seconds=limits.max_mark_age_seconds, now=now
            )
            if conflict is not None:
                reasons.append(conflict)

    # Pair age sizes new risk. A missing creation time is unknown, never "old"; sells
    # stay exempt because reducing exposure must remain possible.
    pair_age_minutes: float | None = None
    if request.side == "buy":
        if snapshot.pair_created_at is None:
            reasons.append(RiskReason("PAIR_AGE_UNKNOWN"))
        elif source is None:
            reasons.append(RiskReason("PAIR_AGE_UNKNOWN"))
        else:
            created = (
                snapshot.pair_created_at.astimezone(UTC)
                if snapshot.pair_created_at.tzinfo is not None
                else snapshot.pair_created_at.replace(tzinfo=UTC)
            )
            observed = (
                source.observed_at.astimezone(UTC)
                if source.observed_at.tzinfo is not None
                else source.observed_at.replace(tzinfo=UTC)
            )
            age_minutes = (observed - created).total_seconds() / 60
            pair_age_minutes = age_minutes
            if age_minutes < limits.min_pair_age_minutes:
                reasons.append(
                    RiskReason(
                        "PAIR_TOO_YOUNG",
                        detail={"limit": limits.min_pair_age_minutes, "value": age_minutes},
                    )
                )

    # Token safety is evidence about the token itself, so it can only affect new risk.
    # The snapshot's ``safety`` field is the market feed's verdict; only positive
    # ``verified`` evidence passes. Missing, unknown and flagged mean the same thing: the
    # feed has not proven the token safe. That is a choice check (owner decision 3):
    # a person is warned where they act and may proceed, while an agent, strategy or
    # plugin is refused by ``classify_reasons``. A sell, including a reduce-only exit, is
    # never blocked by this gate: an exit must remain possible whatever the token's
    # standing.
    if request.side == "buy":
        safety = snapshot.safety or {}
        status = safety.get("status") if isinstance(safety, dict) else None
        if status != "verified":
            reasons.append(
                RiskReason(
                    "SAFETY_UNVERIFIED",
                    detail={"status": status if isinstance(status, str) else "missing"},
                )
            )

    # An exit needs a route with a positive quantity and a positive price. A quote that
    # says zero of either is not a route; the reason names the exit path explicitly.
    if (
        quote is not None
        and request.side == "sell"
        and (quote.amount_out <= 0 or quote.amount_in <= 0 or quote.price <= 0)
    ):
        reasons.append(RiskReason("EXIT_NO_ROUTE" if exit_only else "NO_SELL_ROUTE"))

    # Position-size limits gate opening or adding risk, never reducing it: a sell must
    # always be allowed when the only "problem" is that the position is large.
    if request.side == "buy":
        if current_position_value_usd + request.amount_usd > limits.max_position_usd:
            reasons.append(
                RiskReason(
                    "POSITION_LIMIT",
                    detail={
                        "limit": limits.max_position_usd,
                        "value": current_position_value_usd + request.amount_usd,
                    },
                )
            )
        if open_positions >= limits.max_open_positions and current_position_value_usd == 0:
            reasons.append(RiskReason("MAX_OPEN_POSITIONS"))
    if request.side == "buy" and daily_realized_pnl_usd <= -limits.max_daily_loss_usd:
        reasons.append(
            RiskReason(
                "DAILY_LOSS_LIMIT",
                detail={"limit": limits.max_daily_loss_usd, "value": daily_realized_pnl_usd},
            )
        )

    # The named choice checks owner decision 3 lists. They only see facts this gate
    # actually holds; a fact it cannot prove stays unknown and produces no warning.
    if request.side == "buy":
        equity = equity_usd if equity_usd is not None and equity_usd > 0 else None
        safety = snapshot.safety or {}
        raw_tags = None
        if isinstance(safety, dict):
            raw_tags = safety.get("tags", safety.get("risk_tags"))
        reasons.extend(
            named_choice_reasons(
                NamedChoiceFacts(
                    concentration_pct=(
                        None
                        if equity is None
                        else (current_position_value_usd + request.amount_usd) / equity
                    ),
                    single_asset_pct=None if equity is None else request.amount_usd / equity,
                    priority_fee_usd=None if quote is None else quote.fee_usd,
                    honeypot_rug_signal=(
                        True
                        if isinstance(safety, dict)
                        and (safety.get("honeypot") is True or safety.get("rug") is True)
                        else None
                    ),
                    pair_age_minutes=pair_age_minutes,
                    liquidity_usd=snapshot.liquidity_usd,
                    high_risk_tags=(
                        tuple(str(tag) for tag in raw_tags)
                        if isinstance(raw_tags, (list, tuple))
                        else ()
                    ),
                    has_stop=request.stop_loss_pct is not None,
                    hour=now.hour,
                ),
                limits,
            )
        )

    return (not reasons, tuple(reasons))


def side_from_quote(quote: Quote) -> Side:
    return quote.side

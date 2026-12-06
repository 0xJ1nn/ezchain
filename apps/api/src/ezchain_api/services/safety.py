# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wire the token safety source into the new-pairs read model.

The source itself is :class:`ezchain_adapters.safety.TokenSafetyChecker`, the built-in
implementation of the ``data_source`` plugin slot (owner decision §4). This module owns the
parts that need the API's own objects: the sell simulation goes through the one
:class:`~ezchain_adapters.QuoteRouter` at the size a new position would use, and the pair
age and liquidity floors are the settings the discovery pass already applies.

Two rules are load-bearing:

* a source failure, a timeout or a row the budget could not reach returns ``unknown`` with
  a reason. It never returns a pass, and it never fails the feed;
* a row is tradeable only when *every* check is verified. The gate itself stays in
  :attr:`ezchain_api.services.discovery.SafetyEvidence.verified`, so no new path can
  promote a row.

The GoPlus public tier allows roughly 30 reads a minute, so one discovery request checks as
many rows as fit ``SAFETY_CHECK_BUDGET_SECONDS``; the rest are listed with
``SAFETY_CHECK_DEFERRED``. That is a bound on our own traffic, not evidence about a token.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from ezchain_adapters import AdapterError, NoRoute, QuoteRouter, get_chain
from ezchain_adapters.safety import (
    AGE_CHECK,
    LIQUIDITY_CHECK,
    REASON_UNKNOWN,
    SafetyCheckValue,
    SafetyReport,
    SellProbe,
    TokenSafetyChecker,
    combine,
)
from ezchain_core import MarketRow

from ..config import Settings
from .discovery import SafetyEvidence, token_key

#: How long one discovery read may spend proving safety. A page is a read, not a batch job:
#: a slow source must not hold the request open, and an unchecked row stays non-tradeable.
SAFETY_CHECK_BUDGET_SECONDS = 6.0

#: The row was listed but not checked inside the read's budget. A taxonomy code, because a
#: caller records it as the reason the row is not tradeable.
REASON_CHECK_DEFERRED = "SAFETY_CHECK_DEFERRED"
# Per-check diagnostics, lowercase: which evidence was missing, in the `provider_stale`
# style rather than a second code vocabulary.
DIAGNOSTIC_NOT_EXECUTABLE = "sell_simulation_not_executable"
DIAGNOSTIC_UNAVAILABLE = "sell_simulation_unavailable"
DIAGNOSTIC_NO_ROUTE = "sell_simulation_no_route"


def deferred_safety() -> SafetyEvidence:
    """Evidence for a row the read had no time to check. Unknown, with the reason."""
    return SafetyEvidence(status="unknown", reason=REASON_CHECK_DEFERRED)


def _sell_probe(quoted: bool | None, reason: str) -> SellProbe:
    return SellProbe(quoted=quoted, reason=reason)


async def _probe_sell(router: QuoteRouter | None, row: MarketRow, settings: Settings) -> SellProbe:
    """A sell quote at the size a new position would use, or the reason there is none.

    A paper mark is not a simulation: it has no route and no impact, so a chain without an
    executable ladder answers ``None`` rather than pretending the mark proved an exit.
    """
    meta = get_chain(row.chain)
    if router is None or meta is None or not meta.executable_quotes:
        return _sell_probe(None, DIAGNOSTIC_NOT_EXECUTABLE)
    try:
        quote = await router.quote(
            chain=row.chain,
            token_address=row.base_token,
            side="sell",
            amount_usd=settings.safety_probe_order_usd,
        )
    except NoRoute as exc:
        if exc.code == "NO_SELL_ROUTE":
            return _sell_probe(False, DIAGNOSTIC_NO_ROUTE)
        return _sell_probe(None, exc.code or DIAGNOSTIC_UNAVAILABLE)
    except AdapterError:
        return _sell_probe(None, DIAGNOSTIC_UNAVAILABLE)
    return _sell_probe(quote.amount_out > 0, DIAGNOSTIC_NO_ROUTE)


def _floor_checks(
    row: MarketRow,
    *,
    now: datetime,
    min_pair_age_seconds: int,
    min_liquidity_usd: Decimal,
) -> tuple[SafetyCheckValue, ...]:
    """The age and liquidity floors, restated as evidence rather than implied by a filter."""
    checks: list[SafetyCheckValue] = []
    if row.pair_created_at is None:
        checks.append(SafetyCheckValue(AGE_CHECK, "unknown", "PAIR_AGE_UNKNOWN", None))
    else:
        created = row.pair_created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        age = int(max(0.0, (now - created).total_seconds()))
        checks.append(
            SafetyCheckValue(
                AGE_CHECK,
                "verified" if age >= min_pair_age_seconds else "flagged",
                "pair_age_ok" if age >= min_pair_age_seconds else "pair_too_young",
                f"pair_age_seconds={age}",
            )
        )
    if row.liquidity_usd is None:
        checks.append(SafetyCheckValue(LIQUIDITY_CHECK, "unknown", "LIQUIDITY_UNKNOWN", None))
    else:
        checks.append(
            SafetyCheckValue(
                LIQUIDITY_CHECK,
                "verified" if row.liquidity_usd >= min_liquidity_usd else "flagged",
                "liquidity_ok" if row.liquidity_usd >= min_liquidity_usd else "liquidity_too_thin",
                f"liquidity_usd={row.liquidity_usd}",
            )
        )
    return tuple(checks)


def evidence_from_report(
    report: SafetyReport, extra: Sequence[SafetyCheckValue] = ()
) -> SafetyEvidence:
    """Map a source report plus the row's own checks onto the read model's evidence."""
    checks = (*report.checks, *extra)
    status, reason = combine(checks)
    return SafetyEvidence(
        status=status,
        reason=reason,
        checked_at=report.source.observed_at,
        checks=checks,
        source=report.source,
    )


async def evaluate_row(
    *,
    checker: TokenSafetyChecker,
    router: QuoteRouter | None,
    row: MarketRow,
    settings: Settings,
    now: datetime,
) -> SafetyEvidence:
    """The full evidence set for one row. A source failure is unknown, never a pass."""
    probe = await _probe_sell(router, row, settings)
    meta = get_chain(row.chain)
    if meta is None:
        return SafetyEvidence(
            status="unknown",
            reason=REASON_UNKNOWN,
            checked_at=None,
        )
    report = await checker.check(meta, row.base_token, sell_probe=probe)
    extra = _floor_checks(
        row,
        now=now,
        min_pair_age_seconds=settings.min_pair_age_minutes * 60,
        min_liquidity_usd=settings.min_liquidity_usd,
    )
    return evidence_from_report(report, extra)


async def check_page(
    rows: Sequence[MarketRow],
    *,
    checker: TokenSafetyChecker,
    router: QuoteRouter | None,
    settings: Settings,
    now: datetime,
) -> dict[str, SafetyEvidence]:
    """Check the page rows in order until the read's safety budget runs out.

    A row that does not fit keeps no entry, and the caller reports it deferred. Checking in
    order keeps the page stable: the row rendered first is the first one checked.
    """
    deadline = time.monotonic() + SAFETY_CHECK_BUDGET_SECONDS
    evidence: dict[str, SafetyEvidence] = {}
    for row in rows:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            evidence[token_key(row)] = await asyncio.wait_for(
                evaluate_row(
                    checker=checker,
                    router=router,
                    row=row,
                    settings=settings,
                    now=now,
                ),
                timeout=remaining,
            )
        except Exception:  # a check failure is unknown, never a pass
            evidence[token_key(row)] = SafetyEvidence(status="unknown", reason=REASON_UNKNOWN)
    return evidence


__all__ = [
    "REASON_CHECK_DEFERRED",
    "SAFETY_CHECK_BUDGET_SECONDS",
    "check_page",
    "deferred_safety",
    "evaluate_row",
    "evidence_from_report",
]

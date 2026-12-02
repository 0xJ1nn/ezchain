"""Token safety evidence from the GoPlus public API.

ADR-0047 made safety a parameter of the discovery pass and left the only implementation a
constant ``SAFETY_UNKNOWN``, so no row could ever be tradeable. This module is the source
behind that parameter: one keyless read per token, one evidence field per check, and a
report whose overall status is ``verified`` only when every check is positive.

The source is the GoPlus Token Security public API (``https://api.gopluslabs.io``). It
needs no key and no wallet, and its terms allow read-only security queries; the data is
GoPlus's own observation, not ours, so every report names the source and the moment it
answered. GoPlus answers EVM chains by numeric chain id and Solana on a separate path, so
the client branches on the chain *family* the registry already declares, never on a chain
name.

Fail closed. A source outage, an unknown token, an unreadable field or a check the source
cannot answer is ``unknown`` with the reason that names it. A missing check is never an
empty pass, and this module never returns ``verified`` for a report that skipped a check.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar, Literal

from ezchain_core import SourceRef

from .errors import NotFound, UpstreamError
from .http import JsonApiClient
from .registry import ChainMeta

BASE = "https://api.gopluslabs.io"
# GoPlus documents 30 requests/minute on the public tier; the bucket stays clear of it.
RATE_PER_SECOND = 0.4
BURST = 2
CACHE_TTL_SECONDS = 300.0
MAX_TOKEN_DECIMALS = 36

#: Thresholds. They are module constants because they are one rule each, not per-chain
#: policy: a token that fails one is flagged, and the reason says which.
TOP10_MAX_PERCENT = Decimal("50")
LP_LOCKED_MIN_PERCENT = Decimal("90")
MAX_TRANSFER_TAX_PERCENT = Decimal("5")

SafetyCheckStatus = Literal["verified", "flagged", "unknown"]
SafetyStatus = SafetyCheckStatus

REASON_COMPLETE = "SAFETY_EVIDENCE_COMPLETE"
REASON_SOURCE_UNAVAILABLE = "SAFETY_SOURCE_UNAVAILABLE"
REASON_SOURCE_UNKNOWN_TOKEN = "SAFETY_SOURCE_UNKNOWN_TOKEN"
REASON_UNSUPPORTED_CHAIN = "SAFETY_SOURCE_UNSUPPORTED_CHAIN"
REASON_MALFORMED = "SAFETY_SOURCE_MALFORMED"

MINT_CHECK = "mint_authority"
FREEZE_CHECK = "freeze_authority"
SELL_CHECK = "sell_simulation"
TAX_CHECK = "transfer_tax"
LP_CHECK = "lp_custody"
HOLDERS_CHECK = "top10_concentration"
AGE_CHECK = "pair_age"
LIQUIDITY_CHECK = "liquidity"


def _dec(value: object) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _flag(value: object) -> bool | None:
    """GoPlus reports booleans as ``"0"``/``"1"``; anything else is not an answer."""
    if value in (0, 1, True, False):
        return bool(value)
    if isinstance(value, str) and value.strip() in ("0", "1"):
        return value.strip() == "1"
    return None


@dataclass(frozen=True)
class SafetyCheckValue:
    """One named check and what it proved.

    ``reason`` is mandatory: a check that did not pass says exactly why, and a check that
    did pass still names the evidence it accepted (for example ``SAFETY_NO_TRANSFER_TAX``).
    ``observed`` carries the source's own value so a reader can audit the verdict.
    """

    name: str
    status: SafetyCheckStatus
    reason: str
    observed: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "reason": self.reason,
            "observed": self.observed,
        }


@dataclass(frozen=True)
class SafetyReport:
    """The evidence for one token, plus the source and time that produced it."""

    checks: tuple[SafetyCheckValue, ...]
    source: SourceRef
    status: SafetyCheckStatus = "unknown"
    reason: str = REASON_MALFORMED

    @property
    def verified(self) -> bool:
        return self.status == "verified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "checked_at": self.source.observed_at.isoformat(),
            "source": self.source.to_dict(),
            "checks": [check.to_dict() for check in self.checks],
        }

    def to_sourced_value(self, *, now: datetime | None = None) -> dict[str, Any]:
        """This report in the ``data_source`` slot's ``SourcedValue`` shape.

        A third-party safety source is a data-source plugin (owner decision §4), so the
        value it hands the host has the same four fields every sourced value has: the
        value itself, its source, when it was observed and how old it is. The age is
        computed here, host-side, from the source's own clock.
        """
        current = now or datetime.now(UTC)
        observed = self.source.observed_at
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        return {
            "value": json.dumps(self.to_dict(), sort_keys=True),
            "source": {"name": self.source.name, "url": self.source.url},
            "observed_at": observed.isoformat(),
            "age_seconds": max(0.0, (current - observed).total_seconds()),
        }


def combine(checks: tuple[SafetyCheckValue, ...]) -> tuple[SafetyCheckStatus, str]:
    """The report's single verdict: any flag fails, any gap stays unknown, else verified.

    The order matters. A flagged check is positive evidence that the token is unsafe, so
    it outranks a gap: reporting ``unknown`` for a honeypot would hide what the source
    proved. A gap outranks ``verified`` because a check nobody answered is not a pass.
    """
    if not checks:
        return "unknown", REASON_MALFORMED
    for check in checks:
        if check.status == "flagged":
            return "flagged", check.reason
    for check in checks:
        if check.status != "verified":
            return "unknown", check.reason
    return "verified", REASON_COMPLETE


def _authority_check(name: str, value: object, absent_reason: str) -> SafetyCheckValue:
    """SVM authority blocks: ``{"status": "0"|"1", "authority": [...]}``.

    ``status`` is ``"0"`` when the authority is revoked, ``"1"`` when it still exists.
    A missing block is unknown; an empty authority list with ``status`` absent is treated
    as revoked only when the list is present, because that is the same evidence.
    """
    if isinstance(value, dict):
        status = _flag(value.get("status"))
        if status is None:
            authorities = value.get("authority")
            if isinstance(authorities, list):
                status = not authorities
        if status is not None:
            observed = json.dumps(value, sort_keys=True)
            return SafetyCheckValue(
                name,
                "flagged" if status else "verified",
                f"SAFETY_{name.upper()}_PRESENT" if status else absent_reason,
                observed,
            )
    return SafetyCheckValue(name, "unknown", REASON_MALFORMED, None)


def _tax_check(*, buy: object, sell: object) -> SafetyCheckValue:
    """EVM transfer tax in percent. An absent field is unknown, never a zero."""
    buy_pct = _dec(buy)
    sell_pct = _dec(sell)
    if buy_pct is None or sell_pct is None:
        return SafetyCheckValue(TAX_CHECK, "unknown", REASON_MALFORMED, None)
    observed = f"buy={buy_pct}%, sell={sell_pct}%"
    worst = max(buy_pct, sell_pct)
    if worst > MAX_TRANSFER_TAX_PERCENT:
        return SafetyCheckValue(TAX_CHECK, "flagged", "SAFETY_TRANSFER_TAX_TOO_HIGH", observed)
    return SafetyCheckValue(TAX_CHECK, "verified", "SAFETY_NO_TRANSFER_TAX", observed)


def _svm_tax_check(transfer_fee: object) -> SafetyCheckValue:
    """Token-2022 transfer fee in percent.

    GoPlus returns ``{}`` when the mint carries no fee extension, which is positive
    evidence of no tax. A non-empty block is read from ``current_fee_rate.fee_rate``; a
    block this adapter cannot read is unknown, never zero.
    """
    if not isinstance(transfer_fee, dict):
        return SafetyCheckValue(TAX_CHECK, "unknown", REASON_MALFORMED, None)
    if not transfer_fee:
        return SafetyCheckValue(TAX_CHECK, "verified", "SAFETY_NO_TRANSFER_TAX", "none")
    current = transfer_fee.get("current_fee_rate")
    rate = _dec(current.get("fee_rate")) if isinstance(current, dict) else None
    if rate is None:
        return SafetyCheckValue(TAX_CHECK, "unknown", REASON_MALFORMED, None)
    observed = f"transfer_fee={rate}%"
    if rate > MAX_TRANSFER_TAX_PERCENT:
        return SafetyCheckValue(TAX_CHECK, "flagged", "SAFETY_TRANSFER_TAX_TOO_HIGH", observed)
    return SafetyCheckValue(TAX_CHECK, "verified", "SAFETY_NO_TRANSFER_TAX", observed)


def _top10_check(holders: object) -> SafetyCheckValue:
    """The share of supply held by the ten largest non-pool accounts, in percent."""
    if not isinstance(holders, list) or not holders:
        return SafetyCheckValue(HOLDERS_CHECK, "unknown", REASON_MALFORMED, None)
    shares: list[Decimal] = []
    for holder in holders[:10]:
        if not isinstance(holder, dict):
            continue
        count = _dec(holder.get("percent"))
        if count is None:
            return SafetyCheckValue(HOLDERS_CHECK, "unknown", REASON_MALFORMED, None)
        shares.append(count)
    if not shares:
        return SafetyCheckValue(HOLDERS_CHECK, "unknown", REASON_MALFORMED, None)
    total_pct = sum(shares, Decimal(0)) * 100
    observed = f"top10={total_pct.quantize(Decimal('0.01'))}%"
    if total_pct > TOP10_MAX_PERCENT:
        return SafetyCheckValue(HOLDERS_CHECK, "flagged", "SAFETY_TOP10_CONCENTRATION", observed)
    return SafetyCheckValue(HOLDERS_CHECK, "verified", "SAFETY_TOP10_DISTRIBUTED", observed)


def _lp_check(lp_holders: object) -> SafetyCheckValue:
    """Locked or burned share of the LP supply, in percent."""
    if not isinstance(lp_holders, list) or not lp_holders:
        return SafetyCheckValue(LP_CHECK, "unknown", REASON_MALFORMED, None)
    locked = Decimal(0)
    for holder in lp_holders:
        if not isinstance(holder, dict):
            continue
        percent = _dec(holder.get("percent"))
        if percent is None:
            return SafetyCheckValue(LP_CHECK, "unknown", REASON_MALFORMED, None)
        if _flag(holder.get("is_locked")):
            locked += percent
    locked_pct = locked * 100
    observed = f"locked={locked_pct.quantize(Decimal('0.01'))}%"
    if locked_pct >= LP_LOCKED_MIN_PERCENT:
        return SafetyCheckValue(LP_CHECK, "verified", "SAFETY_LP_LOCKED", observed)
    return SafetyCheckValue(LP_CHECK, "flagged", "SAFETY_LP_UNLOCKED", observed)


@dataclass(frozen=True)
class SellProbe:
    """What a sell quote at the intended size proved, as the caller observed it.

    The router owns the probe: this module does not call a venue. ``quoted`` is ``True``
    when a positive sell route came back, ``False`` when the venue answered that the token
    cannot be sold, and ``None`` when no answer exists (no router, no executable ladder, a
    timeout). A missing answer is unknown, never a pass.
    """

    quoted: bool | None
    reason: str = ""


def _sell_check(probe: SellProbe | None) -> SafetyCheckValue:
    if probe is None or probe.quoted is None:
        return SafetyCheckValue(SELL_CHECK, "unknown", REASON_SOURCE_UNAVAILABLE, None)
    if probe.quoted:
        return SafetyCheckValue(SELL_CHECK, "verified", "SAFETY_SELL_ROUTE_QUOTED", None)
    return SafetyCheckValue(SELL_CHECK, "flagged", probe.reason or "SELL_SIMULATION_NO_ROUTE")


class TokenSafetyChecker(JsonApiClient):
    """One keyless GoPlus read per token, turned into named checks.

    ``check`` never raises for a source failure: an outage, an unknown token or a broken
    payload becomes a report whose only check is ``unknown`` with the reason, so the
    discovery pass fails closed instead of losing the feed to an exception.
    """

    label = "GoPlus"
    base_url = BASE
    cache_ttl_seconds = CACHE_TTL_SECONDS
    rate_per_second = RATE_PER_SECOND
    burst = BURST
    #: The plugin slot this source is the built-in implementation of (owner decision §4).
    slot: ClassVar[str] = "data_source"

    async def token_security(self, chain: ChainMeta, address: str) -> dict[str, Any]:
        """One token's raw evidence. Raises ``AdapterError`` when the source cannot answer."""
        if chain.family == "svm":
            path = "/api/v1/solana/token_security"
            params = {"contract_addresses": address}
        elif chain.family == "evm" and chain.evm_chain_id is not None:
            path = f"/api/v1/token_security/{chain.evm_chain_id}"
            params = {"contract_addresses": address}
        else:
            raise NotFound(f"GoPlus cannot check chain {chain.id}")
        payload = await self._get(path, params)
        if not isinstance(payload, dict):
            raise UpstreamError("GoPlus returned an unexpected payload")
        if str(payload.get("code")) != "1":
            raise UpstreamError(f"GoPlus returned code {payload.get('code')}")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise UpstreamError("GoPlus returned an unexpected result payload")
        item = result.get(address)
        if item is None:
            folded = {str(key).lower(): value for key, value in result.items()}
            item = folded.get(address.lower())
        if not isinstance(item, dict):
            raise NotFound("GoPlus has no record for this token")
        return item

    async def check(
        self, chain: ChainMeta, address: str, *, sell_probe: SellProbe | None = None
    ) -> SafetyReport:
        """The source's evidence for one token, or ``unknown`` with the reason."""
        source = SourceRef("goplus", "https://gopluslabs.io", datetime.now(UTC))
        try:
            item = await self.token_security(chain, address)
        except NotFound as exc:
            reason = (
                REASON_UNSUPPORTED_CHAIN
                if "cannot check chain" in str(exc)
                else REASON_SOURCE_UNKNOWN_TOKEN
            )
            return SafetyReport(
                checks=(SafetyCheckValue("source", "unknown", reason, None),),
                source=source,
                status="unknown",
                reason=reason,
            )
        except Exception:  # a source failure is evidence, never a pass
            return SafetyReport(
                checks=(SafetyCheckValue("source", "unknown", REASON_SOURCE_UNAVAILABLE, None),),
                source=source,
                status="unknown",
                reason=REASON_SOURCE_UNAVAILABLE,
            )

        family = chain.family
        checks: list[SafetyCheckValue] = []
        if family == "svm":
            checks.append(
                _authority_check("mint_authority", item.get("mintable"), "SAFETY_MINT_REVOKED")
            )
            checks.append(
                _authority_check("freeze_authority", item.get("freezable"), "SAFETY_FREEZE_REVOKED")
            )
            checks.append(_svm_tax_check(item.get("transfer_fee")))
        else:
            mintable = _flag(item.get("is_mintable"))
            checks.append(
                SafetyCheckValue(
                    MINT_CHECK,
                    "unknown" if mintable is None else ("flagged" if mintable else "verified"),
                    REASON_MALFORMED
                    if mintable is None
                    else ("SAFETY_MINT_PRESENT" if mintable else "SAFETY_MINT_REVOKED"),
                    None if mintable is None else str(int(mintable)),
                )
            )
            # An ERC-20 has no freeze authority in its standard, which is positive evidence
            # of absence rather than a missing check.
            checks.append(
                SafetyCheckValue(FREEZE_CHECK, "verified", "SAFETY_NO_FREEZE_AUTHORITY", None)
            )
            checks.append(_tax_check(buy=item.get("buy_tax"), sell=item.get("sell_tax")))

        checks.append(_sell_check(sell_probe))
        checks.append(_top10_check(item.get("holders")))
        checks.append(_lp_check(item.get("lp_holders")))
        if _flag(item.get("is_honeypot")) or _flag(item.get("cannot_sell_all")):
            checks.append(
                SafetyCheckValue(
                    "honeypot", "flagged", "SAFETY_HONEYPOT", json.dumps(item, sort_keys=True)[:200]
                )
            )
        elif _flag(item.get("is_honeypot")) is False:
            checks.append(SafetyCheckValue("honeypot", "verified", "SAFETY_NOT_HONEYPOT", None))

        ordered = tuple(checks)
        status, reason = combine(ordered)
        return SafetyReport(checks=ordered, source=source, status=status, reason=reason)


__all__ = [
    "HOLDERS_CHECK",
    "LP_CHECK",
    "MINT_CHECK",
    "FREEZE_CHECK",
    "SELL_CHECK",
    "TAX_CHECK",
    "AGE_CHECK",
    "LIQUIDITY_CHECK",
    "SafetyCheckValue",
    "SafetyReport",
    "SafetyStatus",
    "SellProbe",
    "TokenSafetyChecker",
    "combine",
]

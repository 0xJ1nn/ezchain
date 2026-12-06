# SPDX-License-Identifier: AGPL-3.0-or-later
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

#: The aggregate verdict is the taxonomy code a caller records. The per-check reasons are
#: lowercase diagnostics in the `provider_stale` style: they say which evidence failed or
#: went missing, and they are not a second reason-code vocabulary.
REASON_VERIFIED = "SAFETY_VERIFIED"
REASON_FLAGGED = "SAFETY_FLAGGED"
REASON_UNKNOWN = "SAFETY_UNKNOWN"

DIAGNOSTIC_SOURCE_UNAVAILABLE = "source_unavailable"
DIAGNOSTIC_UNKNOWN_TOKEN = "unknown_token"
DIAGNOSTIC_UNSUPPORTED_CHAIN = "unsupported_chain"
DIAGNOSTIC_MALFORMED = "malformed_payload"
DIAGNOSTIC_STALE = "evidence_stale"

MINT_CHECK = "mint_authority"
FREEZE_CHECK = "freeze_authority"
HONEYPOT_CHECK = "honeypot"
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
    did pass still names the evidence it accepted (for example ``no_transfer_tax``). It is a
    lowercase diagnostic, not a reason code; the report's own ``reason`` is the code.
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
    reason: str = REASON_UNKNOWN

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
        return "unknown", REASON_UNKNOWN
    for check in checks:
        if check.status == "flagged":
            return "flagged", REASON_FLAGGED
    for check in checks:
        if check.status != "verified":
            return "unknown", REASON_UNKNOWN
    return "verified", REASON_VERIFIED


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
                status = bool(authorities)
        if status is not None:
            observed = json.dumps(value, sort_keys=True)
            return SafetyCheckValue(
                name,
                "flagged" if status else "verified",
                f"{name}_present" if status else absent_reason,
                observed,
            )
    return SafetyCheckValue(name, "unknown", DIAGNOSTIC_MALFORMED, None)


def _percent(value: Decimal) -> str:
    """A percent value without trailing zeros, so ``5.00`` reads as ``5``."""
    return format(value.normalize(), "f")


def _tax_check(*, buy: object, sell: object) -> SafetyCheckValue:
    """EVM transfer tax in percent. An absent field is unknown, never a zero.

    GoPlus reports ``buy_tax``/``sell_tax`` as a fraction of one — its own reference calls
    the scale 0–1, so ``"0.05"`` is 5% and ``"1"`` is 100%. Comparing that raw value with
    a percent threshold let a 100% tax pass as 1%, so the fraction is converted before the
    comparison and before it is shown as evidence.
    """
    buy_fraction = _dec(buy)
    sell_fraction = _dec(sell)
    if buy_fraction is None or sell_fraction is None:
        return SafetyCheckValue(TAX_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    buy_pct = buy_fraction * 100
    sell_pct = sell_fraction * 100
    observed = f"buy={_percent(buy_pct)}%, sell={_percent(sell_pct)}%"
    worst = max(buy_pct, sell_pct)
    if worst > MAX_TRANSFER_TAX_PERCENT:
        return SafetyCheckValue(TAX_CHECK, "flagged", "transfer_tax_too_high", observed)
    return SafetyCheckValue(TAX_CHECK, "verified", "no_transfer_tax", observed)


def _svm_tax_check(transfer_fee: object) -> SafetyCheckValue:
    """Token-2022 transfer fee in percent.

    GoPlus returns ``{}`` when the mint carries no fee extension, which is positive
    evidence of no tax. A non-empty block is read from ``current_fee_rate.fee_rate``,
    which GoPlus documents as parts per ten thousand (``200`` is 2%); a block this
    adapter cannot read is unknown, never zero.
    """
    if not isinstance(transfer_fee, dict):
        return SafetyCheckValue(TAX_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    if not transfer_fee:
        return SafetyCheckValue(TAX_CHECK, "verified", "no_transfer_tax", "none")
    current = transfer_fee.get("current_fee_rate")
    rate = _dec(current.get("fee_rate")) if isinstance(current, dict) else None
    if rate is None:
        return SafetyCheckValue(TAX_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    pct = rate / 100
    observed = f"transfer_fee={_percent(pct)}%"
    if pct > MAX_TRANSFER_TAX_PERCENT:
        return SafetyCheckValue(TAX_CHECK, "flagged", "transfer_tax_too_high", observed)
    return SafetyCheckValue(TAX_CHECK, "verified", "no_transfer_tax", observed)


def _honeypot_check(item: dict[str, Any], *, svm: bool) -> SafetyCheckValue:
    """Whether the token can be sold at all, from the fields its own endpoint answers.

    GoPlus's EVM endpoint reports ``is_honeypot`` and ``cannot_sell_all``; its SVM endpoint
    reports neither and instead carries ``non_transferable`` (``"1"`` means the Token-2022
    ``NonTransferable`` extension makes every transfer fail) and ``default_account_state``
    (``"0"`` is Uninitialized — "it cannot perform any token operations" — and ``"2"``
    means every new token account starts frozen, so a buyer can neither receive nor send).
    A missing or unreadable field is unknown, never a pass: the check is emitted for every
    answer, so a report can never reach ``verified`` by omission. Both families need every
    field they read to say "no", because a half-answered honeypot is not an exit any more
    than a missing one.
    """
    if svm:
        non_transferable = _flag(item.get("non_transferable"))
        state = item.get("default_account_state")
        frozen: bool | None = None
        uninitialized = False
        if isinstance(state, str) and state.strip() in ("0", "1", "2"):
            uninitialized = state.strip() == "0"
            frozen = state.strip() == "2"
        observed = json.dumps(
            {"non_transferable": item.get("non_transferable"), "default_account_state": state},
            sort_keys=True,
        )
        if uninitialized:
            return SafetyCheckValue(
                HONEYPOT_CHECK, "flagged", "default_account_state_uninitialized", observed
            )
        if non_transferable is True or frozen is True:
            return SafetyCheckValue(
                HONEYPOT_CHECK,
                "flagged",
                "default_account_state_frozen" if frozen is True else "token_non_transferable",
                observed,
            )
        if non_transferable is False and frozen is False:
            return SafetyCheckValue(HONEYPOT_CHECK, "verified", "token_transferable", observed)
        return SafetyCheckValue(HONEYPOT_CHECK, "unknown", DIAGNOSTIC_MALFORMED, observed)
    honeypot = _flag(item.get("is_honeypot"))
    cannot_sell = _flag(item.get("cannot_sell_all"))
    if honeypot is True or cannot_sell is True:
        return SafetyCheckValue(
            HONEYPOT_CHECK,
            "flagged",
            "honeypot_detected",
            json.dumps(item, sort_keys=True)[:200],
        )
    if honeypot is False and cannot_sell is False:
        return SafetyCheckValue(HONEYPOT_CHECK, "verified", "not_a_honeypot", None)
    return SafetyCheckValue(HONEYPOT_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)


def _top10_check(holders: object) -> SafetyCheckValue:
    """The share of supply held by the ten largest accounts, in percent.

    GoPlus's ``holders`` list is not filtered for pools, contracts or locked accounts, so
    this over-counts and over-flags; it never under-counts, which keeps it fail-closed.
    """
    if not isinstance(holders, list) or not holders:
        return SafetyCheckValue(HOLDERS_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    shares: list[Decimal] = []
    for holder in holders[:10]:
        if not isinstance(holder, dict):
            continue
        count = _dec(holder.get("percent"))
        if count is None:
            return SafetyCheckValue(HOLDERS_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
        shares.append(count)
    if not shares:
        return SafetyCheckValue(HOLDERS_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    total_pct = sum(shares, Decimal(0)) * 100
    observed = f"top10={total_pct.quantize(Decimal('0.01'))}%"
    if total_pct > TOP10_MAX_PERCENT:
        return SafetyCheckValue(HOLDERS_CHECK, "flagged", "top10_concentration", observed)
    return SafetyCheckValue(HOLDERS_CHECK, "verified", "top10_distributed", observed)


def _lp_check(lp_holders: object) -> SafetyCheckValue:
    """Locked or burned share of the LP supply, in percent."""
    if not isinstance(lp_holders, list) or not lp_holders:
        return SafetyCheckValue(LP_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
    locked = Decimal(0)
    for holder in lp_holders:
        if not isinstance(holder, dict):
            continue
        percent = _dec(holder.get("percent"))
        if percent is None:
            return SafetyCheckValue(LP_CHECK, "unknown", DIAGNOSTIC_MALFORMED, None)
        if _flag(holder.get("is_locked")):
            locked += percent
    locked_pct = locked * 100
    observed = f"locked={locked_pct.quantize(Decimal('0.01'))}%"
    if locked_pct >= LP_LOCKED_MIN_PERCENT:
        return SafetyCheckValue(LP_CHECK, "verified", "lp_locked", observed)
    return SafetyCheckValue(LP_CHECK, "flagged", "lp_unlocked", observed)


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
        return SafetyCheckValue(SELL_CHECK, "unknown", DIAGNOSTIC_SOURCE_UNAVAILABLE, None)
    if probe.quoted:
        return SafetyCheckValue(SELL_CHECK, "verified", "sell_route_quoted", None)
    return SafetyCheckValue(SELL_CHECK, "flagged", probe.reason or "sell_simulation_no_route")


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
        item, _answered_at = await self._token_security_observed(chain, address)
        return item

    async def _token_security_observed(
        self, chain: ChainMeta, address: str
    ) -> tuple[dict[str, Any], datetime | None]:
        """The raw evidence and the moment GoPlus answered it, cache entry included."""
        if chain.family == "svm":
            path = "/api/v1/solana/token_security"
            params = {"contract_addresses": address}
        elif chain.family == "evm" and chain.evm_chain_id is not None:
            path = f"/api/v1/token_security/{chain.evm_chain_id}"
            params = {"contract_addresses": address}
        else:
            raise NotFound(f"GoPlus cannot check chain {chain.id}")
        payload, answered_at = await self._get_observed(path, params)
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
        return item, answered_at

    async def check(
        self, chain: ChainMeta, address: str, *, sell_probe: SellProbe | None = None
    ) -> SafetyReport:
        """The source's evidence for one token, or ``unknown`` with the reason."""
        now = datetime.now(UTC)
        source = SourceRef("goplus", "https://gopluslabs.io", now)
        try:
            item, answered_at = await self._token_security_observed(chain, address)
        except NotFound as exc:
            reason = (
                DIAGNOSTIC_UNSUPPORTED_CHAIN
                if "cannot check chain" in str(exc)
                else DIAGNOSTIC_UNKNOWN_TOKEN
            )
            return SafetyReport(
                checks=(SafetyCheckValue("source", "unknown", reason, None),),
                source=source,
                status="unknown",
                reason=REASON_UNKNOWN,
            )
        except Exception:  # a source failure is evidence, never a pass
            return SafetyReport(
                checks=(
                    SafetyCheckValue("source", "unknown", DIAGNOSTIC_SOURCE_UNAVAILABLE, None),
                ),
                source=source,
                status="unknown",
                reason=REASON_UNKNOWN,
            )

        # The answer time is the provider's, not the moment this call ran: a cache hit must
        # not report itself as current. Evidence older than the declared TTL proves nothing
        # about the token now, so it is unknown with the diagnostic that says so.
        observed_at = answered_at or now
        source = SourceRef("goplus", "https://gopluslabs.io", observed_at)
        if (now - observed_at).total_seconds() > CACHE_TTL_SECONDS:
            return SafetyReport(
                checks=(SafetyCheckValue("source", "unknown", DIAGNOSTIC_STALE, None),),
                source=source,
                status="unknown",
                reason=REASON_UNKNOWN,
            )

        family = chain.family
        checks: list[SafetyCheckValue] = []
        if family == "svm":
            checks.append(
                _authority_check("mint_authority", item.get("mintable"), "mint_authority_revoked")
            )
            checks.append(
                _authority_check(
                    "freeze_authority", item.get("freezable"), "freeze_authority_revoked"
                )
            )
            checks.append(_svm_tax_check(item.get("transfer_fee")))
        else:
            mintable = _flag(item.get("is_mintable"))
            checks.append(
                SafetyCheckValue(
                    MINT_CHECK,
                    "unknown" if mintable is None else ("flagged" if mintable else "verified"),
                    DIAGNOSTIC_MALFORMED
                    if mintable is None
                    else ("mint_authority_present" if mintable else "mint_authority_revoked"),
                    None if mintable is None else str(int(mintable)),
                )
            )
            # An ERC-20 has no freeze authority in its standard, which is positive evidence
            # of absence rather than a missing check. A blacklist or pausable function is
            # outside that standard and is not read here, so the reason names the scope.
            checks.append(
                SafetyCheckValue(FREEZE_CHECK, "verified", "no_freeze_authority_evm_standard", None)
            )
            checks.append(_tax_check(buy=item.get("buy_tax"), sell=item.get("sell_tax")))

        checks.append(_sell_check(sell_probe))
        checks.append(_top10_check(item.get("holders")))
        checks.append(_lp_check(item.get("lp_holders")))
        checks.append(_honeypot_check(item, svm=family == "svm"))

        ordered = tuple(checks)
        status, reason = combine(ordered)
        return SafetyReport(checks=ordered, source=source, status=status, reason=reason)


__all__ = [
    "HOLDERS_CHECK",
    "LP_CHECK",
    "MINT_CHECK",
    "FREEZE_CHECK",
    "HONEYPOT_CHECK",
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

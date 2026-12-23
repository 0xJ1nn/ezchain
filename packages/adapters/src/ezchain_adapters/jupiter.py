# SPDX-License-Identifier: AGPL-3.0-or-later
"""Jupiter Lite quote adapter (Solana). No key, no signing, no swap transaction."""

from __future__ import annotations

import time
from collections import OrderedDict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

import httpx

from ezchain_core import (
    DEFAULT_SLIPPAGE_BPS,
    Quote,
    QuoteKind,
    SourceRef,
    exact_product,
    quantize_money,
)

from .cache import BoundedTTLCache
from .errors import NotFound, UpstreamError
from .http import DEFAULT_TIMEOUT_SECONDS, ApiKeyProvider, Clock, Sleeper
from .provider_budget import ProviderBudgetManager
from .quotes import HttpQuoteProvider, QuoteRequest
from .ratelimit import TokenBucket, default_sleep
from .venue import SwapBuild, SwapSimulation

LITE_BASE = "https://lite-api.jup.ag"
KEYED_BASE = "https://api.jup.ag"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL_MINT = "So11111111111111111111111111111111111111112"
CACHE_TTL_SECONDS = 5.0
DECIMALS_CACHE_MAX_ENTRIES = 512
MAX_TOKEN_DECIMALS = 18

USDC_DECIMALS = 6
SOL_DECIMALS = 9

LAMPORTS_PER_SOL = 1_000_000_000
#: Rent-exempt minimum of a 165-byte SPL token account: what a swap deposits when it
#: creates the output token's associated account.
ATA_RENT_LAMPORTS = 2_039_280


def _dec(value: object) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _int_field(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool):
        raise UpstreamError("Jupiter returned a malformed quote payload")
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        raise UpstreamError("Jupiter returned a malformed quote payload") from None
    if parsed < 0:
        raise UpstreamError("Jupiter returned a malformed quote payload")
    return parsed


def _simulation_error(value: object) -> str | None:
    """Flatten Jupiter's simulation verdict into one recorded detail string.

    The verdict's own ``errorCode`` is provider text, not a platform reason: the lifecycle
    maps any failure to the taxonomy's ``SIMULATION_FAILED`` and keeps this detail for the
    operator.
    """
    if isinstance(value, dict):
        code = value.get("errorCode")
        message = value.get("error")
        parts = [str(part) for part in (code, message) if part]
        return " — ".join(parts) if parts else "simulation failed"
    if isinstance(value, str) and value.strip():
        return value
    return None


def _route_labels(payload: dict[str, Any]) -> list[str]:
    plan = payload.get("routePlan")
    if not isinstance(plan, list):
        return []
    labels: list[str] = []
    for step in plan:
        if not isinstance(step, dict):
            continue
        info = step.get("swapInfo")
        if not isinstance(info, dict):
            continue
        label = info.get("label")
        if isinstance(label, str) and label and label not in labels:
            labels.append(label)
    return labels


def _optional_int(payload: dict[str, Any], key: str) -> int | None:
    """A non-negative integer field, or unknown when it is absent or malformed."""
    value = payload.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _ata_rent_lamports(payload: dict[str, Any]) -> int | None:
    """The ATA rent this build pays, when it reports creating the account.

    Jupiter measures ``createAtaTimeTaken`` only when the built transaction creates the
    output token's associated account, and that account's rent-exempt deposit is a fixed
    Solana constant. An absent measurement is unknown, not a free build.
    """
    return ATA_RENT_LAMPORTS if payload.get("createAtaTimeTaken") is not None else None


def _sol_usd(quote: Quote) -> Decimal | None:
    """The SOL price the venue's own quote implies, when one leg is SOL.

    ``swapUsdValue`` is Jupiter's USD value of this swap, so dividing it by the SOL leg's
    size prices SOL without a second data source. A pair with no SOL leg cannot price
    lamports, and unknown is never zero.
    """
    raw = quote.raw if isinstance(quote.raw, dict) else {}
    usd = _dec(raw.get("swapUsdValue"))
    if usd is None or usd <= 0:
        return None
    if quote.token_in == SOL_MINT:
        sol_amount = quote.amount_in
    elif quote.token_out == SOL_MINT:
        sol_amount = quote.amount_out
    else:
        return None
    if sol_amount <= 0:
        return None
    return usd / sol_amount


def _network_fee_usd(
    quote: Quote, *, rent_lamports: int | None, priority_fee_lamports: int | None
) -> Decimal | None:
    """Rent plus the priority fee, priced in USD; unknown when any part is.

    Adding a known charge to an unknown one would claim the unknown as zero, so the whole
    network cost stays unknown until every lamport and the SOL price are known.
    """
    price = _sol_usd(quote)
    if price is None or rent_lamports is None or priority_fee_lamports is None:
        return None
    lamports = Decimal(rent_lamports + priority_fee_lamports)
    return quantize_money(exact_product(lamports, price).scaleb(-9), field="network_fee_usd")


class JupiterClient(HttpQuoteProvider):
    label = "Jupiter"
    kind: ClassVar[QuoteKind] = "jupiter"
    base_url = LITE_BASE
    keyed_base_url = KEYED_BASE
    cache_ttl_seconds = CACHE_TTL_SECONDS
    rate_per_second = 2.0
    burst = 4
    not_found_statuses = frozenset({400})
    CHAINS = frozenset({"solana"})

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        limiter: TokenBucket | None = None,
        cache: BoundedTTLCache | None = None,
        clock: Clock = time.monotonic,
        sleep: Sleeper = default_sleep,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        budget: ProviderBudgetManager | None = None,
        api_key_provider: ApiKeyProvider | None = None,
    ) -> None:
        super().__init__(
            client,
            limiter=limiter,
            cache=cache,
            clock=clock,
            sleep=sleep,
            timeout=timeout,
            budget=budget,
            api_key_provider=api_key_provider,
        )
        # Jupiter resolves its own mints; this table is unrelated to the shared resolver.
        self._mint_decimals: OrderedDict[str, int] = OrderedDict(
            {USDC_MINT: USDC_DECIMALS, SOL_MINT: SOL_DECIMALS}
        )

    async def token_decimals(self, mint: str) -> int:
        cached = self._mint_decimals.get(mint)
        if cached is not None:
            self._mint_decimals.move_to_end(mint)
            return cached
        data = await self._get("/tokens/v2/search", {"query": mint})
        if not isinstance(data, list):
            raise UpstreamError("Jupiter returned an unexpected token search payload")
        for item in data:
            if not isinstance(item, dict) or item.get("id") != mint:
                continue
            raw = item.get("decimals")
            if isinstance(raw, bool):
                raise UpstreamError("Jupiter returned malformed token decimals")
            try:
                decimals = int(str(raw))
            except (TypeError, ValueError):
                raise UpstreamError("Jupiter returned malformed token decimals") from None
            if not 0 <= decimals <= MAX_TOKEN_DECIMALS:
                raise UpstreamError("Jupiter returned malformed token decimals")
            self._remember_decimals(mint, decimals)
            return decimals
        raise NotFound(f"unknown token decimals for {mint}")

    def _remember_decimals(self, mint: str, decimals: int) -> None:
        self._mint_decimals[mint] = decimals
        self._mint_decimals.move_to_end(mint)
        while len(self._mint_decimals) > DECIMALS_CACHE_MAX_ENTRIES:
            self._mint_decimals.popitem(last=False)

    async def quote_exact_in(
        self,
        *,
        input_mint: str,
        output_mint: str,
        amount_raw: int,
        slippage_bps: int = DEFAULT_SLIPPAGE_BPS,
    ) -> dict[str, Any]:
        data = await self._get(
            "/swap/v1/quote",
            {
                "inputMint": input_mint,
                "outputMint": output_mint,
                "amount": str(amount_raw),
                "slippageBps": str(slippage_bps),
                "restrictIntermediateTokens": "true",
            },
        )
        if not isinstance(data, dict):
            raise UpstreamError("Jupiter returned an unexpected quote payload")
        return data

    async def build_swap(
        self,
        quote: Quote,
        *,
        user_public_key: str,
        slippage_bps: int | None = None,
        wrap_and_unwrap_sol: bool = True,
        max_priority_fee_lamports: int | None = None,
    ) -> SwapBuild:
        """Ask Jupiter to build the unsigned swap for an already-priced envelope.

        ``wrap_and_unwrap_sol=False`` keeps SOL in its token account, so the build has no
        System or Token instruction of its own. ``max_priority_fee_lamports`` caps the
        priority fee; zero asks for none, and ``None`` leaves the choice to Jupiter.

        The quote payload is sent verbatim. The response is an unsigned transaction plus
        Jupiter's own simulation verdict; nothing here signs or broadcasts it.
        """
        if not user_public_key:
            raise NotFound("build_swap requires a public key")
        body: dict[str, Any] = {
            "quoteResponse": quote.raw,
            "userPublicKey": user_public_key,
            "wrapAndUnwrapSol": wrap_and_unwrap_sol,
            "dynamicComputeUnitLimit": True,
        }
        if max_priority_fee_lamports is not None:
            body["prioritizationFeeLamports"] = (
                {
                    "priorityLevelWithMaxLamports": {
                        "maxLamports": max_priority_fee_lamports,
                        "priorityLevel": "high",
                    }
                }
                if max_priority_fee_lamports > 0
                else 0
            )
        if slippage_bps is not None:
            body["slippageBps"] = slippage_bps
        payload = await self._post_json("/swap/v1/swap", body)
        if not isinstance(payload, dict):
            raise UpstreamError("Jupiter returned an unexpected swap payload")
        transaction = payload.get("swapTransaction")
        if not isinstance(transaction, str) or not transaction:
            raise UpstreamError("Jupiter returned no swap transaction")
        block_height = payload.get("lastValidBlockHeight")
        last_valid_block_height = (
            None
            if isinstance(block_height, bool) or not isinstance(block_height, int)
            else block_height
        )
        rent_lamports = _ata_rent_lamports(payload)
        priority_fee_lamports = _optional_int(payload, "prioritizationFeeLamports")
        return SwapBuild(
            chain=quote.chain,
            quote=quote,
            transaction=transaction,
            last_valid_block_height=last_valid_block_height,
            simulation_error=_simulation_error(payload.get("simulationError")),
            source=SourceRef("jupiter", "https://jup.ag", datetime.now(UTC)),
            rent_lamports=rent_lamports,
            priority_fee_lamports=priority_fee_lamports,
            network_fee_usd=_network_fee_usd(
                quote,
                rent_lamports=rent_lamports,
                priority_fee_lamports=priority_fee_lamports,
            ),
        )

    async def simulate(self, build: SwapBuild) -> SwapSimulation:
        """Jupiter's own pre-flight verdict, recorded on the build response.

        The build endpoint simulates the transaction server-side before returning it, so a
        second RPC call would simulate the same bytes twice. ``None`` means it passed.
        """
        if build.simulation_error is None:
            return SwapSimulation(ok=True)
        return SwapSimulation(ok=False, code="SIMULATION_FAILED", detail=build.simulation_error)

    async def _quote(self, request: QuoteRequest) -> Quote:
        """Provider-protocol entry point: one call, one Quote, same rules as Jupiter's."""
        quote, _, _ = await self.quote_paper(
            token_address=request.token_address,
            side=request.side,
            amount_usd=request.amount_usd,
            quantity=request.quantity,
            slippage_bps=request.slippage_bps,
        )
        return quote

    async def quote_paper(
        self,
        *,
        token_address: str,
        side: str,
        amount_usd: Decimal,
        quantity: Decimal | None = None,
        slippage_bps: int = DEFAULT_SLIPPAGE_BPS,
    ) -> tuple[Quote, int, int]:
        """Return (quote, input_decimals, output_decimals).

        Buy: USDC -> token, sized by amount_usd. Sell: token -> USDC, sized by quantity.

        ``price_impact_pct`` carries Jupiter's ``priceImpactPct`` unchanged: it is a
        ratio (``0.01`` means 1%), and formatting belongs to the UI layer.
        """
        if side not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        if side == "sell" and (quantity is None or quantity <= 0):
            raise NotFound("sell requires a positive token quantity")
        if side == "buy" and amount_usd <= 0:
            raise NotFound("quote amount is zero")

        token_decimals = await self.token_decimals(token_address)
        if side == "buy":
            input_mint, output_mint = USDC_MINT, token_address
            amount_raw = int(amount_usd * Decimal(10**USDC_DECIMALS))
            in_decimals, out_decimals = USDC_DECIMALS, token_decimals
        else:
            assert quantity is not None  # narrowed by the guard above
            input_mint, output_mint = token_address, USDC_MINT
            amount_raw = int(quantity * Decimal(10**token_decimals))
            in_decimals, out_decimals = token_decimals, USDC_DECIMALS
        if amount_raw <= 0:
            raise NotFound("quote amount is zero")

        raw = await self.quote_exact_in(
            input_mint=input_mint,
            output_mint=output_mint,
            amount_raw=amount_raw,
            slippage_bps=slippage_bps,
        )
        out_raw = _int_field(raw, "outAmount")
        if out_raw == 0:
            raise NotFound("no route")

        amount_in = Decimal(amount_raw) / Decimal(10**in_decimals)
        amount_out = Decimal(out_raw) / Decimal(10**out_decimals)
        price = (amount_in / amount_out) if side == "buy" else (amount_out / amount_in)
        labels = _route_labels(raw)
        threshold = (
            _int_field(raw, "otherAmountThreshold") if "otherAmountThreshold" in raw else None
        )
        return (
            Quote(
                chain="solana",
                token_in=input_mint,
                token_out=output_mint,
                side="buy" if side == "buy" else "sell",
                amount_in=amount_in,
                amount_out=amount_out,
                amount_out_decimals=out_decimals,
                price=price,
                price_impact_pct=_dec(raw.get("priceImpactPct")),
                fee_usd=Decimal(0),
                min_amount_out=(
                    None if threshold is None else Decimal(threshold) / Decimal(10**out_decimals)
                ),
                kind="jupiter",
                route=" > ".join(labels) if labels else None,
                source=SourceRef("jupiter", "https://jup.ag", datetime.now(UTC)),
                raw=raw,
            ),
            in_decimals,
            out_decimals,
        )

# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pool may set a token's price only when its other side is an asset the registry knows.

The pair lists copy the shape seen on 26 December 2026: one pool, quoted in an unknown
token, reported more liquidity than every real pool and a price about 20,000 times too high.
Every address below that is not a real reference asset is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from ezchain_adapters import CHAINS, get_chain, snapshot_from_pairs
from ezchain_adapters.dexscreener import normalize_pair
from ezchain_adapters.metadata import normalize_dexscreener_pairs
from ezchain_adapters.reference_pools import is_reference_asset

SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TOKEN = "TokenUnderTest"
UNKNOWN = "UnknownQuoteToken"
NOW = datetime(2026, 12, 26, tzinfo=UTC)
SOLANA = get_chain("solana")
assert SOLANA is not None


def pool(
    address: str,
    quote: str,
    price: str,
    native: str | None,
    *,
    usd: float | None,
    base_reserve: float | None = None,
    quote_reserve: float | None = None,
    base: str = TOKEN,
    chain: str = "solana",
) -> dict[str, Any]:
    return {
        "chainId": chain,
        "dexId": "amm",
        "pairAddress": address,
        "baseToken": {"address": base, "symbol": "AAA", "name": "Token A"},
        "quoteToken": {"address": quote, "symbol": "MM", "name": "Quote"},
        "priceUsd": price,
        "priceNative": native,
        "liquidity": {"usd": usd, "base": base_reserve, "quote": quote_reserve},
        "volume": {"h24": 1000},
        "priceChange": {"h24": 1.5},
        "pairCreatedAt": 1700000000000,
    }


HOSTILE = pool("hostile", UNKNOWN, "3939.23", "1000", usd=9e9, base_reserve=1, quote_reserve=9e6)
DEEP = pool("deep", SOL, "0.1971", "0.003231", usd=1_388_709, quote_reserve=9953)
STABLE = pool("stable", USDC, "0.1985", "0.1985", usd=177_512, quote_reserve=51_750)


def snapshot(*pairs: dict[str, Any], address: str = TOKEN):
    assert SOLANA is not None
    return snapshot_from_pairs(SOLANA, address, list(pairs), observed_at=NOW)


@pytest.mark.parametrize("pairs", [(HOSTILE, DEEP, STABLE), (STABLE, DEEP, HOSTILE)])
def test_a_pool_quoted_in_an_unknown_token_never_sets_the_price(pairs: Any) -> None:
    result = snapshot(*pairs)
    assert result.price_usd == Decimal("0.1971")
    assert result.pair_address == "deep"
    assert result.liquidity_usd == Decimal("1388709")
    # The pool is still listed, without the dollar figures the source made up for it.
    listed = next(pair for pair in result.pairs if pair.pair_address == "hostile")
    assert (listed.price_usd, listed.liquidity_usd, listed.volume_24h_usd) == (None, None, None)
    assert {pair.pair_address for pair in result.pairs} == {"hostile", "deep", "stable"}


def test_a_token_with_no_known_pool_has_no_price_and_no_liquidity() -> None:
    result = snapshot(HOSTILE)
    assert result.price_usd is None
    # Its dollar depth is counted in the same unknown token, so it is unknown as well.
    assert result.liquidity_usd is None and result.volume_24h_usd is None
    assert result.price_change_h24 is None
    assert len(result.pairs) == 1 and result.symbol == "AAA"


@pytest.mark.parametrize("base", [TOKEN, SOL])
def test_no_reader_of_a_pool_sees_a_price_worked_out_from_an_unknown_token(base: str) -> None:
    """Every list, scan and signal reads this row, so the false number ends here."""
    row = normalize_pair({**HOSTILE, "baseToken": {"address": base, "symbol": "AAA"}})
    assert row is not None and row.pair_address == "hostile"
    assert row.price_usd is None and row.liquidity_usd is None and row.volume_24h_usd is None
    assert row.price_change_h24 is None
    assert row.to_dict()["price_usd"] is None


def test_a_one_sided_pool_cannot_outrank_real_money() -> None:
    """Anyone may list a token against a real stable at any price without paying for it."""
    listed = pool("ask", USDC, "4000", "4000", usd=4e9, base_reserve=1e6, quote_reserve=1)
    assert snapshot(listed, DEEP).price_usd == Decimal("0.1971")


def test_an_ordinary_token_keeps_its_deepest_pool() -> None:
    assert snapshot(STABLE, DEEP).pair_address == "deep"
    # A source that omits the reserves is still ranked by the liquidity it reports.
    thin = pool("thin", SOL, "0.20", "0.0033", usd=10)
    wide = pool("wide", SOL, "0.21", "0.0034", usd=500)
    assert snapshot(thin, wide).pair_address == "wide"


# The token on the quote side of a SOL pool. DEEP says SOL is worth 0.1971 / 0.003231 = $61.
SHALLOW = pool("shallow", USDC, "0.40", "0.40", usd=100, quote_reserve=50)
THIN = pool("thin", SOL, "0.1971", "0.003231", usd=100, quote_reserve=1)


def inverse(price: str, native: str, reserve: float) -> dict[str, Any]:
    return pool("inverse", TOKEN, price, native, usd=1000, base=SOL, base_reserve=reserve)


def both_adapters(*pairs: dict[str, Any]) -> tuple[Decimal | None, Decimal | None]:
    metadata = normalize_dexscreener_pairs("solana", TOKEN, list(pairs), observed_at=NOW)
    return snapshot(*pairs).price_usd, metadata.price_usd


def test_the_deepest_trusted_pool_wins_whichever_side_the_token_is_on() -> None:
    deep = inverse("61", "305", 9000)
    for pairs in [(SHALLOW, THIN, deep), (deep, THIN, SHALLOW)]:
        result = snapshot(*pairs)
        assert result.pair_address == "inverse"
        # SOL at the price other pools give it, over the tokens this pool pays for one.
        assert result.price_usd == Decimal("0.1971") / Decimal("0.003231") / 305
        # The source reports no change for the quote side, so none is shown.
        assert result.price_change_h24 is None
        assert both_adapters(*pairs) == (result.price_usd, result.price_usd)
    # And a deeper pool on the base side still wins over it.
    assert snapshot(DEEP, inverse("61", "305", 10)).pair_address == "deep"


def test_a_quote_side_pool_cannot_claim_its_own_depth() -> None:
    """Its USD price for SOL is the token's price times its own ratio, so a ratio fakes it."""
    dust = inverse("200000000", "1000000000", 0.01)
    assert both_adapters(DEEP, dust) == (Decimal("0.1971"), Decimal("0.1971"))
    # Without a pool that prices SOL its depth is unknown, and unknown loses to known.
    assert both_adapters(STABLE, dust) == (Decimal("0.1985"), Decimal("0.1985"))


def test_a_quote_side_pool_needs_an_independent_price_for_its_other_side() -> None:
    """Alone, it only repeats the source's price, which may come from the hostile pool."""
    assert both_adapters(HOSTILE, inverse("1181769", "300", 100)) == (None, None)


def test_a_reference_asset_on_the_quote_side_keeps_its_price() -> None:
    pair = pool("pair", USDC, "61", "61", usd=1000, base=SOL, base_reserve=8)
    assert snapshot(pair, address=USDC).price_usd == Decimal(1)


def test_metadata_uses_the_same_rule() -> None:
    known = normalize_dexscreener_pairs("solana", TOKEN, [HOSTILE, DEEP], observed_at=NOW)
    assert known.price_usd == Decimal("0.1971")
    unknown = normalize_dexscreener_pairs("solana", TOKEN, [HOSTILE], observed_at=NOW)
    assert unknown.price_usd is None and unknown.liquidity_usd is None
    assert unknown.symbol == "AAA"
    assert "NO_REFERENCE_POOL:dexscreener" in unknown.degraded
    assert all(facts.price_change_pct is None for facts in unknown.windows.values())


def test_every_chain_has_reference_assets_and_a_symbol_is_never_enough() -> None:
    for chain in CHAINS:
        if chain.quote_asset is not None:
            assert is_reference_asset(chain.id, chain.quote_asset.address)
    assert not is_reference_asset("solana", "USDC")
    # EVM addresses are hexadecimal: the same address in another case is the same asset.
    weth = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
    assert is_reference_asset("ethereum", weth.lower())
    assert not is_reference_asset("solana", SOL.lower())
    assert not is_reference_asset("no-such-chain", SOL)

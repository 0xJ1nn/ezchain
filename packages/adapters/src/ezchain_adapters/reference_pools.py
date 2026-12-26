# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which pools may set a token's USD price (ADR-0064).

A pool's USD price and USD liquidity are both worked out from the asset on its other side.
When that asset is an unknown token they are only as true as that token's own price, and
anybody can create one. So a pool sets a price only when its other side is a *reference
asset* of the chain: its wrapped native coin, a major stable, or a major wrapped asset.

Pools are then ranked by the reference side alone. Total liquidity also counts the token
itself at the pool's own price, so a pool offering it at an absurd price looks deep while
holding no money.

A token can also be on a pool's quote side. The source then works the reference asset's USD
price out from the token's own, so that figure proves nothing: an extreme ratio inflates it
at no cost. There the reference asset is valued by the token's other pools instead.

Addresses, never symbols: a fake "USDC" costs nothing to create. The lists were checked
against the pairs the public DexScreener API returned on 2026-12-26. An asset missing here
costs a price for tokens traded only against it; it can never produce a wrong one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from types import MappingProxyType
from typing import Final

from ezchain_core import MarketRow

from .registry import BY_ID

#: How several EVM venues name the unwrapped native coin.
_EVM_NATIVE: Final = "0x0000000000000000000000000000000000000000"

# Beside each chain's own ``quote_asset``, which the registry already names.
_REFERENCE_ASSETS: Final[dict[str, tuple[str, ...]]] = {
    "solana": (
        "So11111111111111111111111111111111111111112",  # wrapped SOL
        "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
        "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB",  # USD1
        "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij",  # cbBTC
    ),
    "ethereum": (
        "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",  # WETH
        "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
        "0x6B175474E89094C44Da98b954EedeAC495271d0F",  # DAI
        "0x4c9EDD5852cd905f086C759E8383e09bff1E68B3",  # USDe
        "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",  # WBTC
    ),
    "base": (
        "0x4200000000000000000000000000000000000006",  # WETH
        "0xd9aAEc86B65D86f6A7B5B1b0c42FFA531710b6CA",  # USDbC
        "0xfde4C96c8593536E31F229EA8f37b2ADa2699bb2",  # USDT
        "0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf",  # cbBTC
        "0x0b3e328455c4059EEb9e3f84b5543F74E24e7E1b",  # VIRTUAL, a launch market's quote
    ),
    "arbitrum": (
        "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1",  # WETH
        "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT
        "0xFF970A61A04b1cA14834A43f5dE4533eBDDB5CC8",  # USDC.e
        "0x2f2a2543B76A4166549F7aaB2e75Bef0aefC5B0f",  # WBTC
        "0xDA10009cBd5D07dd0CeCc66161FC93D7c9000da1",  # DAI
    ),
    "polygon": (
        "0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270",  # WPOL
        "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",  # USDC.e
        "0xc2132D05D31c914a87C6611C10748AEb04B58e8F",  # USDT
        "0x8f3Cf7ad23Cd3CaDbD9735AFf958023239c6A063",  # DAI
        "0x7ceB23fD6bC0adD59E62ac25578270cFf1b9f619",  # WETH
    ),
    "bsc": (
        "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c",  # WBNB
        "0x55d398326f99059fF775485246999027B3197955",  # USDT
        "0x8d0D000Ee44948FC98c9B98A4FA4921476f08B0d",  # USD1
        "0xe9e7CEA3DedcA5984780Bafc599bD69ADd087D56",  # BUSD
        "0x7130d2A12B9BCbFAe4f2634d864A1Ee1Ce3Ead9c",  # BTCB
        "0x2170Ed0880ac9A755fd29B2688956BD959F933F8",  # ETH
    ),
    "optimism": (
        "0x4200000000000000000000000000000000000006",  # WETH
        "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT
        "0x7F5c764cBc14f9669B88837ca1490cCa17c31607",  # USDC.e
        "0xDA10009cBd5D07dd0CeCc66161FC93D7c9000da1",  # DAI
    ),
    "avalanche": (
        "0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7",  # WAVAX
        "0x9702230A8Ea53601f5cD2dc00fDBc13d4dF4A8c7",  # USDt
        "0xc7198437980c041c805A1EDcbA50c1Ce5db95118",  # USDT.e
        "0xA7D7079b0FEaD91F3e65f86E8915Cb59c1a4C664",  # USDC.e
        "0xd586E7F844cEa2F87f50152665BCbc2C279D8d70",  # DAI.e
    ),
    "blast": (
        "0x4300000000000000000000000000000000000004",  # WETH
        "0x4300000000000000000000000000000000000003",  # USDB
    ),
    "mantle": (
        "0x78c1b0C915c4FAA5FffA6CAbf0219DA63d7f4cb8",  # WMNT
        "0xdEAddEaDdeadDEadDEADDEAddEADDEAddead1111",  # WETH
        "0xcDA86A272531e8640cD7F1a92c01839911B90bb0",  # mETH
        "0x201EBa5CC46D216Ce6DC03F6a759e8E766e956aE",  # USDT
        "0x779Ded0c9e1022225f8E0630b35a9b54bE713736",  # USDT0
    ),
    "linea": (
        "0xe5D7C2a44FfDDf6b295A15c148167daaAf5Cf34f",  # WETH
        "0xA219439258ca9da29E9Cc4cE5596924745e12B93",  # USDT
        "0x4AF15ec2A0BD43Db75dd04E62FAA3B8EF36b00d5",  # DAI
    ),
    "scroll": (
        "0x5300000000000000000000000000000000000004",  # WETH
        "0xf55BEC9cafDbE8730f096Aa55dad6D22d44099Df",  # USDT
    ),
    "zksync": (
        "0x5AEa5775959fBC2557Cc8789bC1bf90A239D9a91",  # WETH
        "0x3355df6D4c9C3035724Fd0e3914dE96A5a83aaf4",  # USDC.e
        "0x493257fD37EDB34451f62EDf8D2a0C418852bA4C",  # USDT
    ),
    "sui": ("0x2::sui::SUI",),
    "aptos": (
        "0x1::aptos_coin::AptosCoin",  # APT
        "0xbae207659db88bea0cbead6da0ed00aac12edcdda169e591cd41c94180b46f3b",  # USDC
        "0xf22bede237a07e121b56d91a491eb7bcdfd1f5907926a9e58338f964a01b17fa::asset::USDC",
        "0xf22bede237a07e121b56d91a491eb7bcdfd1f5907926a9e58338f964a01b17fa::asset::USDT",
    ),
    "ton": ("EQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAM9c",),  # native TON
    "tron": (
        "TNUC9Qb1rRpS5CbWLmNMxXBjyFoydXjWFR",  # WTRX
        "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",  # USDT
    ),
    "near": (
        "wrap.near",  # wNEAR
        "17208628f84f5d6ad33f0da3bbbeb27ffcb398eac501a31bd6ad2011e36133a1",  # USDC
        "usdt.tether-token.near",  # USDt
        "dac17f958d2ee523a2206206994597c13d831ec7.factory.bridge.near",  # USDT.e
    ),
    "osmosis": ("uosmo",),
    "cosmos": ("uatom",),
    "fantom": (
        "0x21be370D5312f44cB42ce377BC9b8a0cEF1A4C83",  # WFTM
        "0x04068DA6C83AFCFA0e13ba15A6696662335D5B75",  # USDC
    ),
    "cronos": (
        "0x5C7F8A570d578ED84E63fdFA7b1eE72dEae1AE23",  # WCRO
        "0x66e428c3f67a68878562e79A0234c1F83c208770",  # USDT
        "0xe44Fd7fCb2b1581822D0c862B68222998a0c299a",  # WETH
    ),
    "celo": (
        "0x471EcE3750Da237f93B8E339c536989b8978a438",  # CELO
        "0x48065fbBE25f71C9282ddf5e1cD6D6A887483D5e",  # USDT
        "0x765DE816845861e75A25fCA122bb6898B8B1282a",  # USDm
    ),
    "moonbeam": ("0xAcc15dC74880C9944775448304B263D191c6077F",),  # WGLMR
    "metis": ("0xDeadDeAddeAddEAddeadDEaDDEAdDeaDDeAD0000",),  # METIS
}

if set(_REFERENCE_ASSETS) != set(BY_ID):  # pragma: no cover - import-time registry guard
    raise RuntimeError("every registered chain needs its reference assets, and no other")


def _key(family: str, address: str) -> str:
    """Hexadecimal addresses ignore case; every other format is case-sensitive."""
    return address.lower() if family == "evm" else address


def _assets(chain: str) -> frozenset[str]:
    meta = BY_ID[chain]
    addresses = [*_REFERENCE_ASSETS[chain]]
    if meta.quote_asset is not None:
        addresses.append(meta.quote_asset.address)
    if meta.family == "evm":
        addresses.append(_EVM_NATIVE)
    return frozenset(_key(meta.family, address) for address in addresses)


_BY_CHAIN: Final = {chain: _assets(chain) for chain in BY_ID}


def is_reference_asset(chain: str, address: str) -> bool:
    """Whether this chain's registry trusts the asset to price another token."""
    meta = BY_ID.get(chain)
    return meta is not None and _key(meta.family, address) in _BY_CHAIN[chain]


#: USD prices of reference assets, by normalized address, as one token's pools give them.
ReferencePrices = Mapping[str, Decimal]
_NO_PRICES: Final[ReferencePrices] = MappingProxyType({})


def _reference_price(row: MarketRow, prices: ReferencePrices) -> Decimal | None:
    meta = BY_ID.get(row.chain)
    return None if meta is None else prices.get(_key(meta.family, row.base_token))


def reference_prices(rows: Iterable[MarketRow], address: str) -> dict[str, Decimal]:
    """What each reference asset is worth, from the pools that quote ``address`` in it.

    There the source prices the token from the asset, not the asset from the token, so the
    token's own pools cannot distort it. The pool with the most of the asset is used,
    because the price of a token worth very little is rounded.
    """
    best: dict[str, tuple[Decimal, Decimal]] = {}
    for row in rows:
        native = row.price_native
        if row.base_token != address or row.price_usd is None or native is None or native <= 0:
            continue
        if not is_reference_asset(row.chain, row.quote_token):
            continue
        key = _key(BY_ID[row.chain].family, row.quote_token)
        reserve = row.liquidity_quote if row.liquidity_quote is not None else Decimal(-1)
        if key not in best or reserve > best[key][0]:
            best[key] = (reserve, row.price_usd / native)
    return {key: price for key, (_, price) in best.items()}


def token_price_usd(
    row: MarketRow, address: str, prices: ReferencePrices = _NO_PRICES
) -> Decimal | None:
    """The token's USD price in this pool, or ``None`` when the pool cannot say."""
    if row.base_token == address:
        return row.price_usd
    if row.price_native is None or row.price_native <= 0:
        return None
    reference = _reference_price(row, prices)
    price = row.price_usd if reference is None else reference
    return None if price is None else price / row.price_native


def prices_token(row: MarketRow, address: str, prices: ReferencePrices = _NO_PRICES) -> bool:
    """Whether this pool may set ``address``'s price: its other side is a reference asset.

    With the token on the quote side, that asset also needs a price from ``prices``.
    Otherwise the pool only repeats the source's price for the token, wherever it came from;
    that is good enough only when the token is itself a reference asset.
    """
    if row.base_token == address:
        return is_reference_asset(row.chain, row.quote_token)
    return is_reference_asset(row.chain, row.base_token) and (
        _reference_price(row, prices) is not None or is_reference_asset(row.chain, address)
    )


def reference_depth_usd(
    row: MarketRow, address: str, prices: ReferencePrices = _NO_PRICES
) -> Decimal | None:
    """The USD value of the pool's other side, or ``None`` when it cannot be known."""
    price: Decimal | None
    if row.base_token != address:
        reserve, price = row.liquidity_base, _reference_price(row, prices)
    elif row.price_usd is not None and row.price_native is not None and row.price_native > 0:
        reserve, price = row.liquidity_quote, row.price_usd / row.price_native
    else:
        return None
    return None if reserve is None or reserve < 0 or price is None else reserve * price


def pool_rank(
    row: MarketRow, address: str, prices: ReferencePrices = _NO_PRICES
) -> tuple[bool, bool, Decimal, bool, Decimal, bool, Decimal]:
    """Sort key for the pools of one token: the pool that may set its price comes first.

    Then the deepest reference side, whichever side the token is on, then the liquidity and
    volume the source reports. An unknown value only loses to a known one; it is never read
    as zero.
    """
    depth = reference_depth_usd(row, address, prices)
    return (
        prices_token(row, address, prices),
        depth is not None,
        depth or Decimal(0),
        row.liquidity_usd is not None,
        row.liquidity_usd or Decimal(0),
        row.volume_24h_usd is not None,
        row.volume_24h_usd or Decimal(0),
    )


__all__ = [
    "ReferencePrices",
    "is_reference_asset",
    "pool_rank",
    "prices_token",
    "reference_depth_usd",
    "reference_prices",
    "token_price_usd",
]

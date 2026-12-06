# SPDX-License-Identifier: AGPL-3.0-or-later
"""Binance Spot Testnet client and executor Venue.

Real HTTP calls to ``testnet.binance.vision`` only. The base URL is validated before any
request is sent, and anything that is not the testnet host is refused. Keys are read from
``~/.config/ezchain/testnet.env`` by the loader; this module never logs, prints or stores
them in a file inside the repository.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ezchain_core import FreshnessPolicy, Quote, SourceRef, utcnow
from ezchain_core.execution import Fill, Intent, Order
from ezchain_core.signing import SignedTransaction
from ezchain_executor.venue import VenueError

TESTNET_HOST = "testnet.binance.vision"
TESTNET_BASE_URL = f"https://{TESTNET_HOST}"
DEFAULT_ENV_PATH = Path.home() / ".config" / "ezchain" / "testnet.env"

#: The source name a venue's own listing carries as safety evidence (#711). It is a data
#: source, not a reason code: the verdict is ``verified`` only while the listing says
#: ``TRADING`` and the observation is inside its freshness budget.
LISTING_SOURCE = "binance-listing"
#: A listing is feed-shaped evidence: it changes when the venue lists, halts or delists a
#: pair. It is judged by the feed budget that already exists, so this adds no second number
#: for the same rule (CONTRACT I7).
LISTING_SOURCE_CLASS = "feed"
#: One policy for every listing verdict, so two reads cannot disagree about "fresh".
_LISTING_FRESHNESS = FreshnessPolicy()


def _iso(value: datetime) -> str:
    observed = value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return observed.isoformat()


def _unknown_listing(reason: str, observed_at: datetime) -> dict[str, Any]:
    return {
        "status": "unknown",
        "source": LISTING_SOURCE,
        "observed_at": _iso(observed_at),
        "reason": reason,
    }


def listing_safety(
    payload: dict[str, Any] | None,
    symbol: str,
    *,
    observed_at: datetime,
    now: datetime | None = None,
) -> dict[str, Any]:
    """One venue listing as token-safety evidence (#711).

    The venue's own ``exchangeInfo`` entry is the evidence: a pair it lists as ``TRADING``
    is live on that venue, and the moment the entry was read is the evidence's age. The
    verdict is ``verified`` only while that observation is inside the feed freshness budget.
    A missing entry, a non-``TRADING`` status, a stale or future-dated observation and an
    unreadable payload are all ``unknown`` with a diagnostic naming which one; missing is
    never a pass. DEX tokens still need their own evidence (#667).
    """
    entries = payload.get("symbols") if isinstance(payload, dict) else None
    entry = next(
        (item for item in entries or [] if isinstance(item, dict) and item.get("symbol") == symbol),
        None,
    )
    if entry is None:
        return _unknown_listing("symbol_not_listed", observed_at)
    status = str(entry.get("status") or "unknown").upper()
    if status != "TRADING":
        return _unknown_listing(f"status_{status.lower()}", observed_at)
    verdict = _LISTING_FRESHNESS.classify(
        SourceRef(LISTING_SOURCE, TESTNET_BASE_URL, observed_at),
        source_class=LISTING_SOURCE_CLASS,
        now=now,
    )
    if not verdict.usable:
        if verdict.status == "stale":
            reason = "evidence_stale"
        elif verdict.reason == "MARK_TIMESTAMP_FUTURE":
            # A stamp further ahead than the tolerated skew is a clock fault, not a read
            # dated in the future; it is its own diagnostic so the two cannot be confused.
            reason = "evidence_future"
        else:
            reason = "evidence_not_fresh"
        return _unknown_listing(reason, observed_at)
    return {
        "status": "verified",
        "source": LISTING_SOURCE,
        "observed_at": _iso(observed_at),
        "reason": "listed_trading",
    }


class BinanceTestnetError(RuntimeError):
    """A Binance testnet request failed or was refused locally."""

    def __init__(self, code: str, message: str = "", *, status: int | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.status = status


def _is_html_body(raw: str) -> bool:
    head = raw.lstrip()[:200].lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<html" in head


def _is_recv_window_error(code: str, message: str) -> bool:
    if code in {"-1021", "-1022"}:
        return True
    upper = message.upper()
    return "RECVWINDOW" in upper or "TIMESTAMP FOR THIS REQUEST" in upper


def _is_testnet_outage(*, status: int | None, code: str, message: str, raw: str = "") -> bool:
    if status is not None and status >= 500:
        return True
    if raw and _is_html_body(raw):
        return True
    if _is_html_body(message):
        return True
    if code == "TESTNET_UNAVAILABLE":
        return True
    return _is_recv_window_error(code, message)


class BinanceSpotTestnetConfigError(ValueError):
    """The testnet configuration is missing or unsafe."""


def _refuse_host(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host != TESTNET_HOST or parsed.path not in ("", "/"):
        raise BinanceSpotTestnetConfigError(
            f"Binance testnet base URL must be https://{TESTNET_HOST}"
        )
    return f"https://{host}"


def load_testnet_env(path: Path = DEFAULT_ENV_PATH) -> dict[str, str]:
    """Read KEY=VALUE lines from the testnet env file.

    The file is read only; its contents are never logged. Missing file raises
    ``FileNotFoundError`` so callers can skip with a reason.
    """
    data: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            data[key] = value
    return data


@dataclass(frozen=True)
class BinanceSpotTestnetCredentials:
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    base_url: str = TESTNET_BASE_URL

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_url", _refuse_host(self.base_url))

    @classmethod
    def from_env(cls, path: Path = DEFAULT_ENV_PATH) -> BinanceSpotTestnetCredentials:
        env = load_testnet_env(path)
        key = env.get("BINANCE_TESTNET_API_KEY", "")
        secret = env.get("BINANCE_TESTNET_API_SECRET", "")
        base_url = env.get("BINANCE_TESTNET_BASE_URL", TESTNET_BASE_URL)
        if not key or not secret:
            raise BinanceSpotTestnetConfigError(
                "BINANCE_TESTNET_API_KEY and BINANCE_TESTNET_API_SECRET are required"
            )
        return cls(api_key=key, api_secret=secret, base_url=base_url)


class BinanceSpotTestnetClient:
    """Minimal real Binance Spot Testnet REST client."""

    def __init__(
        self,
        credentials: BinanceSpotTestnetCredentials,
        *,
        recv_window: int = 5000,
        timeout: float = 15.0,
    ) -> None:
        self.base_url = _refuse_host(credentials.base_url)
        self._api_key = credentials.api_key
        self._api_secret = credentials.api_secret.encode("utf-8")
        self.recv_window = recv_window
        self.timeout = timeout

    def _sign(self, params: dict[str, Any]) -> str:
        query = urllib.parse.urlencode(params, doseq=True)
        return hmac.new(self._api_secret, query.encode("utf-8"), hashlib.sha256).hexdigest()

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        signed: bool = False,
    ) -> Any:
        last_outage: BinanceTestnetError | None = None
        for attempt in range(2):
            try:
                return self._request_once(method, path, params, signed=signed)
            except BinanceTestnetError as exc:
                if _is_testnet_outage(status=exc.status, code=exc.code, message=str(exc)):
                    last_outage = exc
                    if attempt == 0:
                        continue
                    detail = f"HTTP {exc.status}" if exc.status is not None else exc.code
                    msg = str(exc).strip()
                    if msg and msg != detail:
                        detail = f"{detail}: {msg[:200]}"
                    raise BinanceTestnetError(
                        "TESTNET_UNAVAILABLE",
                        f"Binance testnet unavailable: {detail} ({self.base_url}{path})",
                        status=exc.status,
                    ) from None
                raise
        # Unreachable: the loop either returns or raises.
        if last_outage is not None:  # pragma: no cover
            raise last_outage
        raise BinanceTestnetError("UPSTREAM_ERROR", "request did not complete")  # pragma: no cover

    def _request_once(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None,
        *,
        signed: bool,
    ) -> Any:
        items: dict[str, Any] = dict(params or {})
        if signed:
            items["timestamp"] = int(time.time() * 1000)
            items["recvWindow"] = self.recv_window
            items["signature"] = self._sign(items)
        query = urllib.parse.urlencode(items, doseq=True)
        url = f"{self.base_url}{path}"
        if query and method in ("GET", "DELETE"):
            url = f"{url}?{query}"
            data = None
        elif query:
            data = query.encode("utf-8")
        else:
            data = None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("X-MBX-APIKEY", self._api_key)
        if data is not None:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"msg": raw}
            msg = str(payload.get("msg") or payload.get("message") or raw)
            code = str(payload.get("code", exc.code))
            raise BinanceTestnetError(code=code, message=msg, status=exc.code) from None
        except urllib.error.URLError as exc:
            raise BinanceTestnetError("UPSTREAM_UNREACHABLE", str(exc.reason)) from None
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            # A 200-with-HTML body is an outage (proxy/gateway page), not a normal API error.
            if _is_html_body(body):
                raise BinanceTestnetError(
                    "TESTNET_UNAVAILABLE",
                    f"Binance testnet unavailable: HTML response ({self.base_url}{path})",
                    status=200,
                ) from None
            raise BinanceTestnetError("UPSTREAM_ERROR", "invalid JSON response") from exc

    # Public / market endpoints

    def ping(self) -> dict[str, Any]:
        return self._request("GET", "/api/v3/ping")

    def exchange_info(self, symbol: str | None = None) -> dict[str, Any]:
        params = {"symbol": symbol} if symbol else {}
        return self._request("GET", "/api/v3/exchangeInfo", params)

    def ticker_price(self, symbol: str) -> Decimal:
        data = self._request("GET", "/api/v3/ticker/price", {"symbol": symbol})
        try:
            return Decimal(str(data["price"]))
        except (KeyError, InvalidOperation, TypeError) as exc:
            raise BinanceTestnetError("UPSTREAM_ERROR", "invalid ticker price") from exc

    def book_ticker(self, symbol: str) -> dict[str, Decimal]:
        data = self._request("GET", "/api/v3/bookTicker", {"symbol": symbol})
        try:
            return {
                "bid": Decimal(str(data["bidPrice"])),
                "ask": Decimal(str(data["askPrice"])),
            }
        except (KeyError, InvalidOperation, TypeError) as exc:
            raise BinanceTestnetError("UPSTREAM_ERROR", "invalid book ticker") from exc

    # Signed endpoints

    def account(self) -> dict[str, Any]:
        return self._request("GET", "/api/v3/account", signed=True)

    def place_order(self, **params: Any) -> dict[str, Any]:
        return self._request("POST", "/api/v3/order", params, signed=True)

    def cancel_order(self, *, symbol: str, order_id: int | str) -> dict[str, Any]:
        return self._request(
            "DELETE", "/api/v3/order", {"symbol": symbol, "orderId": order_id}, signed=True
        )

    def get_order(self, *, symbol: str, order_id: int | str) -> dict[str, Any]:
        return self._request(
            "GET", "/api/v3/order", {"symbol": symbol, "orderId": order_id}, signed=True
        )


@dataclass
class BinanceSpotTestnetVenue:
    """Executor Venue backed by real Binance Spot Testnet orders.

    This is for testnet verification only. It refuses non-testnet hosts, does not hold
    keys itself beyond the injected client, and never logs credentials.
    """

    client: BinanceSpotTestnetClient
    symbol: str = "BTCUSDT"
    base_asset: str = "BTC"
    quote_asset: str = "USDT"

    def _source(self) -> SourceRef:
        return SourceRef(name="binance-testnet", url=TESTNET_BASE_URL, observed_at=utcnow())

    def safety_evidence(self) -> dict[str, Any]:
        """This pair's safety evidence: the venue's own listing (#711).

        One ``exchangeInfo`` read names the pair's status and the moment it was observed.
        A read the venue refuses is ``unknown`` with the diagnostic, never a pass: the
        caller still gets the shape the risk gate reads.
        """
        observed_at = utcnow()
        try:
            payload = self.client.exchange_info(self.symbol)
        except BinanceTestnetError as exc:
            return _unknown_listing(_binance_reason(exc).lower(), observed_at)
        return listing_safety(payload, self.symbol, observed_at=observed_at)

    async def quote(self, intent: Intent) -> Quote:
        try:
            price = self.client.ticker_price(self.symbol)
        except BinanceTestnetError as exc:
            raise VenueError(_binance_reason(exc), str(exc)) from None
        if price <= 0:
            raise VenueError("NO_QUOTE", "price unavailable")
        if intent.side == "buy":
            token_in, token_out = self.quote_asset, intent.token_address
            amount_in = intent.amount_usd
            amount_out = intent.amount_usd / price
        else:
            token_in, token_out = intent.token_address, self.quote_asset
            amount_in = intent.quantity or Decimal(0)
            amount_out = amount_in * price
        return Quote(
            chain=intent.chain,
            token_in=token_in,
            token_out=token_out,
            side=intent.side,
            amount_in=amount_in,
            amount_out=amount_out,
            price=price,
            price_impact_pct=Decimal("0"),
            fee_usd=Decimal("0"),
            kind="live",
            route="binance-testnet",
            source=self._source(),
        )

    async def submit(self, order: Order, signed: SignedTransaction | None = None) -> Fill:
        # Market order sized by quote; for buy use quoteOrderQty in USDT, for sell use quantity.
        side = "BUY" if order.side == "buy" else "SELL"
        params: dict[str, Any] = {"symbol": self.symbol, "side": side, "type": "MARKET"}
        if order.side == "buy":
            params["quoteOrderQty"] = f"{order.amount_usd:.2f}"
        else:
            qty = order.quantity
            params["quantity"] = (
                format(qty.normalize(), "f")
                if qty == qty.to_integral()
                else f"{qty:.8f}".rstrip("0").rstrip(".")
            )
        try:
            data = self.client.place_order(**params)
        except BinanceTestnetError as exc:
            raise VenueError(_binance_reason(exc), str(exc)) from None
        return self._fill_from_order(order, data)

    def _fill_from_order(self, order: Order, data: dict[str, Any]) -> Fill:
        status = str(data.get("status", "")).upper()
        filled_qty = Decimal(str(data.get("executedQty", "0") or "0"))
        cumm_quote = Decimal(str(data.get("cummulativeQuoteQty", "0") or "0"))
        avg_price = order.quote.price
        if filled_qty > 0 and cumm_quote > 0:
            avg_price = cumm_quote / filled_qty
        fill_status = "filled"
        if status == "PARTIALLY_FILLED":
            fill_status = "partial"
        elif status not in ("FILLED", "PARTIALLY_FILLED"):
            fill_status = "filled" if filled_qty > 0 else "rejected"
        receipt = {
            "venue": "binance-testnet",
            "orderId": data.get("orderId"),
            "clientOrderId": data.get("clientOrderId"),
            "status": status,
        }
        return Fill(
            order_id=order.id,
            side=order.side,
            quantity=filled_qty if filled_qty > 0 else order.quantity,
            price_usd=avg_price,
            notional_usd=cumm_quote if cumm_quote > 0 else order.amount_usd,
            fee_usd=Decimal("0"),
            status=fill_status,  # type: ignore[arg-type]
            receipt=receipt,
        )


def _binance_reason(exc: BinanceTestnetError) -> str:
    """Map Binance exchange errors to stable reason codes."""
    msg = str(exc).upper()
    code = str(exc.code)
    if code == "-1121" or "INVALID SYMBOL" in msg:
        return "NOT_FOUND"
    if code == "-1013" or "MIN_NOTIONAL" in msg or "NOTIONAL" in msg:
        return "SIZE_BELOW_MIN"
    if code in {"-2010", "-2011"}:
        return "INSUFFICIENT_CASH"
    return "UPSTREAM_ERROR"


__all__ = [
    "BinanceSpotTestnetClient",
    "BinanceSpotTestnetConfigError",
    "BinanceSpotTestnetCredentials",
    "BinanceSpotTestnetVenue",
    "BinanceTestnetError",
    "DEFAULT_ENV_PATH",
    "TESTNET_BASE_URL",
    "TESTNET_HOST",
    "load_testnet_env",
]

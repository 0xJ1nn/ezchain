# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Solana live venue: Jupiter builds, the wallet's own effect decides, the receipt books.

:class:`JupiterLiveVenue` is the live half of the one execution path (ADR-0060): it prices,
builds, broadcasts and reads back a swap through the same ``Venue`` protocol the paper
venue speaks. It holds no key and cannot sign. Nothing in this repository composes it into
a running path while the live executor ships inert.

:class:`SolanaEffectSimulation` is the pre-sign stage: the built bytes run read-only on the
chain, and the wallet's own accounts are compared before and after. What moves is decided
there, not by the route the venue described.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Final, Literal

from ezchain_core import (
    TRANSACTION_BUILD_FAILED,
    ApprovedIntent,
    PreparedTransaction,
    SignedTransaction,
    exact_product,
)
from ezchain_core.execution import Fill, Intent, Order
from ezchain_core.types import Quote

from ..jupiter import SOL_MINT, JupiterClient
from ..venue import ensure_quote_fresh, ensure_quote_matches_payload
from .effect import EffectViolation, check_effect, wallet_effect
from .resend import resend_until_settled
from .rpc_simulate import JsonRpcCall
from .solana import LookupTable, b58decode, b58encode
from .solana_receipt import ReceiptExceedsOrder, fill_from_receipt
from .solana_swap import (
    BASE_FEE_LAMPORTS,
    SOLANA_CHAIN,
    SOLANA_CLUSTER,
    SYSTEM_PROGRAM,
    TOKEN_PROGRAMS,
    USDC_DECIMALS,
    USDC_MINT,
    SolanaSwapRefused,
    associated_token_account,
    bind_swap,
    decode_message,
    message_from_transaction,
    read_swap,
    swap_mints,
    to_raw,
    transaction_signature,
    wire_transaction,
)

LOOKUP_TABLE_PROGRAM: Final = "AddressLookupTab1e1111111111111111111111111"
_TABLE_HEADER: Final = 56
_TOKEN_ACCOUNT_BYTES: Final = 165
_MINT_DECIMALS_AT: Final = 44
_LAMPORTS: Final = Decimal(1_000_000_000)
_MAX_OPEN_QUOTES: Final = 256
_QUOTE_MAX_AGE_SECONDS: Final = 15.0
_UNBOUNDED: Final = 2**64 - 1


class LiveVenueRefused(RuntimeError):
    """A live venue refusal. ``code`` is what the pipeline records."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class SolanaRpc:
    """The read-only calls and the one send, over an injected JSON-RPC transport."""

    url: str = field(repr=False)
    call: JsonRpcCall

    async def _value(self, method: str, params: list[object]) -> Any:
        payload = await self.call.call(self.url, method, params)
        result = payload.get("result")
        return result.get("value") if isinstance(result, dict) and "value" in result else result

    async def accounts(self, addresses: list[str]) -> dict[str, Mapping[str, Any] | None]:
        """Each account, or ``None`` when the chain says it does not exist."""
        found: dict[str, Mapping[str, Any] | None] = {}
        for start in range(0, len(addresses), 100):
            page = addresses[start : start + 100]
            values = await self._value(
                "getMultipleAccounts", [page, {"encoding": "base64", "commitment": "confirmed"}]
            )
            if not isinstance(values, list) or len(values) != len(page):
                raise EffectViolation("the chain did not answer for every account")
            for address, value in zip(page, values, strict=True):
                if value is not None and not isinstance(value, Mapping):
                    raise EffectViolation("an account answer is not readable")
                found[address] = value
        return found

    async def simulate(self, message: bytes, addresses: list[str]) -> list[Any]:
        """The named accounts after these bytes run. A revert or a gap in the answer refuses."""
        value = await self._value(
            "simulateTransaction",
            [
                base64.b64encode(wire_transaction(message)).decode("ascii"),
                {
                    "encoding": "base64",
                    "commitment": "confirmed",
                    "sigVerify": False,
                    "replaceRecentBlockhash": False,
                    "accounts": {"encoding": "base64", "addresses": addresses},
                },
            ],
        )
        if not isinstance(value, dict) or "err" not in value:
            raise EffectViolation("the simulation answer has no readable outcome")
        if value["err"] is not None:
            raise EffectViolation(f"the transaction would fail on chain: {str(value['err'])[:200]}")
        after = value.get("accounts")
        if not isinstance(after, list) or len(after) != len(addresses):
            raise EffectViolation("the simulation did not return every account")
        return after

    async def send_raw(self, raw: bytes) -> str:
        result = await self._value(
            "sendTransaction",
            [
                base64.b64encode(raw).decode("ascii"),
                {"encoding": "base64", "skipPreflight": True, "maxRetries": 0},
            ],
        )
        return result if isinstance(result, str) else ""

    async def signature_status(self, signature: str) -> str | None:
        values = await self._value(
            "getSignatureStatuses", [[signature], {"searchTransactionHistory": True}]
        )
        if not isinstance(values, list) or len(values) != 1:
            return None
        entry = values[0]
        if entry is None:
            return "not_found"
        if not isinstance(entry, dict) or "err" not in entry:
            return None
        level = entry.get("confirmationStatus")
        if level not in ("confirmed", "finalized"):
            # A transaction only the leader has seen can still be dropped, failed or not.
            return "processed"
        return "failed" if entry["err"] is not None else str(level)

    async def finalized_block_height(self) -> int | None:
        height = await self._value("getBlockHeight", [{"commitment": "finalized"}])
        return height if isinstance(height, int) and not isinstance(height, bool) else None

    async def transaction(self, signature: str) -> dict[str, Any] | None:
        """The confirmed receipt document, or ``None`` while the chain does not have it."""
        document = await self.call.call(
            self.url,
            "getTransaction",
            [
                signature,
                {
                    "encoding": "json",
                    "commitment": "confirmed",
                    "maxSupportedTransactionVersion": 0,
                },
            ],
        )
        return document if isinstance(document.get("result"), dict) else None


@dataclass(frozen=True)
class _Account:
    """The parts of one account the effect check reads."""

    program: str
    lamports: int
    data: bytes

    @classmethod
    def read(cls, value: Mapping[str, Any]) -> _Account:
        program, lamports, data = value.get("owner"), value.get("lamports"), value.get("data")
        if (
            not isinstance(program, str)
            or isinstance(lamports, bool)
            or not isinstance(lamports, int)
            or not isinstance(data, list)
            or not data
            or not isinstance(data[0], str)
        ):
            raise EffectViolation("an account answer is not readable")
        try:
            return cls(program, lamports, base64.b64decode(data[0], validate=True))
        except binascii.Error:
            raise EffectViolation("an account's data is not readable") from None

    @property
    def is_token_account(self) -> bool:
        return self.program in TOKEN_PROGRAMS and len(self.data) >= _TOKEN_ACCOUNT_BYTES

    @property
    def mint(self) -> str:
        return b58encode(self.data[0:32])

    @property
    def holder(self) -> str:
        return b58encode(self.data[32:64])

    @property
    def amount(self) -> int:
        return int.from_bytes(self.data[64:72], "little")

    @property
    def control(self) -> bytes:
        """Everything but the balance: mint, holder, delegate, state and close authority."""
        return self.data[0:64] + self.data[72:_TOKEN_ACCOUNT_BYTES]


@dataclass(frozen=True)
class SolanaEffectSimulation:
    """Refuse bytes whose effect on the wallet is not the approved trade.

    The wallet is read, the bytes are simulated, and the wallet is read again: a balance
    that moved underneath would hide part of the effect, so it refuses. Beyond the
    balances, no account the wallet holds may change hands, gain a delegate or a closer,
    and the wallet itself must stay a plain account it controls.
    """

    rpc: SolanaRpc
    max_priority_fee_lamports: int = 0

    async def simulate(self, approved: ApprovedIntent, raw: bytes) -> dict[str, Any]:
        wallet = approved.recipient
        in_mint, out_mint = swap_mints(approved)
        swap = read_swap(
            raw,
            wallet=wallet,
            in_mint=in_mint,
            out_mint=out_mint,
            max_priority_fee_lamports=self.max_priority_fee_lamports,
        )
        tables = await self._tables(raw, wallet)
        message = decode_message(raw, wallet=wallet, lookup_tables=tables)
        keys = sorted({*message.resolved_keys, wallet})
        mints = sorted({in_mint, out_mint})
        before = await self.rpc.accounts([*keys, *(mint for mint in mints if mint not in keys)])
        decimals = {mint: _mint_decimals(before[mint]) for mint in mints}

        tracked: list[str] = [wallet]
        for key in keys:
            value = before[key]
            if key == wallet:
                continue
            if value is None:
                tracked.append(key)
                continue
            account = _Account.read(value)
            if account.is_token_account and account.holder == wallet:
                tracked.append(key)
        after = dict(zip(tracked, await self.rpc.simulate(raw, tracked), strict=True))
        again = await self.rpc.accounts(tracked)
        if any(_moved(before[key], again[key]) for key in tracked):
            raise EffectViolation("the wallet changed while the transaction was simulated")

        diffs, rent = self._diffs(wallet, tracked, before, after)
        effect = wallet_effect(
            diffs,
            wallet=wallet,
            in_mint=in_mint,
            out_mint=out_mint,
            in_decimals=decimals[in_mint],
            out_decimals=decimals[out_mint],
            fee_lamports=BASE_FEE_LAMPORTS,
            priority_fee_lamports=swap.priority_fee_lamports,
        )
        # The rent is what the new accounts actually hold: it stays the wallet's.
        effect = replace(effect, rent_lamports=rent)
        check_effect(
            effect,
            max_in_raw=to_raw(approved.amount, decimals[in_mint]),
            min_out_raw=to_raw(approved.min_out, decimals[out_mint]),
            max_priority_fee_lamports=self.max_priority_fee_lamports,
        )
        return {
            "ok": True,
            "spent_raw": effect.spent_raw,
            "received_raw": effect.received_raw,
            "sol_delta_lamports": effect.sol_delta_lamports,
            "rent_lamports": rent,
        }

    async def _tables(self, raw: bytes, wallet: str) -> dict[str, LookupTable]:
        """Read the lookup tables the message points at."""
        wanted = _RecordingTables()
        decode_message(raw, wallet=wallet, lookup_tables=wanted)
        if not wanted.asked:
            return {}
        found = await self.rpc.accounts(wanted.asked)
        tables: dict[str, LookupTable] = {}
        for address, value in found.items():
            if value is None:
                raise EffectViolation("a lookup table the message needs does not exist")
            account = _Account.read(value)
            body = account.data[_TABLE_HEADER:]
            if account.program != LOOKUP_TABLE_PROGRAM or len(body) % 32:
                raise EffectViolation("a lookup table is not readable")
            tables[address] = LookupTable(
                address, tuple(body[at : at + 32] for at in range(0, len(body), 32))
            )
        return tables

    @staticmethod
    def _diffs(
        wallet: str,
        tracked: list[str],
        before: Mapping[str, Mapping[str, Any] | None],
        after: Mapping[str, Any],
    ) -> tuple[list[Any], int]:
        diffs: list[Any] = []
        rent = 0
        for key in tracked:
            old_value, new_value = before[key], after[key]
            if key == wallet:
                if old_value is None or not isinstance(new_value, Mapping):
                    raise EffectViolation("the wallet itself could not be read")
                old, new = _Account.read(old_value), _Account.read(new_value)
                if new.program != SYSTEM_PROGRAM or new.data:
                    raise EffectViolation("the transaction would give the wallet away")
                diffs.append(
                    {"account": key, "owner": wallet, "pre": old.lamports, "post": new.lamports}
                )
                continue
            new_account = _Account.read(new_value) if isinstance(new_value, Mapping) else None
            if old_value is None:
                if new_account is None or not new_account.is_token_account:
                    continue
                if new_account.holder != wallet:
                    continue
                if new_account.data[72:76] != bytes(4) or new_account.data[129:133] != bytes(4):
                    raise EffectViolation("a new account answers to somebody else")
                rent += new_account.lamports
                pre = 0
            else:
                held = _Account.read(old_value)
                if new_account is None or new_account.control != held.control:
                    raise EffectViolation("the transaction changes who controls an account")
                pre = held.amount
            diffs.append(
                {
                    "account": key,
                    "owner": wallet,
                    "mint": new_account.mint,
                    "pre": pre,
                    "post": new_account.amount,
                }
            )
        return diffs, rent


class _RecordingTables(dict[str, LookupTable]):
    """Notes which tables a message asks for; its placeholder keys are never used."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    def get(self, key: str, default: object = None) -> LookupTable:
        self.asked.append(key)
        return LookupTable(key, tuple(bytes(32) for _ in range(256)))


def _moved(before: Mapping[str, Any] | None, again: Mapping[str, Any] | None) -> bool:
    if before is None or again is None:
        return before is not again
    return _Account.read(before) != _Account.read(again)


def _mint_decimals(value: Mapping[str, Any] | None) -> int:
    account = None if value is None else _Account.read(value)
    if (
        account is None
        or account.program not in TOKEN_PROGRAMS
        or len(account.data) <= _MINT_DECIMALS_AT
    ):
        raise EffectViolation("a token's decimals could not be read from the chain")
    return account.data[_MINT_DECIMALS_AT]


@dataclass(frozen=True)
class LiveTxStatus:
    """What the chain proves about one broadcast: the shape the reconciler reads."""

    state: Literal["filled", "not_found", "unknown"]
    fill: Fill | None = None


@dataclass(frozen=True)
class _OpenQuote:
    quote: Quote
    token_decimals: int


@dataclass
class JupiterLiveVenue:
    """One wallet's live swaps on Solana, settled in USDC. It holds no key.

    SOL itself trades as its token account, never as native lamports, so every order moves
    exactly two token balances and the network fee stays a separate cost.
    """

    client: JupiterClient
    rpc: SolanaRpc
    wallet: str
    max_priority_fee_lamports: int = 0
    slippage_bps: int = 50
    resend_seconds: float = 2.0
    receipt_attempts: int = 15
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    cluster: str = SOLANA_CLUSTER
    _quotes: OrderedDict[str, _OpenQuote] = field(default_factory=OrderedDict, repr=False)
    _builds: OrderedDict[bytes, tuple[int, int]] = field(default_factory=OrderedDict, repr=False)

    def __post_init__(self) -> None:
        if len(b58decode(self.wallet)) != 32:
            raise ValueError("a live venue needs the wallet's address")
        if self.max_priority_fee_lamports < 0 or not 0 < self.slippage_bps <= 10_000:
            raise ValueError("a live venue needs a fee cap and a slippage in range")

    async def usdc_balance(self) -> Decimal | None:
        """The wallet's settled USDC, or ``None`` when it holds no USDC account."""
        address = associated_token_account(self.wallet, USDC_MINT)
        value = (await self.rpc.accounts([address]))[address]
        if value is None:
            return None
        account = _Account.read(value)
        if not account.is_token_account or account.holder != self.wallet:
            raise LiveVenueRefused("NO_QUOTE", "the wallet's USDC account is not readable")
        return Decimal(account.amount).scaleb(-USDC_DECIMALS)

    # -- pricing -----------------------------------------------------------------------

    async def _sol_price(self) -> Decimal:
        """SOL in USD from the same venue; the network fee is unknown without it."""
        raw = await self.client.quote_exact_in(
            input_mint=SOL_MINT, output_mint=USDC_MINT, amount_raw=100_000_000
        )
        price = Decimal(int(str(raw.get("outAmount")))).scaleb(-USDC_DECIMALS) * 10
        if price <= 0:
            raise LiveVenueRefused("NO_QUOTE", "SOL has no price")
        return price

    async def quote(self, intent: Intent) -> Quote:
        if intent.chain != SOLANA_CHAIN or intent.token_address == USDC_MINT:
            raise LiveVenueRefused("NO_QUOTE", "this venue trades Solana tokens against USDC")
        quote, in_decimals, out_decimals = await self.client.quote_paper(
            token_address=intent.token_address,
            side=intent.side,
            amount_usd=intent.amount_usd,
            quantity=intent.quantity,
            slippage_bps=self.slippage_bps,
        )
        if quote.min_amount_out is None or quote.min_amount_out <= 0:
            raise LiveVenueRefused("NO_QUOTE", "the route publishes no minimum")
        lamports = Decimal(BASE_FEE_LAMPORTS + self.max_priority_fee_lamports)
        priced = replace(
            quote, network_fee_usd=exact_product(lamports / _LAMPORTS, await self._sol_price())
        )
        self._quotes[intent.key] = _OpenQuote(
            priced, out_decimals if intent.side == "buy" else in_decimals
        )
        self._quotes.move_to_end(intent.key)
        while len(self._quotes) > _MAX_OPEN_QUOTES:
            self._quotes.popitem(last=False)
        return priced

    # -- building and reading back -----------------------------------------------------

    async def prepare(self, approved: ApprovedIntent) -> bytes:
        """The unsigned message for the quote this approval was priced from."""
        opened = self._quotes.get(approved.idempotency_key)
        if opened is None or approved.recipient != self.wallet:
            raise LiveVenueRefused("NO_QUOTE", "no open quote matches this approval")
        ensure_quote_fresh(opened.quote, max_age_seconds=_QUOTE_MAX_AGE_SECONDS)
        ensure_quote_matches_payload(opened.quote)
        build = await self.client.build_swap(
            opened.quote,
            user_public_key=self.wallet,
            wrap_and_unwrap_sol=False,
            max_priority_fee_lamports=self.max_priority_fee_lamports,
        )
        if build.last_valid_block_height is None:
            raise LiveVenueRefused("NO_QUOTE", "the build names no expiry height")
        try:
            transaction = base64.b64decode(build.transaction, validate=True)
        except binascii.Error:
            raise LiveVenueRefused("NO_QUOTE", "the build is not readable") from None
        message = message_from_transaction(transaction)
        self._builds[message] = (opened.token_decimals, build.last_valid_block_height)
        while len(self._builds) > _MAX_OPEN_QUOTES:
            self._builds.popitem(last=False)
        return message

    def decode(
        self, raw: bytes, approved: ApprovedIntent, *, token_decimals: int | None = None
    ) -> PreparedTransaction:
        """Bind the bytes this venue built; bytes it did not build have no known expiry."""
        decimals, height = self._builds.get(raw, (None, None))
        if height is None:
            raise SolanaSwapRefused(TRANSACTION_BUILD_FAILED, "these bytes were not built here")
        return bind_swap(
            raw,
            approved,
            token_decimals=decimals,
            max_priority_fee_lamports=self.max_priority_fee_lamports,
            last_valid_block_height=height,
        )

    def transaction_id(self, signature: bytes) -> str:
        return transaction_signature(signature)

    # -- settling ----------------------------------------------------------------------

    async def submit(self, order: Order, signed: SignedTransaction | None = None) -> Fill:
        """Send the same signed bytes until they settle, then read what they did."""
        if signed is None or signed.last_valid_block_height is None or not signed.transaction_id:
            raise LiveVenueRefused("VENUE_ERROR", "a live order needs signed, expiring bytes")
        signature = signed.transaction_id
        result = await resend_until_settled(
            sender=self.rpc,
            reader=self.rpc,
            raw=wire_transaction(signed.raw, signed.signature),
            last_valid_block_height=signed.last_valid_block_height,
            signature=signature,
            interval=self.resend_seconds,
            sleep=self.sleep,  # type: ignore[arg-type]
        )
        if result.outcome == "expired":
            raise LiveVenueRefused("BROADCAST_EXPIRED", "the transaction can no longer land")
        if result.outcome == "unknown":
            raise LiveVenueRefused("BROADCAST_UNRESOLVED", "the chain has not settled this order")
        document = await self._receipt(signature)
        if document is None:
            raise LiveVenueRefused("BROADCAST_UNRESOLVED", "the receipt is not readable yet")
        opened = self._quotes.get(order.idempotency_key)
        if opened is None:
            raise LiveVenueRefused("BROADCAST_UNRESOLVED", "the order's quote is gone")
        buying = order.side == "buy"
        in_decimals = USDC_DECIMALS if buying else opened.token_decimals
        out_decimals = opened.token_decimals if buying else USDC_DECIMALS
        amount = order.amount_usd if buying else order.quantity
        try:
            fill = await self._fill(
                document,
                order_id=order.id,
                side=order.side,
                mint=order.token_address,
                token_decimals=opened.token_decimals,
                max_in_raw=to_raw(amount, in_decimals),
                min_out_raw=to_raw(signed.approved.min_out, out_decimals),
            )
        except ReceiptExceedsOrder as exc:
            raise LiveVenueRefused("RECEIPT_EXCEEDS_ORDER", str(exc)) from None
        self._quotes.pop(order.idempotency_key, None)
        self._builds.pop(signed.raw, None)
        return fill

    async def finalized_block_height(self) -> int | None:
        return await self.rpc.finalized_block_height()

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> LiveTxStatus:
        """What the chain proves about a claim, from its signature alone.

        A restarted process has no quote and no build, so the trade is read from the
        receipt: the wallet's USDC and exactly one other token must have moved. Anything
        less clear stays unknown.
        """
        if not transaction_digest:
            return LiveTxStatus("unknown")
        status = await self.rpc.signature_status(transaction_digest)
        if status == "not_found":
            return LiveTxStatus("not_found")
        if status not in ("confirmed", "finalized", "failed"):
            return LiveTxStatus("unknown")
        document = await self._receipt(transaction_digest)
        trade = (
            None
            if document is None
            else _trade_in(document, self.wallet, failed=status == "failed")
        )
        if document is None or trade is None:
            return LiveTxStatus("unknown")
        side, mint, decimals = trade
        fill = await self._fill(
            document,
            order_id=order_id,
            side=side,
            mint=mint,
            token_decimals=decimals,
            max_in_raw=_UNBOUNDED,
            min_out_raw=0,
        )
        return LiveTxStatus("filled", fill)

    async def _receipt(self, signature: str) -> dict[str, Any] | None:
        """The receipt can trail its own confirmation, so ask again for a short while."""
        for attempt in range(self.receipt_attempts):
            if attempt:
                await self.sleep(self.resend_seconds)
            try:
                document = await self.rpc.transaction(signature)
            except Exception:  # noqa: BLE001 - an unreadable receipt is asked for again
                continue
            if document is not None:
                return document
        return None

    async def _fill(
        self,
        document: dict[str, Any],
        *,
        order_id: str,
        side: Literal["buy", "sell"],
        mint: str,
        token_decimals: int,
        max_in_raw: int,
        min_out_raw: int,
    ) -> Fill:
        buying = side == "buy"
        sol_price = await self._sol_price()
        fill = fill_from_receipt(
            document,
            order_id=order_id,
            wallet=self.wallet,
            side=side,
            in_mint=USDC_MINT if buying else mint,
            out_mint=mint if buying else USDC_MINT,
            in_decimals=USDC_DECIMALS if buying else token_decimals,
            out_decimals=token_decimals if buying else USDC_DECIMALS,
            max_in_raw=max_in_raw,
            min_out_raw=min_out_raw,
            out_price_usd=Decimal(1),
            sol_price_usd=sol_price,
            in_price_usd=Decimal(1) if buying else None,
            max_sol_loss_lamports=_created_rent(document, self.wallet),
        )
        if fill.status == "rejected":
            return fill
        rent = _created_rent(document, self.wallet)
        return replace(
            fill,
            fee_usd=fill.fee_usd + exact_product(Decimal(rent) / _LAMPORTS, sol_price),
            receipt={
                **fill.receipt,
                "venue": "jupiter",
                "mint": mint,
                "rent_lamports": rent,
                "sol_price_usd": str(sol_price),
            },
        )


def _token_rows(document: Mapping[str, Any], name: str, wallet: str) -> list[Mapping[str, Any]]:
    meta = document["result"].get("meta")
    rows = meta.get(name) if isinstance(meta, Mapping) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, Mapping) and row.get("owner") == wallet]


def _created_rent(document: Mapping[str, Any], wallet: str) -> int:
    """What the accounts this transaction opened for the wallet now hold in lamports."""
    before = {row.get("accountIndex") for row in _token_rows(document, "preTokenBalances", wallet)}
    balances = document["result"]["meta"].get("postBalances", [])
    opened = 0
    for row in _token_rows(document, "postTokenBalances", wallet):
        index = row.get("accountIndex")
        if index in before or not isinstance(index, int) or not 0 <= index < len(balances):
            continue
        opened += int(balances[index])
    return opened


def _trade_in(
    document: Mapping[str, Any], wallet: str, *, failed: bool
) -> tuple[Literal["buy", "sell"], str, int] | None:
    """``(side, token, decimals)`` a receipt shows, or ``None`` when it is not one swap."""
    totals: dict[str, int] = {}
    decimals: dict[str, int] = {}
    for name, sign in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for row in _token_rows(document, name, wallet):
            mint, amount = row.get("mint"), row.get("uiTokenAmount")
            if not isinstance(mint, str) or not isinstance(amount, Mapping):
                return None
            raw, places = amount.get("amount"), amount.get("decimals")
            if not isinstance(raw, str) or not raw.isdigit() or not isinstance(places, int):
                return None
            totals[mint] = totals.get(mint, 0) + sign * int(raw)
            decimals[mint] = places
    if failed:
        # Nothing traded; the side and token are placeholders on an unbookable receipt.
        return "buy", SOL_MINT, 9
    moved = [mint for mint, delta in totals.items() if delta]
    others = [mint for mint in moved if mint != USDC_MINT]
    if USDC_MINT not in moved or len(others) != 1:
        return None
    side: Literal["buy", "sell"] = "buy" if totals[USDC_MINT] < 0 else "sell"
    if (totals[others[0]] > 0) != (side == "buy"):
        return None
    return side, others[0], decimals[others[0]]


__all__ = [
    "JupiterLiveVenue",
    "LiveTxStatus",
    "LiveVenueRefused",
    "SolanaEffectSimulation",
    "SolanaRpc",
]

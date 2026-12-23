# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Solana chain in memory: real account layouts, real signatures, real receipt shapes.

It answers the JSON-RPC methods the live venue uses and runs exactly one kind of
transaction, the Jupiter swap the fake aggregator builds. A signature is checked against
the message with ed25519, so a wrong signing payload fails here as it would on chain.
Every key is generated for one test run. Nothing here opens a socket.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from ezchain_adapters.chains.solana import (
    LookupTable,
    b58decode,
    b58encode,
    build_solana_v0_message,
    decode_solana_v0,
)
from ezchain_adapters.chains.solana_live import LOOKUP_TABLE_PROGRAM
from ezchain_adapters.chains.solana_swap import (
    ATA_PROGRAM,
    COMPUTE_BUDGET_PROGRAM,
    JUPITER_PROGRAM,
    SYSTEM_PROGRAM,
    TOKEN_PROGRAM,
    USDC_MINT,
    associated_token_account,
)
from ezchain_adapters.jupiter import SOL_MINT

TOKEN = b58encode(b"\x21" * 32)
OTHER_TOKEN = b58encode(b"\x23" * 32)
POOL = b58encode(b"\x31" * 32)
TABLE = b58encode(b"\x41" * 32)
STRANGER = b58encode(b"\x51" * 32)
BLOCKHASH = b"\x61" * 32
RENT = 2_039_280
TOKEN_DECIMALS = 9
SOL_USD = 150


def token_account(mint: str, owner: str, amount: int, *, delegate: str | None = None) -> bytes:
    data = bytearray(165)
    data[0:32] = b58decode(mint)
    data[32:64] = b58decode(owner)
    data[64:72] = amount.to_bytes(8, "little")
    if delegate is not None:
        data[72:76] = (1).to_bytes(4, "little")
        data[76:108] = b58decode(delegate)
    data[108] = 1
    return bytes(data)


def mint_account(decimals: int) -> bytes:
    data = bytearray(82)
    data[44] = decimals
    data[45] = 1
    return bytes(data)


@dataclass
class Account:
    program: str
    lamports: int
    data: bytes = b""

    def answer(self) -> dict[str, Any]:
        return {
            "owner": self.program,
            "lamports": self.lamports,
            "data": [base64.b64encode(self.data).decode(), "base64"],
            "executable": False,
            "rentEpoch": 0,
        }


def swap_data(in_raw: int, out_raw: int, slippage_bps: int, *, platform_fee: int = 0) -> bytes:
    return (
        bytes.fromhex("e517cb977ae3ad2a")
        + bytes.fromhex("010000001c01640001")
        + in_raw.to_bytes(8, "little")
        + out_raw.to_bytes(8, "little")
        + slippage_bps.to_bytes(2, "little")
        + bytes((platform_fee,))
    )


def swap_message(
    wallet: str,
    *,
    in_mint: str,
    out_mint: str,
    in_raw: int,
    out_raw: int,
    slippage_bps: int = 50,
    unit_price: int = 0,
    platform_fee: int = 0,
    source: str | None = None,
    destination: str | None = None,
    explicit_destination: str = JUPITER_PROGRAM,
    also_names: tuple[str, ...] = (),
    extra: tuple[tuple[str, tuple[str, ...], bytes], ...] = (),
) -> bytes:
    """The message Jupiter builds for this swap, with the pool behind a lookup table."""
    source = source or associated_token_account(wallet, in_mint)
    destination = destination or associated_token_account(wallet, out_mint)
    keys = [wallet, source, destination, *also_names]
    readonly = [
        COMPUTE_BUDGET_PROGRAM,
        ATA_PROGRAM,
        JUPITER_PROGRAM,
        TOKEN_PROGRAM,
        SYSTEM_PROGRAM,
        out_mint,
    ]
    for program, accounts, _ in extra:
        for key in (program, *accounts):
            if key not in keys and key not in readonly:
                readonly.append(key)
    if explicit_destination not in (*keys, *readonly):
        readonly.append(explicit_destination)
    static = [*keys, *readonly]
    at = {key: index for index, key in enumerate(static)}
    pool = len(static)
    instructions = [
        (at[COMPUTE_BUDGET_PROGRAM], (), b"\x02" + (400_000).to_bytes(4, "little")),
        (at[COMPUTE_BUDGET_PROGRAM], (), b"\x03" + unit_price.to_bytes(8, "little")),
        (
            at[ATA_PROGRAM],
            (0, 2, 0, at[out_mint], at[SYSTEM_PROGRAM], at[TOKEN_PROGRAM]),
            b"\x01",
        ),
        *(
            (at[program], tuple(at[key] for key in accounts), data)
            for program, accounts, data in extra
        ),
        (
            at[JUPITER_PROGRAM],
            (
                at[TOKEN_PROGRAM],
                0,
                1,
                2,
                at[explicit_destination],
                at[out_mint],
                at[JUPITER_PROGRAM],
                at[JUPITER_PROGRAM],
                at[JUPITER_PROGRAM],
                pool,
                *(at[key] for key in also_names),
            ),
            swap_data(in_raw, out_raw, slippage_bps, platform_fee=platform_fee),
        ),
    ]
    return build_solana_v0_message(
        header=(1, 0, len(readonly)),
        static_keys=tuple(b58decode(key) for key in static),
        blockhash=BLOCKHASH,
        instructions=tuple(instructions),
        lookups=((b58decode(TABLE), (0,), ()),),
    )[1:]


@dataclass
class SolanaChain:
    """The chain's accounts, its height, and what it has settled."""

    wallet: str
    usdc: int = 500_000_000
    tokens: int = 0
    height: int = 1_000
    price: Decimal = Decimal("2")
    # Multiplies what the swap really pays out: a worse fill than quoted is below 1.
    fill_ratio: Decimal = Decimal("1")
    accounts: dict[str, Account] = field(default_factory=dict)
    settled: dict[str, dict[str, Any]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    sent: list[bytes] = field(default_factory=list)
    # What a hostile route also does, applied to the account map after the swap.
    also: Any = None
    # Chain behaviour: "land", "drop" (never lands) or "revert" (lands and fails).
    mode: str = "land"
    # Sends that fail before the chain sees them.
    send_errors: int = 0
    # What the last transaction cost its payer in network fees.
    fee: int = 0

    def __post_init__(self) -> None:
        self.accounts = {
            self.wallet: Account(SYSTEM_PROGRAM, 1_000_000_000),
            associated_token_account(self.wallet, USDC_MINT): Account(
                TOKEN_PROGRAM, RENT, token_account(USDC_MINT, self.wallet, self.usdc)
            ),
            USDC_MINT: Account(TOKEN_PROGRAM, RENT, mint_account(6)),
            TOKEN: Account(TOKEN_PROGRAM, RENT, mint_account(TOKEN_DECIMALS)),
            POOL: Account(TOKEN_PROGRAM, RENT, token_account(TOKEN, STRANGER, 10**15)),
            TABLE: Account(LOOKUP_TABLE_PROGRAM, RENT, bytes(56) + b58decode(POOL)),
        }
        if self.tokens:
            self.accounts[associated_token_account(self.wallet, TOKEN)] = Account(
                TOKEN_PROGRAM, RENT, token_account(TOKEN, self.wallet, self.tokens)
            )

    # -- running a transaction ---------------------------------------------------------

    def _amount(self, key: str) -> int:
        account = self.accounts.get(key)
        return 0 if account is None else int.from_bytes(account.data[64:72], "little")

    def run(self, message: bytes) -> dict[str, Account]:
        """The accounts after this message, without changing the chain."""
        decoded = decode_solana_v0(
            b"\x00" + message,
            lookup_tables={TABLE: LookupTable(TABLE, (b58decode(POOL),))},
        )
        after = {key: Account(a.program, a.lamports, a.data) for key, a in self.accounts.items()}
        self.fee = 5_000
        for program, accounts, data in decoded.instructions:
            named = [decoded.resolved_keys[index] for index in accounts]
            if program == COMPUTE_BUDGET_PROGRAM and data[0] == 3:
                price = int.from_bytes(data[1:], "little")
                self.fee += -(-400_000 * price // 1_000_000)
            elif program == ATA_PROGRAM and named[1] not in after:
                after[named[1]] = Account(TOKEN_PROGRAM, RENT, token_account(named[3], named[2], 0))
                after[self.wallet].lamports -= RENT
            elif program == JUPITER_PROGRAM:
                spent = int.from_bytes(data[-19:-11], "little")
                paid = int(int.from_bytes(data[-11:-3], "little") * self.fill_ratio)
                self._add(after, named[2], -spent)
                self._add(after, named[3], paid)
        after[self.wallet].lamports -= self.fee
        if self.also is not None:
            self.also(after)
        return after

    @staticmethod
    def _add(accounts: dict[str, Account], key: str, change: int) -> None:
        data = bytearray(accounts[key].data)
        amount = int.from_bytes(data[64:72], "little") + change
        assert amount >= 0, "the chain would refuse this transfer"
        data[64:72] = amount.to_bytes(8, "little")
        accounts[key].data = bytes(data)

    # -- JSON-RPC ----------------------------------------------------------------------

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]:
        self.calls.append(method)
        answer = getattr(self, f"rpc_{method}")(*params)
        return {"jsonrpc": "2.0", "id": 1, "result": answer}

    def rpc_getMultipleAccounts(self, keys: list[str], _: Any) -> dict[str, Any]:  # noqa: N802
        return {
            "context": {"slot": self.height},
            "value": [
                self.accounts[key].answer() if key in self.accounts else None for key in keys
            ],
        }

    def rpc_simulateTransaction(self, raw: str, options: Any) -> dict[str, Any]:  # noqa: N802
        after = self.run(base64.b64decode(raw)[65:])
        return {
            "context": {"slot": self.height},
            "value": {
                "err": None,
                "logs": [],
                "accounts": [
                    after[key].answer() if key in after else None
                    for key in options["accounts"]["addresses"]
                ],
            },
        }

    def rpc_getBlockHeight(self, _: Any) -> int:  # noqa: N802
        return self.height

    def rpc_sendTransaction(self, raw: str, options: Any) -> str:  # noqa: N802
        assert options["skipPreflight"] is True and options["maxRetries"] == 0
        wire = base64.b64decode(raw)
        self.sent.append(wire)
        if self.send_errors > 0:
            self.send_errors -= 1
            raise RuntimeError("the node did not answer")
        signature, message = wire[1:65], wire[65:]
        try:
            Ed25519PublicKey.from_public_bytes(b58decode(self.wallet)).verify(signature, message)
        except InvalidSignature:
            raise RuntimeError("signature verification failure") from None
        name = b58encode(signature)
        if self.mode != "drop" and name not in self.settled:
            self._settle(name, message)
        return name

    def _settle(self, name: str, message: bytes) -> None:
        decoded = decode_solana_v0(
            b"\x00" + message, lookup_tables={TABLE: LookupTable(TABLE, (b58decode(POOL),))}
        )
        before = self.accounts
        after = self.run(message)
        failed = self.mode == "revert"
        if failed:
            after = {key: Account(a.program, a.lamports, a.data) for key, a in before.items()}
            after[self.wallet].lamports -= self.fee
        keys = list(decoded.resolved_keys)
        # A real transaction names every account it changes, so the receipt lists them too.
        keys += [key for key in after if key not in keys and after[key] != before.get(key)]

        def balances(state: dict[str, Account]) -> list[dict[str, Any]]:
            rows = []
            for index, key in enumerate(keys):
                account = state.get(key)
                if account is None or len(account.data) != 165:
                    continue
                mint = b58encode(account.data[0:32])
                rows.append(
                    {
                        "accountIndex": index,
                        "mint": mint,
                        "owner": b58encode(account.data[32:64]),
                        "uiTokenAmount": {
                            "amount": str(int.from_bytes(account.data[64:72], "little")),
                            "decimals": 6 if mint == USDC_MINT else TOKEN_DECIMALS,
                        },
                    }
                )
            return rows

        def lamports(state: dict[str, Account]) -> list[int]:
            return [state[key].lamports if key in state else 0 for key in keys]

        self.settled[name] = {
            "slot": self.height,
            "meta": {
                "err": {"InstructionError": [4, "Custom"]} if failed else None,
                # As on the real chain, the receipt's fee includes the priority fee.
                "fee": self.fee,
                "preBalances": lamports(before),
                "postBalances": lamports(after),
                "preTokenBalances": balances(before),
                "postTokenBalances": balances(after),
            },
            "transaction": {
                "signatures": [name],
                "message": {"accountKeys": list(decoded.static_keys)},
            },
        }
        self.accounts = after

    def rpc_getSignatureStatuses(self, names: list[str], options: Any) -> dict[str, Any]:  # noqa: N802
        assert options["searchTransactionHistory"] is True
        rows = []
        for name in names:
            found = self.settled.get(name)
            rows.append(
                None
                if found is None
                else {"err": found["meta"]["err"], "confirmationStatus": "confirmed"}
            )
        return {"context": {"slot": self.height}, "value": rows}

    def rpc_getTransaction(self, name: str, options: Any) -> dict[str, Any] | None:  # noqa: N802
        assert options["maxSupportedTransactionVersion"] == 0
        return self.settled.get(name)


@dataclass
class Aggregator:
    """The quote and build endpoints, answering for :class:`SolanaChain`."""

    chain: SolanaChain
    build_overrides: dict[str, Any] = field(default_factory=dict)
    swap_bodies: list[dict[str, Any]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json=[{"id": TOKEN, "decimals": TOKEN_DECIMALS}])
        if request.url.path.endswith("/quote"):
            return httpx.Response(200, json=self._quote(dict(request.url.params)))
        body = json.loads(request.content)
        self.swap_bodies.append(body)
        quoted = body["quoteResponse"]
        values: dict[str, Any] = {
            "in_mint": quoted["inputMint"],
            "out_mint": quoted["outputMint"],
            "in_raw": int(quoted["inAmount"]),
            "out_raw": int(quoted["outAmount"]),
            "slippage_bps": quoted["slippageBps"],
        }
        values.update(self.build_overrides)
        message = swap_message(self.chain.wallet, **values)
        return httpx.Response(
            200,
            json={
                "swapTransaction": base64.b64encode(b"\x01" + bytes(64) + message).decode(),
                "lastValidBlockHeight": self.chain.height + 150,
                "prioritizationFeeLamports": 0,
                "simulationError": None,
            },
        )

    def _quote(self, params: dict[str, str]) -> dict[str, Any]:
        amount = int(params["amount"])
        if params["inputMint"] == SOL_MINT:
            out = amount * SOL_USD // 1_000
        elif params["inputMint"] == USDC_MINT:
            out = int(Decimal(amount) * 1_000 / self.chain.price)
        else:
            out = int(Decimal(amount) * self.chain.price / 1_000)
        slippage = int(params["slippageBps"])
        return {
            "inputMint": params["inputMint"],
            "outputMint": params["outputMint"],
            "inAmount": str(amount),
            "outAmount": str(out),
            "otherAmountThreshold": str(-(-out * (10_000 - slippage) // 10_000)),
            "swapMode": "ExactIn",
            "slippageBps": slippage,
            "priceImpactPct": "0",
            "routePlan": [{"swapInfo": {"label": "Test"}, "percent": 100}],
        }


def new_wallet() -> tuple[str, Ed25519PrivateKey]:
    """A key made for one test run; it is never written anywhere."""
    key = Ed25519PrivateKey.generate()
    return b58encode(key.public_key().public_bytes_raw()), key

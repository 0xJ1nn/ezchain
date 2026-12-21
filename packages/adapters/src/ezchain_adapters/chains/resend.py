# SPDX-License-Identifier: AGPL-3.0-or-later
"""Re-send one signed transaction until it confirms or its blockhash expires (ADR-0060 §3).

The bytes are signed once. This loop sends *those same bytes* again every ``interval``
seconds and never re-signs: a second signature over a re-built transaction could be a
second order. It stops on the first of:

* the status read says ``confirmed`` (or ``failed``: the chain settled it, errored);
* the chain's finalized block height passes the transaction's ``last_valid_block_height``
  *and* the status read after it answers an explicit ``not_found``: only then can the
  transaction never land, which is the one case where "no answer" is proof. The height
  alone is not proof -- a transaction that landed in the last valid block is still
  confirmable -- so a confirmed status there is confirmed.

An RPC error or an unknown status is not either of those: the loop keeps going to the
expiry, and the caller keeps the claim pending. When the attempt budget runs out without
proof of expiry the outcome is ``unknown``, never ``expired``. Amounts, keys and
signatures are opaque bytes here; nothing is parsed, logged or stored.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

Outcome = Literal["confirmed", "failed", "expired", "unknown"]


@runtime_checkable
class SignatureStatusReader(Protocol):
    """What the broadcaster needs from a chain: a status and the finalized height."""

    async def signature_status(self, signature: str) -> str | None:
        """``processed``, ``confirmed``, ``finalized``, ``failed``, ``not_found`` or ``None``.

        ``not_found`` is the chain's explicit "no such signature"; ``None`` is an
        unreadable or unknown answer and is never treated as ``not_found``.
        """

    async def finalized_block_height(self) -> int | None:
        """The chain's finalized block height, or ``None`` when it cannot be read."""


@runtime_checkable
class SameBytesSender(Protocol):
    """Send exactly these bytes (the venue's raw call). It must not rebuild them."""

    async def send_raw(self, raw: bytes) -> str:
        """Send the bytes and return the transaction signature."""


@dataclass(frozen=True)
class ResendResult:
    outcome: Outcome
    attempts: int
    signature: str
    detail: str = ""


async def resend_until_settled(
    *,
    sender: SameBytesSender,
    reader: SignatureStatusReader,
    raw: bytes,
    last_valid_block_height: int,
    signature: str = "",
    interval: float = 2.0,
    sleep: Callable[[float], asyncio.Future[None]] | None = None,
    max_attempts: int = 1000,
) -> ResendResult:
    """Send ``raw`` repeatedly until it settles or expires. Never re-signs.

    ``signature`` is the signature of ``raw`` when the caller already knows it; otherwise
    the first send's answer names it. ``sleep`` is injected so a test runs the loop
    without waiting.
    """
    if not raw:
        raise ValueError("nothing to broadcast")
    if last_valid_block_height < 0:
        raise ValueError("an expiry height cannot be negative")
    if interval <= 0 or max_attempts < 1:
        raise ValueError("a resend loop needs a positive interval and one attempt")
    wait = sleep or asyncio.sleep
    known = signature
    attempts = 0
    last_detail = ""

    async def height() -> int | None:
        # An unreadable height is unknown, never an expiry: the loop keeps going.
        try:
            return await reader.finalized_block_height()
        except Exception as exc:  # noqa: BLE001 - a venue error is not a settled answer
            nonlocal last_detail
            last_detail = f"height error: {type(exc).__name__}"
            return None

    async def status_of() -> str | None:
        nonlocal last_detail
        try:
            return await reader.signature_status(known)
        except Exception as exc:  # noqa: BLE001 - a venue error is not a settled answer
            last_detail = f"status error: {type(exc).__name__}"
            return None

    async def settled_or_expired() -> ResendResult | None:
        """Prove the transaction dead only by height, then an explicit not-found.

        A height past the validity window only means the transaction *can* no longer
        land; a transaction that landed in the last valid block still has a status.
        So the status is read again after the height: confirmed is confirmed,
        ``not_found`` is expiry, and an error or ambiguous answer is unknown.
        """
        nonlocal last_detail
        finalized = await height()
        if finalized is None or finalized <= last_valid_block_height:
            return None
        if not known:
            last_detail = "no signature to prove expiry"
            return ResendResult("unknown", attempts, known, last_detail)
        status = await status_of()
        if status in ("confirmed", "finalized"):
            return ResendResult("confirmed", attempts, known, status)
        if status == "not_found":
            return ResendResult("expired", attempts, known, "blockhash expired")
        if status is not None:
            last_detail = status
        return ResendResult("unknown", attempts, known, last_detail or "expiry unproven")

    for _ in range(max_attempts):
        settled = await settled_or_expired()
        if settled is not None:
            return settled
        try:
            sent = await sender.send_raw(raw)
        except Exception as exc:  # noqa: BLE001 - a venue error is not a settled answer
            last_detail = f"send error: {type(exc).__name__}"
        else:
            attempts += 1
            if not known:
                known = sent
            elif sent and sent != known:
                # The same bytes must have the same signature; a different one is a
                # different transaction, but the bytes first sent may still land, so
                # the claim stays pending rather than resolving as failed.
                return ResendResult("unknown", attempts, known, "signature mismatch")
        if known:
            status = await status_of()
            if status in ("confirmed", "finalized"):
                return ResendResult("confirmed", attempts, known, status)
            if status == "failed":
                return ResendResult("failed", attempts, known, "the chain errored")
            if status is not None:
                last_detail = status
        settled = await settled_or_expired()
        if settled is not None:
            return settled
        await wait(interval)
    # The budget ran out without proof of expiry: the blockhash may still be valid.
    return ResendResult("unknown", attempts, known, last_detail or "attempt budget spent")


__all__ = [
    "Outcome",
    "ResendResult",
    "SameBytesSender",
    "SignatureStatusReader",
    "resend_until_settled",
]

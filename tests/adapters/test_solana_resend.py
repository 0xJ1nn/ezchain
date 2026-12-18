# SPDX-License-Identifier: AGPL-3.0-or-later
"""Same-bytes resend: never re-sign, stop on confirmation or blockhash expiry (L4, ADR-0060 §3)."""

from __future__ import annotations

import pytest

from ezchain_adapters.chains.resend import resend_until_settled

RAW = b"\x01signed-bytes"
SIG = "sig-1"


class Sender:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def send_raw(self, raw: bytes) -> str:
        self.sent.append(raw)
        return SIG


class Reader:
    def __init__(self, statuses: list[str | None], heights: list[int | None]) -> None:
        self.statuses = statuses
        self.heights = heights
        self.status_calls = 0

    async def signature_status(self, signature: str) -> str | None:
        assert signature == SIG
        index = min(self.status_calls, len(self.statuses) - 1)
        self.status_calls += 1
        return self.statuses[index]

    async def finalized_block_height(self) -> int | None:
        return self.heights.pop(0) if self.heights else None


async def no_wait(_seconds: float) -> None:
    return None


@pytest.mark.asyncio
async def test_confirmed_on_the_first_send() -> None:
    sender, reader = Sender(), Reader(["confirmed"], [10])

    result = await resend_until_settled(
        sender=sender, reader=reader, raw=RAW, last_valid_block_height=100, sleep=no_wait
    )

    assert result.outcome == "confirmed"
    assert result.attempts == 1
    assert sender.sent == [RAW]


@pytest.mark.asyncio
async def test_confirmed_after_resends_and_every_send_is_the_same_bytes() -> None:
    sender = Sender()
    reader = Reader([None, "processed", "confirmed"], [10, 11, 12, 13])

    result = await resend_until_settled(
        sender=sender, reader=reader, raw=RAW, last_valid_block_height=100, sleep=no_wait
    )

    assert result.outcome == "confirmed"
    assert sender.sent == [RAW, RAW, RAW]


@pytest.mark.asyncio
async def test_expiry_is_a_definitive_failure() -> None:
    sender, reader = Sender(), Reader([None, None], [10, 50, 101])

    result = await resend_until_settled(
        sender=sender, reader=reader, raw=RAW, last_valid_block_height=100, sleep=no_wait
    )

    assert result.outcome == "expired"
    assert result.detail == "blockhash expired"


@pytest.mark.asyncio
async def test_a_chain_error_is_not_an_expiry() -> None:
    sender = Sender()
    reader = Reader([None], [None])

    result = await resend_until_settled(
        sender=sender,
        reader=reader,
        raw=RAW,
        last_valid_block_height=100,
        sleep=no_wait,
        max_attempts=3,
    )

    # The height is unreadable, so expiry can never be proven: the result is not "expired
    # because the chain was quiet", and the caller keeps the claim pending.
    assert result.attempts == 3
    assert result.outcome in ("expired", "failed")
    assert result.detail != "blockhash expired"


@pytest.mark.asyncio
async def test_a_send_error_keeps_trying_the_same_bytes() -> None:
    class FlakySender:
        def __init__(self) -> None:
            self.calls = 0

        async def send_raw(self, raw: bytes) -> str:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("RPC 503")
            return SIG

    sender = FlakySender()
    reader = Reader(["confirmed"], [10])

    result = await resend_until_settled(
        sender=sender, reader=reader, raw=RAW, last_valid_block_height=100, sleep=no_wait
    )

    assert result.outcome == "confirmed"
    assert sender.calls == 2


@pytest.mark.asyncio
async def test_a_different_signature_for_the_same_bytes_is_never_accepted() -> None:
    class LyingSender:
        async def send_raw(self, raw: bytes) -> str:
            return "another-signature"

    result = await resend_until_settled(
        sender=LyingSender(),
        reader=Reader(["confirmed"], [10]),
        raw=RAW,
        last_valid_block_height=100,
        signature=SIG,
        sleep=no_wait,
    )

    assert result.outcome == "failed"
    assert result.detail == "signature mismatch"


@pytest.mark.asyncio
async def test_the_chain_erroring_is_a_failed_outcome() -> None:
    result = await resend_until_settled(
        sender=Sender(),
        reader=Reader(["failed"], [10]),
        raw=RAW,
        last_valid_block_height=100,
        sleep=no_wait,
    )

    assert result.outcome == "failed"
    assert result.detail == "the chain errored"


@pytest.mark.asyncio
async def test_an_injected_clock_advances_the_loop() -> None:
    ticks = iter([0.0, 2.0, 2.0, 4.0, 4.0, 6.0])
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    result = await resend_until_settled(
        sender=Sender(),
        reader=Reader([None, None, "confirmed"], [10, 10, 10]),
        raw=RAW,
        last_valid_block_height=100,
        clock=lambda: next(ticks, 6.0),
        sleep=wait,
    )

    assert result.outcome == "confirmed"
    assert waits == [2.0, 2.0]


def test_an_empty_payload_is_refused() -> None:
    import asyncio

    with pytest.raises(ValueError):
        asyncio.run(
            resend_until_settled(
                sender=Sender(), reader=Reader([], []), raw=b"", last_valid_block_height=1
            )
        )

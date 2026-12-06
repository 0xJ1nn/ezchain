# SPDX-License-Identifier: AGPL-3.0-or-later
"""Token safety source: one named check per risk, and no pass without evidence.

The recordings under ``fixtures/goplus_*`` are trimmed GoPlus Token Security answers
captured on 2026-12-02 (Solana USDC and Base USDC). ``goplus_solana_clean_vector.json`` is a
test vector, not a recording: it exists so the ``verified`` branch is reachable with a
complete, positive evidence set.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters.ratelimit import TokenBucket
from ezchain_adapters.registry import get_chain
from ezchain_adapters.safety import (
    AGE_CHECK,
    HOLDERS_CHECK,
    LIQUIDITY_CHECK,
    LP_CHECK,
    MINT_CHECK,
    SELL_CHECK,
    TAX_CHECK,
    SafetyCheckValue,
    SafetyReport,
    SellProbe,
    TokenSafetyChecker,
    combine,
)
from ezchain_adapters.safety import BASE as GOPLUS_BASE
from ezchain_core import SourceRef

SOLANA_PATH = f"{GOPLUS_BASE}/api/v1/solana/token_security"
BASE_PATH = f"{GOPLUS_BASE}/api/v1/token_security/8453"
CLEAN_MINT = "CleanMint111111111111111111111111111111111"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


@pytest.fixture
def checker(fast_limiter: TokenBucket, clock: Any) -> TokenSafetyChecker:
    return TokenSafetyChecker(limiter=fast_limiter, clock=clock, sleep=clock.sleep)


def _names(report: Any) -> set[str]:
    return {check.name for check in report.checks}


@respx.mock
async def test_a_complete_positive_evidence_set_is_verified(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    payload = load_fixture("goplus_solana_clean_vector.json")
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "verified"
    assert report.reason == "SAFETY_VERIFIED"
    assert report.verified is True
    assert {
        MINT_CHECK,
        "freeze_authority",
        SELL_CHECK,
        TAX_CHECK,
        LP_CHECK,
        HOLDERS_CHECK,
    } <= _names(report)
    assert all(check.status == "verified" for check in report.checks)


@respx.mock
async def test_a_live_mint_authority_is_flagged_and_named(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """The recorded USDC answer carries both authorities, so it must not pass."""
    payload = load_fixture("goplus_solana_usdc.json")
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), USDC_MINT, sell_probe=SellProbe(quoted=True)
        )

    mint = next(check for check in report.checks if check.name == MINT_CHECK)
    assert report.status == "flagged"
    assert report.reason == "SAFETY_FLAGGED"
    assert mint.reason == "mint_authority_present"
    assert mint.status == "flagged"
    assert mint.observed is not None


@respx.mock
@pytest.mark.parametrize(
    ("field", "check_name", "authority", "status", "reason"),
    [
        (
            "mintable",
            MINT_CHECK,
            [{"address": "LiveMint1111"}],
            "flagged",
            "mint_authority_present",
        ),
        ("mintable", MINT_CHECK, [], "verified", "mint_authority_revoked"),
        (
            "freezable",
            "freeze_authority",
            [{"address": "LiveFreeze1111"}],
            "flagged",
            "freeze_authority_present",
        ),
        ("freezable", "freeze_authority", [], "verified", "freeze_authority_revoked"),
    ],
)
async def test_an_authority_without_a_status_is_judged_by_its_named_authorities(
    checker: TokenSafetyChecker,
    load_fixture: Callable[[str], Any],
    field: str,
    check_name: str,
    authority: list[dict[str, str]],
    status: str,
    reason: str,
) -> None:
    """A named live authority with ``status`` absent is present, never a pass (#667 review)."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    payload["result"][CLEAN_MINT][field] = {"authority": authority}
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    check = next(item for item in report.checks if item.name == check_name)
    assert check.status == status
    assert check.reason == reason
    if status == "flagged":
        assert report.status == "flagged"


@respx.mock
async def test_a_source_outage_is_unknown_with_a_reason_never_a_pass(
    checker: TokenSafetyChecker,
) -> None:
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(503))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "unknown"
    assert report.status != "verified"
    assert report.reason == "SAFETY_UNKNOWN"
    assert report.checks[0].reason == "source_unavailable"


@respx.mock
async def test_a_token_the_source_does_not_know_is_unknown(checker: TokenSafetyChecker) -> None:
    respx.get(SOLANA_PATH).mock(
        return_value=httpx.Response(200, json={"code": 1, "message": "ok", "result": {}})
    )

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "unknown"
    assert report.checks[0].reason == "unknown_token"


async def test_a_chain_the_source_cannot_check_is_unknown_without_a_request(
    checker: TokenSafetyChecker,
) -> None:
    async with checker as client:
        report = await client.check(
            get_chain("sui"), "0x2::sui::SUI", sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "unknown"
    assert report.checks[0].reason == "unsupported_chain"


@respx.mock
async def test_a_sell_route_that_does_not_exist_flags_the_row(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    payload = load_fixture("goplus_solana_clean_vector.json")
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"),
            CLEAN_MINT,
            sell_probe=SellProbe(quoted=False, reason="sell_simulation_no_route"),
        )

    sell = next(check for check in report.checks if check.name == SELL_CHECK)
    assert sell.status == "flagged"
    assert report.status == "flagged"
    assert sell.reason == "sell_simulation_no_route"


@respx.mock
async def test_no_sell_answer_is_unknown_not_a_pass(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    payload = load_fixture("goplus_solana_clean_vector.json")
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=None)
        )

    assert report.status == "unknown"
    assert report.reason == "SAFETY_UNKNOWN"


@respx.mock
async def test_a_concentrated_holder_list_is_flagged(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    payload = load_fixture("goplus_solana_clean_vector.json")
    holder = next(iter(payload["result"].values()))
    holder["holders"] = [{"account": f"whale{index}", "percent": "0.20"} for index in range(10)]
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "flagged"
    assert next(c.reason for c in report.checks if c.name == HOLDERS_CHECK) == (
        "top10_concentration"
    )


@respx.mock
async def test_unlocked_liquidity_is_flagged(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    payload = load_fixture("goplus_solana_clean_vector.json")
    holder = next(iter(payload["result"].values()))
    holder["lp_holders"] = [{"account": "lp1", "percent": "0.80", "is_locked": 0}]
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "flagged"
    assert next(c.reason for c in report.checks if c.name == LP_CHECK) == "lp_unlocked"


@respx.mock
async def test_a_solana_token_that_cannot_be_transferred_is_flagged(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """GoPlus's SVM answer has no ``is_honeypot``; ``non_transferable`` is the exit proof."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    item = next(iter(payload["result"].values()))
    item["non_transferable"] = "1"
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    honeypot = next(check for check in report.checks if check.name == "honeypot")
    assert honeypot.status == "flagged"
    assert honeypot.reason == "token_non_transferable"
    assert report.status == "flagged"
    assert report.reason == "SAFETY_FLAGGED"


@respx.mock
async def test_a_solana_token_with_frozen_default_accounts_is_flagged(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """A revoked freeze authority does not unfreeze new accounts: state ``2`` does."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    item = next(iter(payload["result"].values()))
    item["default_account_state"] = "2"
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    honeypot = next(check for check in report.checks if check.name == "honeypot")
    assert honeypot.status == "flagged"
    assert honeypot.reason == "default_account_state_frozen"
    assert report.status == "flagged"


@pytest.mark.parametrize(
    ("fixture", "chain", "path", "address", "field"),
    [
        ("goplus_base_usdc.json", "base", BASE_PATH, BASE_USDC, "is_honeypot"),
        ("goplus_solana_clean_vector.json", "solana", SOLANA_PATH, CLEAN_MINT, "non_transferable"),
    ],
)
@respx.mock
async def test_a_missing_honeypot_field_is_unknown_not_a_pass(
    fixture: str,
    chain: str,
    path: str,
    address: str,
    field: str,
    checker: TokenSafetyChecker,
    load_fixture: Callable[[str], Any],
) -> None:
    """The check is emitted whether or not the source answered the field."""
    payload = load_fixture(fixture)
    item = next(iter(payload["result"].values()))
    item.pop(field)
    respx.get(path).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(get_chain(chain), address, sell_probe=SellProbe(quoted=True))

    honeypot = next(check for check in report.checks if check.name == "honeypot")
    assert honeypot.status == "unknown"
    assert honeypot.reason == "malformed_payload"
    assert report.status != "verified"


@respx.mock
async def test_an_absent_evm_field_is_unknown_not_zero(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """The recorded Base answer has no ``is_mintable`` field, so mint authority is unknown."""
    payload = load_fixture("goplus_base_usdc.json")
    respx.get(BASE_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(get_chain("base"), BASE_USDC, sell_probe=SellProbe(quoted=True))

    mint = next(check for check in report.checks if check.name == MINT_CHECK)
    assert mint.status == "unknown"
    assert report.status == "unknown"


@respx.mock
async def test_a_transfer_tax_is_read_on_the_fraction_scale(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """GoPlus reports the tax as a fraction of one: 0.05 is 5%, inside the 5% ceiling."""
    payload = load_fixture("goplus_base_usdc.json")
    item = next(iter(payload["result"].values()))
    item["buy_tax"] = "0.05"
    item["sell_tax"] = "0.05"
    respx.get(BASE_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(get_chain("base"), BASE_USDC, sell_probe=SellProbe(quoted=True))

    tax = next(check for check in report.checks if check.name == TAX_CHECK)
    assert tax.status == "verified"
    assert tax.observed == "buy=5%, sell=5%"


@pytest.mark.parametrize(
    ("value", "observed"), [("0.06", "buy=6%, sell=6%"), ("1", "buy=100%, sell=100%")]
)
@respx.mock
async def test_a_transfer_tax_over_the_ceiling_is_flagged(
    value: str,
    observed: str,
    checker: TokenSafetyChecker,
    load_fixture: Callable[[str], Any],
) -> None:
    """A 100% sell tax is a honeypot, not one percent; the raw fraction must not pass."""
    payload = load_fixture("goplus_base_usdc.json")
    item = next(iter(payload["result"].values()))
    item["buy_tax"] = value
    item["sell_tax"] = value
    respx.get(BASE_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(get_chain("base"), BASE_USDC, sell_probe=SellProbe(quoted=True))

    tax = next(check for check in report.checks if check.name == TAX_CHECK)
    assert tax.status == "flagged"
    assert tax.reason == "transfer_tax_too_high"
    assert tax.observed == observed
    assert report.status == "flagged"


@pytest.mark.parametrize(("fee_rate", "status"), [("200", "verified"), ("600", "flagged")])
@respx.mock
async def test_a_solana_transfer_fee_is_parts_per_ten_thousand(
    fee_rate: str,
    status: str,
    checker: TokenSafetyChecker,
    load_fixture: Callable[[str], Any],
) -> None:
    """GoPlus documents the Solana fee rate in parts per ten thousand: 200 is 2%."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    item = next(iter(payload["result"].values()))
    item["transfer_fee"] = {"current_fee_rate": {"fee_rate": fee_rate}}
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    tax = next(check for check in report.checks if check.name == TAX_CHECK)
    assert tax.status == status
    assert tax.observed == f"transfer_fee={int(fee_rate) // 100}%"


@respx.mock
async def test_a_cached_answer_keeps_the_time_the_source_answered_it(
    checker: TokenSafetyChecker, clock: Any, load_fixture: Callable[[str], Any]
) -> None:
    """A cache hit is evidence from its own moment, never stamped as current."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    route = respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        first = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )
        clock.advance(120)
        second = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert route.call_count == 1
    assert second.source.observed_at == first.source.observed_at
    later = first.source.observed_at + timedelta(seconds=120)
    assert second.source.age_seconds(now=later) >= 120


async def test_evidence_older_than_the_cache_ttl_is_unknown(
    fast_limiter: TokenBucket, clock: Any, load_fixture: Callable[[str], Any]
) -> None:
    """A cache that outlives the trust window cannot make old evidence current."""
    payload = load_fixture("goplus_solana_clean_vector.json")
    checker = TokenSafetyChecker(limiter=fast_limiter, clock=clock, sleep=clock.sleep)
    stale_at = datetime.now(UTC) - timedelta(seconds=301)
    key = checker._cache_key(
        "GET", "/api/v1/solana/token_security", {"contract_addresses": CLEAN_MINT}
    )
    checker._cache.set(key, (payload, stale_at))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    assert report.status == "unknown"
    assert report.reason == "SAFETY_UNKNOWN"
    assert report.checks[0].reason == "evidence_stale"
    assert report.source.observed_at == stale_at


def test_combine_lets_a_flag_outrank_a_gap_and_a_gap_outrank_a_pass() -> None:
    flagged = SafetyCheckValue("a", "flagged", "FLAGGED")
    unknown = SafetyCheckValue("b", "unknown", "UNKNOWN")
    verified = SafetyCheckValue("c", "verified", "VERIFIED")

    assert combine((unknown, flagged)) == ("flagged", "SAFETY_FLAGGED")
    assert combine((verified, unknown)) == ("unknown", "SAFETY_UNKNOWN")
    assert combine((verified, verified)) == ("verified", "SAFETY_VERIFIED")


def test_the_report_has_the_data_source_slot_shape() -> None:
    """Owner decision §4: safety is a data-source slot, so it speaks the slot's shape."""
    from ezchain_sdk.plugin.slots.data_source import CONTRACT

    assert TokenSafetyChecker.slot == "data_source"
    value = SafetyReport(
        checks=(), source=SourceRef("goplus", "https://gopluslabs.io", datetime.now(UTC))
    ).to_sourced_value()
    assert set(value) == set(CONTRACT.shapes["value"])


def test_the_floor_checks_name_their_reason_codes() -> None:
    assert AGE_CHECK == "pair_age"
    assert LIQUIDITY_CHECK == "liquidity"


@respx.mock
async def test_an_uninitialized_solana_default_account_state_is_flagged(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """``"0"`` is Uninitialized — "it cannot perform any token operations" — not ``"1"``.

    The previous builder mapped every state that was not ``"2"`` to ``frozen=False``, so an
    uninitialized mint reached ``verified`` and was listed tradeable.
    """
    payload = load_fixture("goplus_solana_clean_vector.json")
    item = next(iter(payload["result"].values()))
    item["default_account_state"] = "0"
    item["non_transferable"] = "0"
    respx.get(SOLANA_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(
            get_chain("solana"), CLEAN_MINT, sell_probe=SellProbe(quoted=True)
        )

    honeypot = next(check for check in report.checks if check.name == "honeypot")
    assert honeypot.status == "flagged"
    assert honeypot.reason == "default_account_state_uninitialized"
    assert report.status == "flagged"
    assert report.reason == "SAFETY_FLAGGED"


@respx.mock
async def test_an_evm_answer_without_cannot_sell_all_is_not_a_pass(
    checker: TokenSafetyChecker, load_fixture: Callable[[str], Any]
) -> None:
    """The recorded Base answer leaves ``cannot_sell_all`` null; that is a half answer.

    ``is_honeypot == "0"`` alone proves nothing about the sell side, so requiring the
    second field the same way the Solana branch requires its state keeps both families on
    one rule: every field the check reads must answer "no".
    """
    payload = load_fixture("goplus_base_usdc.json")
    item = next(iter(payload["result"].values()))
    item.pop("cannot_sell_all", None)
    respx.get(BASE_PATH).mock(return_value=httpx.Response(200, json=payload))

    async with checker as client:
        report = await client.check(get_chain("base"), BASE_USDC, sell_probe=SellProbe(quoted=True))

    honeypot = next(check for check in report.checks if check.name == "honeypot")
    assert honeypot.status == "unknown"
    assert honeypot.reason == "malformed_payload"
    assert report.status != "verified"

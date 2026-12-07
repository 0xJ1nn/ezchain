# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who is billed for each role's model: the registry entry, never the credential.

A free entry is selectable with no credential and priced at zero. A keyed entry records
the credential's *name* so an operator can see which account is billed, and the ledger
keeps exactly one record per role.
"""

from __future__ import annotations

import pytest

from ezchain_harness.registry import BillingLedger, UnknownModel, billing_identifier
from ezchain_harness.secrets import provide_secret

ROLES = ("research", "strategy", "backtest", "risk-review", "setup")


def test_a_free_entry_is_selectable_without_a_credential_and_priced_at_zero() -> None:
    record = billing_identifier("research", "ollama/llama3.2")

    assert record.free
    assert record.credential_env is None
    assert record.input_per_million == 0
    assert record.output_per_million == 0


def test_a_keyed_entry_records_the_credential_name_and_never_the_key() -> None:
    with provide_secret("OPENAI_API_KEY", "TEST_ONLY_KEY_billing"):
        record = billing_identifier("strategy", "openai/gpt-4o-mini")

    assert record.credential_env == "OPENAI_API_KEY"
    assert record.free is False
    assert "TEST_ONLY_KEY_billing" not in repr(record)


def test_every_role_has_one_billed_identifier() -> None:
    ledger = BillingLedger()
    models = {
        "research": "ollama/llama3.2",
        "strategy": "openai/gpt-4o-mini",
        "backtest": "lm_studio/local-model",
        "risk-review": "anthropic/claude-sonnet-4-5",
        "setup": "opencode/hy4-flash-free",
    }
    for role, model_id in models.items():
        ledger.record(role, model_id)

    assert {record.role for record in ledger.records()} == set(ROLES)
    assert ledger.for_role("strategy").model_id == "openai/gpt-4o-mini"
    assert ledger.for_role("research").free


def test_a_role_is_recorded_once() -> None:
    ledger = BillingLedger()
    ledger.record("research", "ollama/llama3.2")

    with pytest.raises(ValueError):
        ledger.record("research", "openai/gpt-4o-mini")


def test_an_unknown_model_is_refused() -> None:
    with pytest.raises(UnknownModel):
        billing_identifier("research", "not/provider")

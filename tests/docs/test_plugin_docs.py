# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin docs are one short page per slot, with the contract, manifest and template.

Each page is checked against the code it documents, not against a second copy of the
names: the contract is the one the SDK registers, the manifest fields are the loader's
own list, and the template directory is the one the contract test runs.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ezchain_sdk.plugin.manifest import OPTIONAL_FIELDS, REQUIRED_FIELDS
from ezchain_sdk.plugin.slots import SLOT_NAMES, SLOTS, contract_for

DOCS = Path(__file__).resolve().parents[2] / "docs/plugins"
TEMPLATES = Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/templates/slots"
CONTRACT_CLASSES = {
    "strategy": "StrategySlot",
    "ml": "MLMode",
    "wallet": "WalletConnector",
    "venue": "VenueConnector",
    "ai-provider": "AIProviderSlot",
    "data-source": "DataSourceSlot",
    "output": "OutputSlot",
}
BANNED = re.compile(
    r"\b(APR|win[- ]rate|accuracy|profit|guaranteed|better than|outperform|risk[- ]free)\b",
    re.IGNORECASE,
)


def test_the_pages_cover_exactly_the_slots_the_sdk_registers() -> None:
    pages = {path.stem for path in DOCS.glob("*.md") if path.stem != "README"}
    assert pages == {name.replace("_", "-") for name in SLOT_NAMES}
    assert pages == set(CONTRACT_CLASSES)


def test_index_links_every_slot() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    for page in CONTRACT_CLASSES:
        assert f"({page}.md)" in index
        assert (DOCS / f"{page}.md").is_file()


@pytest.mark.parametrize("page", sorted(CONTRACT_CLASSES))
def test_page_names_its_own_contract_manifest_and_template(page: str) -> None:
    text = (DOCS / f"{page}.md").read_text(encoding="utf-8")
    slot = page.replace("-", "_")
    assert CONTRACT_CLASSES[page] in text
    assert f"ezchain_sdk.plugin.slots.{slot}." in text

    assert "## Manifest" in text
    for field in ("kind", "capabilities", "required_scopes"):
        assert f"`{field}`" in text, field
    assert contract_for(slot).kind in text

    assert "## Template" in text
    assert f"templates/slots/{slot}/" in text
    assert (TEMPLATES / slot / "ezchain.plugin.json").is_file()


@pytest.mark.parametrize("page", sorted(CONTRACT_CLASSES))
def test_page_states_the_contract_methods(page: str) -> None:
    text = (DOCS / f"{page}.md").read_text(encoding="utf-8")
    for method in contract_for(page.replace("-", "_")).method_names:
        assert f"`{method}(" in text, method


def test_index_names_the_manifest_fields_the_loader_accepts() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    for field in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS):
        assert f"`{field}`" in index, field


def test_pages_never_claim_a_key_or_a_ledger_write() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    assert re.search(r"never (sees|holds|writes)", index)
    for page in CONTRACT_CLASSES:
        text = (DOCS / f"{page}.md").read_text(encoding="utf-8")
        assert "never" in text.lower(), page


def test_no_page_makes_a_performance_claim() -> None:
    for page in DOCS.glob("*.md"):
        assert BANNED.search(page.read_text(encoding="utf-8")) is None, page


def test_every_contract_registers_at_least_one_forbidden_field() -> None:
    for slot in SLOTS:
        assert SLOTS[slot].forbidden_fields, slot

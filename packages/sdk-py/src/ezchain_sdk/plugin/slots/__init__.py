# SPDX-License-Identifier: Apache-2.0
"""Typed contracts for every plugin slot.

Importing this package registers one declarative contract per slot. Importing it never
imports a plugin module, starts a process or opens a socket. Each contract names the
methods a plugin must implement, the JSON shape each method returns, and the host
capabilities it may declare; the contract test in :mod:`ezchain_sdk.plugin.cli` checks
a plugin against them before any plugin code runs.
"""

from __future__ import annotations

from . import ai_provider, data_source, ml, output, strategy, venue, wallet
from .ai_provider import AIProviderSlot
from .base import (
    REASON_BAD_RESULT,
    REASON_FORBIDDEN_FIELD,
    REASON_METHOD_FAILED,
    REASON_MISSING_METHOD,
    REASON_PLUGIN_MISMATCH,
    REASON_REPORT_INVALID,
    REASON_SLOT_MISMATCH,
    REASON_SLOT_UNKNOWN,
    REASON_UNKNOWN_METHOD,
    REASONS,
    SLOTS,
    ContractReport,
    ContractViolation,
    MethodContract,
    SlotContract,
    SlotError,
    contract_for,
    register_slot,
    validate_report,
)
from .data_source import DataSourceSlot, SourcedValue
from .ml import MLMode, Score
from .output import OutputSlot
from .strategy import StrategySlot
from .venue import VenueConnector
from .wallet import UnsignedTransaction, WalletConnector

# Frozen after every per-slot module has registered, so callers see all seven slots.
SLOT_NAMES: tuple[str, ...] = tuple(sorted(SLOTS))

__all__ = [
    "REASONS",
    "REASON_BAD_RESULT",
    "REASON_FORBIDDEN_FIELD",
    "REASON_METHOD_FAILED",
    "REASON_MISSING_METHOD",
    "REASON_PLUGIN_MISMATCH",
    "REASON_REPORT_INVALID",
    "REASON_SLOT_MISMATCH",
    "REASON_SLOT_UNKNOWN",
    "REASON_UNKNOWN_METHOD",
    "SLOTS",
    "SLOT_NAMES",
    "AIProviderSlot",
    "ContractReport",
    "ContractViolation",
    "DataSourceSlot",
    "MLMode",
    "MethodContract",
    "OutputSlot",
    "Score",
    "SourcedValue",
    "SlotContract",
    "SlotError",
    "StrategySlot",
    "UnsignedTransaction",
    "VenueConnector",
    "WalletConnector",
    "ai_provider",
    "contract_for",
    "data_source",
    "ml",
    "output",
    "register_slot",
    "strategy",
    "validate_report",
    "venue",
    "wallet",
]

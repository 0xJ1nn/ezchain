# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-side alerts on token metadata."""

from __future__ import annotations

from .models import MetadataAlertEventRow, MetadataAlertRuleRow, MetadataAlertSampleRow
from .runner import MetadataAlertRunner
from .service import (
    AlertRuleError,
    add_rule,
    all_rules,
    evaluate_rule,
    events,
    list_rules,
    prune_samples,
    remove_rule,
    rule_to_dict,
)

__all__ = [
    "AlertRuleError",
    "MetadataAlertEventRow",
    "MetadataAlertRuleRow",
    "MetadataAlertRunner",
    "MetadataAlertSampleRow",
    "add_rule",
    "all_rules",
    "evaluate_rule",
    "events",
    "list_rules",
    "prune_samples",
    "remove_rule",
    "rule_to_dict",
]

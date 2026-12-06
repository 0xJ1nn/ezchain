# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistence for saved discovery filter presets."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ..models import DiscoveryFilterPresetRow


def _num(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def to_dict(row: DiscoveryFilterPresetRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "chain": row.chain,
        "min_age_seconds": row.min_age_seconds,
        "max_age_seconds": row.max_age_seconds,
        "min_liquidity_usd": _num(row.min_liquidity_usd),
        "min_volume_usd": _num(row.min_volume_usd),
        "min_change_pct": _num(row.min_change_pct),
        "max_change_pct": _num(row.max_change_pct),
        "source": row.source,
        "safety_status": row.safety_status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_presets(session: Session, limit: int = 100) -> list[DiscoveryFilterPresetRow]:
    return list(
        session.scalars(
            select(DiscoveryFilterPresetRow)
            .order_by(desc(DiscoveryFilterPresetRow.created_at))
            .limit(limit)
        ).all()
    )


def create_preset(session: Session, payload: dict[str, Any]) -> DiscoveryFilterPresetRow:
    row = DiscoveryFilterPresetRow(
        name=str(payload["name"]).strip()[:120],
        chain=str(payload.get("chain") or "all").strip().lower()[:40],
        min_age_seconds=payload.get("min_age_seconds"),
        max_age_seconds=payload.get("max_age_seconds"),
        min_liquidity_usd=_dec(payload.get("min_liquidity_usd")),
        min_volume_usd=_dec(payload.get("min_volume_usd")),
        min_change_pct=_dec(payload.get("min_change_pct")),
        max_change_pct=_dec(payload.get("max_change_pct")),
        source=(str(payload["source"]).strip()[:64] if payload.get("source") else None),
        safety_status=(
            str(payload["safety_status"]).strip()[:16] if payload.get("safety_status") else None
        ),
    )
    session.add(row)
    session.flush()
    return row


def get_preset(session: Session, preset_id: str) -> DiscoveryFilterPresetRow | None:
    return session.get(DiscoveryFilterPresetRow, preset_id)


def delete_preset(session: Session, preset_id: str) -> bool:
    row = get_preset(session, preset_id)
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True

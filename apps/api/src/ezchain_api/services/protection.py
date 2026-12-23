# SPDX-License-Identifier: AGPL-3.0-or-later
"""Protection service: validated CRUD and profile resolution for paper arms.

Validation lives in core; this module owns the rows, the resolution seam
(per-chain overrides global, profile defaults fill missing arm params) and the
open-position check. The engine owns evaluation; this service never quotes or
journals.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER, position_account, replay_position
from ezchain_core.protection import (
    BUILTIN_PROFILES,
    DEFAULT_STOP_LOSS_PCT,
    DEFAULT_TAKE_PROFIT_PCT,
    DEFAULT_TRAILING_PCT,
    ProfileMatch,
    ProfileSelection,
    ProfileTarget,
    ProtectionProfile,
    ProtectionValidationError,
    resolve_profile,
    select_exit_profile,
    validate_arm,
    validate_profile_full,
)
from ezchain_core.types import utcnow as core_now

from ..models import (
    LedgerEntryRow,
    ProtectionArmRow,
    ProtectionEventRow,
    ProtectionProfileRow,
    new_id,
    next_protection_event_seq,
)
from .account_lock import lock_paper_account
from .ledger_read import ledger_query


class ProtectionServiceError(ValueError):
    """A 409-style conflict: the row exists but the action is not allowed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _parse_expiry(value: str | None) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_TYPE", "expires_at must be an ISO timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _position_quantity(session: Session, chain: str, token_address: str, book: str) -> Decimal:
    rows = session.scalars(
        ledger_query(book)
        .where(LedgerEntryRow.account == position_account(chain, token_address))
        .order_by(LedgerEntryRow.created_at, LedgerEntryRow.id)
    ).all()
    from ezchain_core.ledger import LedgerEntry

    entries = (
        LedgerEntry(
            account=r.account,
            asset=r.asset,
            amount=Decimal(str(r.amount)),
            usd_value=Decimal(str(r.usd_value)),
            kind=r.kind,
        )
        for r in rows
    )
    quantity, _ = replay_position(entries)
    return quantity


def _targets_from_params(params: Mapping[str, Any]) -> tuple[ProfileTarget, ...]:
    raw = params.get("targets")
    if not isinstance(raw, (list, tuple)):
        return ()
    targets: list[ProfileTarget] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        gain, size = entry.get("gain_pct"), entry.get("size_pct")
        if gain is None or size is None:
            continue
        targets.append(ProfileTarget(gain_pct=Decimal(str(gain)), size_pct=Decimal(str(size))))
    return tuple(targets)


def _match_from_params(params: Mapping[str, Any]) -> ProfileMatch:
    raw = params.get("match")
    if not isinstance(raw, Mapping):
        return ProfileMatch()
    ages = raw.get("ages")
    return ProfileMatch(
        chain=raw.get("chain"),
        coin_type=raw.get("type"),
        ages=tuple(ages) if isinstance(ages, (list, tuple)) else (),
        liquidity=raw.get("liquidity"),
        risk=raw.get("risk"),
    )


def _profile_from_row(row: ProtectionProfileRow) -> ProtectionProfile:
    params = row.params or {}
    return ProtectionProfile(
        id=row.id,
        name=row.name,
        chain=row.chain,
        kind=row.kind,  # type: ignore[arg-type]
        stop_loss_pct=Decimal(str(params["stop_loss_pct"]))
        if params.get("stop_loss_pct") is not None
        else None,
        trailing_pct=Decimal(str(params["trailing_pct"]))
        if params.get("trailing_pct") is not None
        else None,
        take_profit_pct=Decimal(str(params["take_profit_pct"]))
        if params.get("take_profit_pct") is not None
        else None,
        rules=tuple(row.rules or []),
        created_at=_aware(row.created_at),
        updated_at=_aware(row.updated_at),
        targets=_targets_from_params(params),
        match=_match_from_params(params),
        move_stop_to_entry=bool(params.get("move_stop_to_entry")),
    )


def profile_tags(
    *,
    coin_type: str | None = None,
    age: str | None = None,
    liquidity: str | None = None,
    risk: str | None = None,
) -> dict[str, Any]:
    """The auto-profile tags the smart table matches on, as keyword arguments."""
    return {"coin_type": coin_type, "age": age, "liquidity": liquidity, "risk": risk}


def select_profile_row(
    session: Session,
    chain: str,
    *,
    coin_type: str | None = None,
    age: str | None = None,
    liquidity: str | None = None,
    risk: str | None = None,
    profile_id: str | None = None,
) -> ProfileSelection:
    """Resolve the effective profile over the saved rows; built-ins fill the gap."""
    rows = session.scalars(select(ProtectionProfileRow)).all()
    return select_exit_profile(
        [_profile_from_row(row) for row in rows],
        chain,
        profile_id=profile_id,
        **profile_tags(coin_type=coin_type, age=age, liquidity=liquidity, risk=risk),
    )


def _profile_defaults(profile: ProtectionProfile | None, kind: str) -> dict[str, Any]:
    """Fill the arm's percent basis from the profile when the caller left it blank.

    A ladder profile arms its take-profit as ``levels`` — the same ladder, with
    each rung's percent size as an exact 0..1 decimal fraction — never as the
    single percent the kernel would ignore beside a ladder (#871).
    """
    if profile is None:
        return {}
    if kind == "stop_loss" and profile.stop_loss_pct is not None:
        return {"loss_pct": str(profile.stop_loss_pct)}
    if kind == "trailing_stop" and profile.trailing_pct is not None:
        return {"trailing_pct": str(profile.trailing_pct)}
    if kind == "take_profit" and profile.targets:
        return {
            "levels": [
                {
                    "gain_pct": str(target.gain_pct),
                    "fraction": format((target.size_pct / Decimal(100)).normalize(), "f"),
                }
                for target in profile.targets
            ]
        }
    if kind == "take_profit" and profile.take_profit_pct is not None:
        return {"gain_pct": str(profile.take_profit_pct)}
    return {}


def profile_by_id(session: Session, profile_id: str) -> ProtectionProfile | None:
    """Resolve a saved row or a built-in smart profile by id, or None."""
    saved = session.get(ProtectionProfileRow, profile_id)
    if saved is not None:
        return _profile_from_row(saved)
    return next((builtin for builtin in BUILTIN_PROFILES if builtin.id == profile_id), None)


def resolve_profile_row(session: Session, chain: str) -> ProtectionProfileRow | None:
    rows = session.scalars(select(ProtectionProfileRow)).all()
    resolved = resolve_profile([_profile_from_row(r) for r in rows], chain)
    if resolved is None:
        return None
    return session.get(ProtectionProfileRow, resolved.id)


def record_event(
    session: Session,
    *,
    arm_id: str,
    action: str,
    reason: str | None = None,
    rule_snapshot: dict[str, Any] | None = None,
    mark: Decimal | None = None,
    observed_at: datetime | None = None,
    order_id: str | None = None,
    dedupe: bool = False,
) -> ProtectionEventRow | None:
    """Append one audit row in the caller's transaction.

    ``dedupe`` suppresses a repeat of the immediately preceding transition:
    a hold that stays on the same reason, mark and observation time for a
    thousand ticks is one row, not a thousand. A moved mark or observation is
    a new fact and appends. Triggers, arms, updates and cancels always append.
    """
    observation = observed_at if observed_at is not None else core_now()
    if dedupe:
        last = session.scalars(
            select(ProtectionEventRow)
            .where(ProtectionEventRow.arm_id == arm_id)
            .order_by(ProtectionEventRow.seq.desc())
            .limit(1)
        ).first()
        if (
            last is not None
            and last.action == action
            and last.reason == reason
            and last.mark == mark
            and _aware(last.observed_at) == _aware(observation)
        ):
            return None
    row = ProtectionEventRow(
        arm_id=arm_id,
        action=action,
        reason=reason,
        rule_snapshot=None if rule_snapshot is None else dict(rule_snapshot),
        mark=mark,
        observed_at=observation,
        order_id=order_id,
        # The per-arm lock is taken before MAX(seq) is read, so two writers
        # cannot choose the same sequence and roll back one arm edit.
        seq=next_protection_event_seq(session, arm_id),
    )
    session.add(row)
    return row


def list_events(session: Session, arm_id: str, *, limit: int = 200) -> list[ProtectionEventRow]:
    """Newest first by the per-arm sequence, so equal timestamps never reorder."""
    return list(
        session.scalars(
            select(ProtectionEventRow)
            .where(ProtectionEventRow.arm_id == arm_id)
            .order_by(ProtectionEventRow.seq.desc())
            .limit(limit)
        ).all()
    )


def event_to_dict(row: ProtectionEventRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "arm_id": row.arm_id,
        "seq": int(row.seq),
        "action": row.action,
        "reason": row.reason,
        "rule_snapshot": row.rule_snapshot,
        "mark": None if row.mark is None else str(row.mark),
        "observed_at": _dt(row.observed_at) or "",
        "order_id": row.order_id,
        "created_at": _dt(row.created_at),
    }


# A threshold the caller can name, and the profile percents it replaces.
_OWN_THRESHOLDS = (
    ("price_usd", ("loss_pct", "gain_pct")),
    ("trailing_price_usd", ("trailing_pct",)),
)


def _merged_arm_params(
    session: Session,
    *,
    chain: str,
    kind: str,
    params: dict[str, Any] | None,
    profile_id: str | None,
) -> tuple[dict[str, Any], ProtectionProfile | None]:
    """Fill an arm's blank percent basis from its profile, then validate.

    An explicit id may name a saved row or a built-in smart profile: the Trade
    picker sends built-in ids for its default choice, and either must resolve.
    Without an explicit id — and without ladder levels already naming the
    thresholds — the per-chain profile overrides the global one.
    """
    merged = dict(params or {})
    domain_profile: ProtectionProfile | None = None
    if profile_id is not None:
        saved = session.get(ProtectionProfileRow, profile_id)
        if saved is not None:
            domain_profile = _profile_from_row(saved)
        else:
            domain_profile = next(
                (builtin for builtin in BUILTIN_PROFILES if builtin.id == profile_id), None
            )
        if domain_profile is None:
            raise ProtectionValidationError("PROFILE_NOT_FOUND", "unknown profile")
    elif merged.get("levels") is None:
        resolved = resolve_profile_row(session, chain)
        domain_profile = _profile_from_row(resolved) if resolved is not None else None
    if domain_profile is not None:
        defaults = _profile_defaults(domain_profile, kind)
        # An explicit price/gain basis from the caller wins over the profile's
        # ladder: carrying both would fail validation, and the caller's own
        # threshold is the one they asked to arm.
        if "levels" in defaults and (
            merged.get("price_usd") is not None or merged.get("gain_pct") is not None
        ):
            defaults.pop("levels")
        # A ladder the caller already carries is the whole take-profit basis.
        # A profile's single percent beside it is a second threshold the kind
        # does not declare, so the validator would refuse an arm the caller
        # spelled out completely (#871 review).
        if merged.get("levels") is not None:
            defaults.pop("gain_pct", None)
        # The same holds for a single percent: a price or distance the caller named is the
        # whole threshold, and the profile's percent beside it would refuse the arm.
        for own, percents in _OWN_THRESHOLDS:
            if merged.get(own) is not None:
                for percent in percents:
                    defaults.pop(percent, None)
        for key, value in defaults.items():
            merged.setdefault(key, value)
    validate_arm(kind, merged)
    return merged, domain_profile


def _insert_arm(
    session: Session,
    *,
    chain: str,
    token_address: str,
    token_symbol: str,
    kind: str,
    merged: dict[str, Any],
    domain_profile: ProtectionProfile | None,
    expires_at: str | None,
    order_id: str | None,
    origin: str | None,
    observed_at: datetime,
    book: str,
) -> ProtectionArmRow:
    """Write one validated arm row plus its ``armed`` audit event, uncommitted."""
    row = ProtectionArmRow(
        id=new_id(),
        book=book,
        chain=chain,
        token_address=token_address,
        token_symbol=token_symbol,
        kind=kind,
        status="armed",
        params=merged,
        profile_id=domain_profile.id if domain_profile is not None else None,
        expires_at=_parse_expiry(expires_at),
        order_id=order_id,
        origin=origin,
    )
    session.add(row)
    record_event(
        session,
        arm_id=row.id,
        action="armed",
        reason=None,
        rule_snapshot=dict(merged),
        mark=None,
        observed_at=observed_at,
        order_id=order_id,
    )
    return row


def create_arm(
    session: Session,
    *,
    chain: str,
    token_address: str,
    token_symbol: str,
    kind: str,
    params: dict[str, Any] | None,
    profile_id: str | None = None,
    expires_at: str | None = None,
    order_id: str | None = None,
    commit: bool = True,
    require_position: bool = True,
    origin: str = "single_arm",
    book: str = BOOK_PAPER,
) -> ProtectionArmRow:
    """Arm protection for an open position. Fails closed when none is held.

    ``order_id`` links the arm to the entry that opened the position. ``commit=False``
    lets the order service write the arm in the fill's own transaction, so a position
    and the protection its ticket asked for commit or roll back together.
    ``require_position=False`` is for that caller only: the fill it is journaling is
    the position, and it must not flush the new legs before the ledger seal verifies
    the committed tape. ``origin`` is fixed by this service's own callers, never
    by an HTTP caller: the single-arm routes store ``single_arm`` and the ticket's
    entry protection stores ``entry_protection``. ``book`` is the account whose position is
    protected; the engine evaluates the exit against that book and no other.
    """
    # Before anything is read: a fill that is being written may arm the same kind.
    lock_paper_account(session)
    if require_position and _position_quantity(session, chain, token_address, book) <= 0:
        raise ProtectionValidationError("NO_POSITION", "no open position to protect")
    merged, domain_profile = _merged_arm_params(
        session, chain=chain, kind=kind, params=params, profile_id=profile_id
    )
    try:
        row = _insert_arm(
            session,
            chain=chain,
            token_address=token_address,
            token_symbol=token_symbol,
            kind=kind,
            merged=merged,
            domain_profile=domain_profile,
            expires_at=expires_at,
            order_id=order_id,
            origin=origin,
            observed_at=core_now(),
            book=book,
        )
        if commit:
            session.commit()
            session.refresh(row)
    except IntegrityError as exc:
        # The partial unique index: one armed exit of each kind per position.
        session.rollback()
        raise ProtectionServiceError(
            "ARM_ALREADY_ARMED",
            f"a {kind.replace('_', ' ')} is already armed for this position",
        ) from exc
    return row


def _cancel_in_transaction(session: Session, row: ProtectionArmRow, now: datetime) -> None:
    """Cancel one armed row and audit it, inside the caller's transaction."""
    result = cast(
        CursorResult[Any],
        session.execute(
            update(ProtectionArmRow)
            .where(
                ProtectionArmRow.id == row.id,
                ProtectionArmRow.status == "armed",
            )
            .values(
                status="cancelled",
                version=ProtectionArmRow.version + 1,
                updated_at=now,
            )
        ),
    )
    if result.rowcount != 1:
        raise ProtectionServiceError(
            "ARM_NOT_CANCELLABLE",
            "protection arm is no longer cancellable",
        )
    session.refresh(row)
    record_event(
        session,
        arm_id=row.id,
        action="cancelled",
        reason=None,
        rule_snapshot=dict(row.params or {}),
        mark=None,
        observed_at=now,
        order_id=row.order_id,
    )


ARM_SET_CHANGED = "the armed stop for this position changed since you opened the panel; reopen it"


def _params_signature(params: Mapping[str, Any] | None) -> str:
    """One arm's numbers, canonically, for the panel's before-save baseline."""
    return json.dumps(dict(params or {}), sort_keys=True, separators=(",", ":"), default=str)


def _armed_signature(rows: list[ProtectionArmRow]) -> dict[str, str]:
    return {row.id: _params_signature(row.params) for row in rows}


def _expected_signature(expected: list[tuple[str, dict[str, Any]]]) -> dict[str, str]:
    return {str(arm_id): _params_signature(params) for arm_id, params in expected}


def create_arm_set(
    session: Session,
    *,
    chain: str,
    token_address: str,
    token_symbol: str,
    source: str,
    expected_armed: list[tuple[str, dict[str, Any]]],
    arms: list[dict[str, Any]],
    profile_id: str | None = None,
    commit: bool = True,
    book: str = BOOK_PAPER,
) -> tuple[list[ProtectionArmRow], list[str], list[str]]:
    """Store one screen's whole exit set for one position, atomically (#870).

    ``expected_armed`` is the armed set the panel read before it saved: every
    armed exit on the position with the params it read. When that is not
    exactly the set armed now, the save is refused with
    ``PROTECTION_CONFLICT``: the engine raises a stop in place, and a panel may
    never replace an armed exit it has not seen (#877 review). One armed exit
    of each kind per position is a database invariant, so an exit armed
    elsewhere blocks the save with ``ARM_ALREADY_ARMED`` instead of adding a
    second stop.

    Every arm is validated (with its profile defaults merged) before anything
    is written; the sets this ``source`` armed before for the same position
    are cancelled in the same transaction, each with its audit event, and the
    new set is armed. Any refusal rolls the whole save back, so a refused
    exit never leaves half a set armed — nor cancels the previous set.
    Armed exits from any other source (another screen, an agent, a strategy,
    or the single-arm routes) are left alone and reported in
    ``untouched_ids``.

    Returns ``(created_rows, replaced_ids, untouched_ids)``.
    """
    lock_paper_account(session)
    if _position_quantity(session, chain, token_address, book) <= 0:
        raise ProtectionValidationError("NO_POSITION", "no open position to protect")
    existing = list(
        session.scalars(
            select(ProtectionArmRow)
            .where(
                ProtectionArmRow.book == book,
                ProtectionArmRow.chain == chain,
                ProtectionArmRow.token_address == token_address,
                ProtectionArmRow.status == "armed",
            )
            .order_by(ProtectionArmRow.created_at)
        ).all()
    )
    if _armed_signature(existing) != _expected_signature(expected_armed):
        raise ProtectionServiceError("PROTECTION_CONFLICT", ARM_SET_CHANGED)
    prepared: list[tuple[str, dict[str, Any], ProtectionProfile | None, str | None]] = []
    for arm in arms:
        kind = str(arm["kind"])
        merged, domain_profile = _merged_arm_params(
            session,
            chain=chain,
            kind=kind,
            params=arm.get("params"),
            profile_id=arm.get("profile_id") or profile_id,
        )
        prepared.append((kind, merged, domain_profile, arm.get("expires_at")))
    wanted_kinds = {kind for kind, _merged, _profile, _expires in prepared}
    blocked = next(
        (row for row in existing if row.origin != source and row.kind in wanted_kinds), None
    )
    if blocked is not None:
        raise ProtectionServiceError(
            "ARM_ALREADY_ARMED",
            f"a {blocked.kind.replace('_', ' ')} is already armed for this position "
            f"by {blocked.origin or 'another writer'}; cancel it before saving",
        )
    incoming_stop = next(
        (merged for kind, merged, _profile, _expires in prepared if kind == "stop_loss"), None
    )
    armed_stop = next(
        (row for row in existing if row.kind == "stop_loss" and row.params.get("price_usd")),
        None,
    )
    if (
        incoming_stop is not None
        and incoming_stop.get("price_usd") is not None
        and armed_stop is not None
    ):
        try:
            lower = Decimal(str(incoming_stop["price_usd"])) < Decimal(
                str(armed_stop.params["price_usd"])
            )
        except InvalidOperation:
            lower = False
        if lower:
            raise ProtectionServiceError(
                "ARM_BELOW_ARMED_STOP",
                f"a stop loss is already armed for this position at "
                f"{armed_stop.params['price_usd']}; cancel that arm before saving a lower stop",
            )
    replaced = [row for row in existing if row.origin == source]
    untouched_ids = [row.id for row in existing if row.origin != source]
    now = core_now()
    created: list[ProtectionArmRow] = []
    try:
        for row in replaced:
            _cancel_in_transaction(session, row, now)
        for kind, merged, domain_profile, expires_at in prepared:
            created.append(
                _insert_arm(
                    session,
                    chain=chain,
                    token_address=token_address,
                    token_symbol=token_symbol,
                    kind=kind,
                    merged=merged,
                    domain_profile=domain_profile,
                    expires_at=expires_at,
                    order_id=None,
                    origin=source,
                    observed_at=now,
                    book=book,
                )
            )
        if commit:
            session.commit()
            for row in created:
                session.refresh(row)
    except IntegrityError as exc:
        # A save that read the same baseline landed its insert first; the
        # partial unique index is the arbiter, and this save loses typed.
        session.rollback()
        raise ProtectionServiceError(
            "ARM_ALREADY_ARMED",
            "another save armed an exit of that kind for this position first; reopen the panel",
        ) from exc
    except OperationalError as exc:
        # SQLite/WAL: a write upgrade against a snapshot another save already
        # moved is a busy error, not a unique violation. It is still a lost
        # race on the armed set, so it is the same typed refusal, not a 500.
        session.rollback()
        message = str(exc).lower()
        if "locked" not in message and "busy" not in message:
            raise
        raise ProtectionServiceError("PROTECTION_CONFLICT", ARM_SET_CHANGED) from exc
    except Exception:
        session.rollback()
        raise
    return created, [row.id for row in replaced], untouched_ids


def list_arms(
    session: Session,
    *,
    status: str | None = None,
    chain: str | None = None,
    token_address: str | None = None,
) -> list[ProtectionArmRow]:
    query = select(ProtectionArmRow).order_by(ProtectionArmRow.created_at.desc())
    if status:
        query = query.where(ProtectionArmRow.status == status)
    if chain:
        query = query.where(ProtectionArmRow.chain == chain)
    if token_address:
        query = query.where(ProtectionArmRow.token_address == token_address)
    return list(session.scalars(query).all())


def get_arm(session: Session, arm_id: str) -> ProtectionArmRow | None:
    return session.get(ProtectionArmRow, arm_id)


def patch_arm(
    session: Session,
    arm_id: str,
    params: dict[str, Any],
    expected_version: int | None = None,
) -> ProtectionArmRow:
    """Replace an armed arm's rule and append the before/after snapshot.

    ``expected_version`` is optional so existing external callers keep working;
    callers that supply it get compare-and-swap semantics and a 409 when they
    lost the race. Requiring the precondition for every caller is a separate
    contract change.
    """
    row = get_arm(session, arm_id)
    if row is None:
        raise ProtectionServiceError("ARM_NOT_FOUND", "protection arm not found")
    if expected_version is not None and int(row.version) != int(expected_version):
        raise ProtectionServiceError(
            "PROTECTION_CONFLICT",
            "protection arm version mismatch",
        )
    if row.status != "armed":
        raise ProtectionServiceError("ARM_NOT_EDITABLE", f"a {row.status} arm cannot be edited")
    validate_arm(row.kind, params)
    old_params = dict(row.params or {})
    now = core_now()
    if expected_version is None:
        # Even without a caller precondition, the version is a database-relative
        # increment: never write back the version this session loaded.
        result = cast(
            CursorResult[Any],
            session.execute(
                update(ProtectionArmRow)
                .where(
                    ProtectionArmRow.id == arm_id,
                    ProtectionArmRow.status == "armed",
                )
                .values(
                    params=dict(params),
                    version=ProtectionArmRow.version + 1,
                    updated_at=now,
                )
            ),
        )
        if result.rowcount != 1:
            session.rollback()
            raise ProtectionServiceError(
                "ARM_NOT_EDITABLE",
                "protection arm is no longer editable",
            )
        session.refresh(row)
    else:
        # Compare-and-swap, not read-check-write: two writers that both saw the
        # same version cannot both win. The loser gets a 409 below.
        result = cast(
            CursorResult[Any],
            session.execute(
                update(ProtectionArmRow)
                .where(
                    ProtectionArmRow.id == arm_id,
                    ProtectionArmRow.version == int(expected_version),
                    ProtectionArmRow.status == "armed",
                )
                .values(
                    params=dict(params),
                    version=ProtectionArmRow.version + 1,
                    updated_at=now,
                )
            ),
        )
        if result.rowcount != 1:
            session.rollback()
            raise ProtectionServiceError(
                "PROTECTION_CONFLICT",
                "protection arm version mismatch",
            )
        session.refresh(row)
    # An update is a new rule snapshot; the trail keeps both sides of the change
    # so a reader can reconstruct the rule that was in force before it.
    record_event(
        session,
        arm_id=row.id,
        action="updated",
        reason=None,
        rule_snapshot={"before": old_params, "after": dict(row.params or {})},
        mark=None,
        observed_at=now,
        order_id=row.order_id,
    )
    session.commit()
    session.refresh(row)
    return row


def cancel_arm(
    session: Session, arm_id: str, expected_version: int | None = None
) -> ProtectionArmRow:
    row = get_arm(session, arm_id)
    if row is None:
        raise ProtectionServiceError("ARM_NOT_FOUND", "protection arm not found")
    if expected_version is not None and int(row.version) != int(expected_version):
        raise ProtectionServiceError(
            "PROTECTION_CONFLICT",
            "protection arm version mismatch",
        )
    if row.status == "cancelled":
        return row
    if row.status in ("triggered", "expired"):
        raise ProtectionServiceError(
            "ARM_NOT_CANCELLABLE", f"a {row.status} arm cannot be cancelled"
        )
    now = core_now()
    if expected_version is None:
        result = cast(
            CursorResult[Any],
            session.execute(
                update(ProtectionArmRow)
                .where(
                    ProtectionArmRow.id == arm_id,
                    ProtectionArmRow.status == "armed",
                )
                .values(
                    status="cancelled",
                    version=ProtectionArmRow.version + 1,
                    updated_at=now,
                )
            ),
        )
        if result.rowcount != 1:
            session.rollback()
            raise ProtectionServiceError(
                "ARM_NOT_CANCELLABLE",
                "protection arm is no longer cancellable",
            )
        session.refresh(row)
    else:
        result = cast(
            CursorResult[Any],
            session.execute(
                update(ProtectionArmRow)
                .where(
                    ProtectionArmRow.id == arm_id,
                    ProtectionArmRow.version == int(expected_version),
                    ProtectionArmRow.status == "armed",
                )
                .values(
                    status="cancelled",
                    version=ProtectionArmRow.version + 1,
                    updated_at=now,
                )
            ),
        )
        if result.rowcount != 1:
            session.rollback()
            raise ProtectionServiceError(
                "PROTECTION_CONFLICT",
                "protection arm version mismatch",
            )
        session.refresh(row)
    record_event(
        session,
        arm_id=row.id,
        action="cancelled",
        reason=None,
        rule_snapshot=dict(row.params or {}),
        mark=None,
        observed_at=now,
        order_id=row.order_id,
    )
    session.commit()
    session.refresh(row)
    return row


def create_profile(
    session: Session,
    *,
    name: str,
    chain: str | None,
    kind: str,
    params: dict[str, Any] | None,
    rules: list[str] | None,
    commit: bool = True,
) -> ProtectionProfileRow:
    """Create a reusable preset. Smart profiles must carry inspectable rules.

    ``commit=False`` lets a caller that must decide and save atomically (a profile
    draft's approval) keep the row in its own transaction; the row is flushed so its id
    exists, and the caller commits.
    """
    settings = validate_profile_full(name, chain, kind, params or {}, rules or [])
    row = ProtectionProfileRow(
        id=new_id(),
        name=name,
        chain=chain,
        kind=kind,
        params=settings.params(),
        rules=list(settings.rules),
    )
    session.add(row)
    if commit:
        session.commit()
        session.refresh(row)
    else:
        session.flush()
    return row


def get_profile(session: Session, profile_id: str) -> ProtectionProfileRow | None:
    return session.get(ProtectionProfileRow, profile_id)


def update_profile(
    session: Session,
    profile_id: str,
    *,
    name: str | None = None,
    chain: str | None = None,
    chain_set: bool = False,
    kind: str | None = None,
    params: dict[str, Any] | None = None,
    rules: list[str] | None = None,
) -> ProtectionProfileRow:
    """Replace the fields a PATCH named, then validate the whole merged profile.

    ``params`` merges into the stored params key by key: a PATCH that names only
    ``stop_loss_pct`` keeps the stored ladder, match rules and stop move. A key
    named with ``null`` clears that stored value. A partial update is never
    validated piecemeal: changing only the stop of a profile whose ladder
    already sums to 100% still sees the whole row.
    """
    row = get_profile(session, profile_id)
    if row is None:
        raise ProtectionValidationError("PROFILE_NOT_FOUND", "unknown profile")
    merged_name = row.name if name is None else name
    merged_chain = row.chain if not chain_set else chain
    merged_kind = row.kind if kind is None else kind
    merged_params = dict(row.params or {})
    if params is not None:
        merged_params.update(params)
    merged_rules = list(row.rules or []) if rules is None else list(rules)
    settings = validate_profile_full(
        merged_name, merged_chain, merged_kind, merged_params, merged_rules
    )
    row.name = merged_name
    row.chain = merged_chain
    row.kind = merged_kind
    row.params = settings.params()
    row.rules = list(settings.rules)
    row.updated_at = core_now()
    session.commit()
    session.refresh(row)
    return row


def delete_profile(session: Session, profile_id: str) -> None:
    """Delete a preset no armed exit still points at."""
    row = get_profile(session, profile_id)
    if row is None:
        raise ProtectionValidationError("PROFILE_NOT_FOUND", "unknown profile")
    in_use = session.scalar(
        select(func.count())
        .select_from(ProtectionArmRow)
        .where(ProtectionArmRow.profile_id == profile_id, ProtectionArmRow.status == "armed")
    )
    if in_use:
        raise ProtectionServiceError(
            "PROFILE_IN_USE", f"{in_use} armed exit(s) still use this profile"
        )
    session.delete(row)
    session.commit()


def profile_usage(session: Session) -> dict[str, int]:
    """Armed exits per profile id, the 'where used' column."""
    rows = session.execute(
        select(ProtectionArmRow.profile_id, func.count())
        .where(ProtectionArmRow.profile_id.is_not(None), ProtectionArmRow.status == "armed")
        .group_by(ProtectionArmRow.profile_id)
    ).all()
    return {str(profile_id): int(count) for profile_id, count in rows}


def protects_live(session: Session, profile_id: str) -> bool:
    """Whether an armed exit on the live account still reads this profile."""
    armed = select(ProtectionArmRow.id).where(
        ProtectionArmRow.profile_id == profile_id,
        ProtectionArmRow.status == "armed",
        ProtectionArmRow.book == BOOK_LIVE,
    )
    return session.scalar(armed.limit(1)) is not None


def list_profiles(session: Session, *, chain: str | None = None) -> list[ProtectionProfileRow]:
    query = select(ProtectionProfileRow).order_by(ProtectionProfileRow.updated_at.desc())
    if chain is not None:
        query = query.where(ProtectionProfileRow.chain == chain)
    return list(session.scalars(query).all())


def _dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    moment = _aware(value)
    assert moment is not None
    return moment.isoformat()


def arm_to_dict(row: ProtectionArmRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "chain": row.chain,
        "token_address": row.token_address,
        "token_symbol": row.token_symbol,
        "kind": row.kind,
        "status": row.status,
        "params": row.params or {},
        "peak_usd": None if row.peak_usd is None else str(row.peak_usd),
        "triggered_levels": list(row.triggered_levels or []),
        "triggered_at": _dt(row.triggered_at),
        "order_id": row.order_id,
        "expires_at": _dt(row.expires_at),
        "profile_id": row.profile_id,
        "origin": row.origin,
        "version": int(row.version or 1),
        "created_at": _dt(row.created_at) or "",
        "updated_at": _dt(row.updated_at) or "",
        "mode": row.book,
    }


def _targets_json(targets: tuple[ProfileTarget, ...]) -> list[dict[str, str]]:
    return [
        {"gain_pct": str(target.gain_pct), "size_pct": str(target.size_pct)} for target in targets
    ]


def _match_json(match: ProfileMatch) -> dict[str, Any]:
    return {
        "chain": match.chain,
        "type": match.coin_type,
        "ages": list(match.ages),
        "liquidity": match.liquidity,
        "risk": match.risk,
    }


def domain_profile_to_dict(profile: ProtectionProfile, *, used_by_arms: int = 0) -> dict[str, Any]:
    """One profile as the API serves it, whether it is a row or a built-in."""
    return {
        "id": profile.id,
        "name": profile.name,
        "chain": profile.chain,
        "kind": profile.kind,
        "stop_loss_pct": None if profile.stop_loss_pct is None else str(profile.stop_loss_pct),
        "trailing_pct": None if profile.trailing_pct is None else str(profile.trailing_pct),
        "take_profit_pct": None
        if profile.take_profit_pct is None
        else str(profile.take_profit_pct),
        "targets": _targets_json(profile.targets),
        "match": _match_json(profile.match),
        "move_stop_to_entry": profile.move_stop_to_entry,
        "builtin": profile.id.startswith("builtin-"),
        "used_by_arms": used_by_arms,
        "rules": list(profile.rules),
        "created_at": _dt(profile.created_at) or "",
        "updated_at": _dt(profile.updated_at) or "",
        "mode": "paper",
    }


def profile_to_dict(row: ProtectionProfileRow, *, used_by_arms: int = 0) -> dict[str, Any]:
    return domain_profile_to_dict(_profile_from_row(row), used_by_arms=used_by_arms)


# Keep the domain defaults beside their single home for callers that need them.
__all__ = [
    "DEFAULT_STOP_LOSS_PCT",
    "DEFAULT_TAKE_PROFIT_PCT",
    "DEFAULT_TRAILING_PCT",
]

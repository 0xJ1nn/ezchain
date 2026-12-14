# SPDX-License-Identifier: AGPL-3.0-or-later
"""Protection HTTP surface: arm CRUD, cancel, profile resolution (issue #103).

Test-first: the router, service and tables do not exist yet, so these fail at
import. Arming checks the ledger position, so an arm can never protect a
position the account does not hold.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from ezchain_api.models import (
    AppendOnlyViolation,
    LedgerEntryRow,
    ProtectionArmRow,
    ProtectionEventRow,
)
from ezchain_api.routers import protection
from ezchain_api.services import protection as protection_service
from ezchain_api.services.protection import ProtectionServiceError

CHAIN = "solana"
TOKEN = "So11111111111111111111111111111111111111112"

ARMS = "/api/v1/protection/arms"
PROFILES = "/api/v1/protection/profiles"


def _hold_position(session: Session) -> None:
    from ezchain_core.ledger import position_account

    session.add(
        LedgerEntryRow(
            group_id="g1",
            account=position_account(CHAIN, TOKEN),
            asset=TOKEN,
            amount=Decimal("100"),
            usd_value=Decimal("100"),
            kind="buy",
        )
    )
    session.commit()


def test_arm_crud_and_cancel(client_for, session: Session) -> None:
    _hold_position(session)
    client = client_for(protection.router)

    created = client.post(
        ARMS,
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {"price_usd": "90"},
        },
    )
    assert created.status_code == 201
    arm_id = created.json()["id"]
    assert created.json()["status"] == "armed"
    assert created.json()["mode"] == "paper"

    listed = client.get(ARMS)
    assert any(row["id"] == arm_id for row in listed.json())

    patched = client.patch(f"{ARMS}/{arm_id}", json={"params": {"price_usd": "85"}})
    assert patched.status_code == 200
    assert patched.json()["params"]["price_usd"] == "85"

    cancelled = client.post(f"{ARMS}/{arm_id}/cancel", json={})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # A cancelled arm cannot be edited or re-cancelled into a live one.
    assert client.patch(f"{ARMS}/{arm_id}", json={"params": {"price_usd": "1"}}).status_code == 409


def test_arm_without_a_position_fails_closed(client_for, session: Session) -> None:
    client = client_for(protection.router)
    response = client.post(
        ARMS,
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {"price_usd": "1"},
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "NO_POSITION"


def test_profiles_global_vs_per_chain(client_for, session: Session) -> None:
    client = client_for(protection.router)

    smart = client.post(
        PROFILES,
        json={
            "name": "Guarded",
            "chain": None,
            "kind": "smart",
            "params": {"stop_loss_pct": "8", "trailing_pct": "5"},
            "rules": ["Stop out at 8% below entry.", "Trail 5% below the highest price."],
        },
    )
    assert smart.status_code == 201
    assert smart.json()["kind"] == "smart"
    assert "Stop out" in smart.json()["rules"][0]

    manual = client.post(
        PROFILES,
        json={
            "name": "Tight",
            "chain": CHAIN,
            "kind": "manual",
            "params": {"stop_loss_pct": "5"},
        },
    )
    assert manual.status_code == 201

    effective = client.get(f"{PROFILES}/effective", params={"chain": CHAIN})
    assert effective.status_code == 200
    # The per-chain profile overrides the global one entirely.
    assert effective.json()["profile"]["name"] == "Tight"
    assert effective.json()["profile"]["stop_loss_pct"] == "5"

    other = client.get(f"{PROFILES}/effective", params={"chain": "base"})
    assert other.json()["profile"]["name"] == "Guarded"

    # A smart profile without inspectable rules is rejected, never magic.
    rejected = client.post(
        PROFILES,
        json={"name": "Magic", "chain": None, "kind": "smart", "params": {"stop_loss_pct": "3"}},
    )
    assert rejected.status_code == 422


def _create_arm(client, *, price: str = "90") -> dict:
    created = client.post(
        ARMS,
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {"price_usd": price},
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_version_conflict_returns_409(client_for, session: Session) -> None:
    _hold_position(session)
    client = client_for(protection.router)
    arm = _create_arm(client)
    assert arm["version"] == 1

    first = client.patch(
        f"{ARMS}/{arm['id']}",
        json={"params": {"price_usd": "85"}, "expected_version": 1},
    )
    assert first.status_code == 200
    assert first.json()["version"] == 2

    # A stale writer loses; its payload is not applied.
    stale = client.patch(
        f"{ARMS}/{arm['id']}",
        json={"params": {"price_usd": "10"}, "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "PROTECTION_CONFLICT"

    # If-Match carries the same precondition.
    current = client.patch(
        f"{ARMS}/{arm['id']}",
        json={"params": {"price_usd": "80"}},
        headers={"If-Match": '"2"'},
    )
    assert current.status_code == 200
    assert current.json()["version"] == 3

    # Clearing is guarded by the same version.
    assert (
        client.post(f"{ARMS}/{arm['id']}/cancel", json={"expected_version": 2}).status_code == 409
    )
    cancelled = client.post(f"{ARMS}/{arm['id']}/cancel", json={"expected_version": 3})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["version"] == 4

    # A malformed If-Match is refused, never silently ignored.
    malformed = client.patch(
        f"{ARMS}/{arm['id']}", json={"params": {"price_usd": "1"}}, headers={"If-Match": "abc"}
    )
    assert malformed.status_code == 400
    assert malformed.json()["detail"]["code"] == "INVALID_PRECONDITION"


def test_a_stale_reader_cannot_overwrite_a_newer_version(
    client_for, session: Session, engine
) -> None:
    """The version check is a conditional update, not read-check-write."""
    _hold_position(session)
    client = client_for(protection.router)
    arm = _create_arm(client)

    # This session loads version 1 and keeps that snapshot while a second
    # writer commits version 2. It is the same stale identity map a second API
    # worker would hold between its read and its write.
    with Session(engine) as stale:
        stale_arm = stale.get(ProtectionArmRow, arm["id"])
        assert stale_arm is not None
        assert stale_arm.version == 1
        won = client.patch(
            f"{ARMS}/{arm['id']}",
            json={"params": {"price_usd": "85"}, "expected_version": 1},
        )
        assert won.status_code == 200
        assert won.json()["version"] == 2

        with pytest.raises(ProtectionServiceError) as caught:
            protection_service.patch_arm(stale, arm["id"], {"price_usd": "10"}, expected_version=1)
    assert caught.value.code == "PROTECTION_CONFLICT"
    current = session.get(ProtectionArmRow, arm["id"])
    assert current is not None
    assert current.version == 2
    assert current.params == {"price_usd": "85"}


def test_event_trail_is_ordered_and_append_only(client_for, session: Session) -> None:
    _hold_position(session)
    client = client_for(protection.router)
    arm = _create_arm(client)
    patched = client.patch(f"{ARMS}/{arm['id']}", json={"params": {"price_usd": "85"}})
    assert patched.status_code == 200
    assert client.post(f"{ARMS}/{arm['id']}/cancel", json={}).status_code == 200

    trail = client.get(f"{ARMS}/{arm['id']}/events")
    assert trail.status_code == 200
    events = trail.json()
    # Newest first, by the per-arm sequence, not by wall-clock time.
    assert [event["action"] for event in events] == ["cancelled", "updated", "armed"]
    assert [event["seq"] for event in events] == [3, 2, 1]
    assert events[0]["rule_snapshot"] == {"price_usd": "85"}
    assert events[1]["rule_snapshot"] == {
        "before": {"price_usd": "90"},
        "after": {"price_usd": "85"},
    }
    assert events[2]["rule_snapshot"] == {"price_usd": "90"}

    newest = client.get(f"{ARMS}/{arm['id']}/events", params={"limit": 1}).json()
    assert [event["seq"] for event in newest] == [3]

    # The audit trail has no HTTP mutation path.
    assert client.delete(f"{ARMS}/{arm['id']}/events").status_code == 405
    assert client.put(f"{ARMS}/{arm['id']}/events").status_code == 405

    # Nor an ORM one: update and delete both fail closed.
    row = session.get(ProtectionEventRow, events[0]["id"])
    assert row is not None
    row.reason = "tampered"
    with pytest.raises(AppendOnlyViolation):
        session.commit()
    session.rollback()

    row = session.get(ProtectionEventRow, events[0]["id"])
    assert row is not None
    session.delete(row)
    with pytest.raises(AppendOnlyViolation):
        session.commit()
    session.rollback()

    unchanged = session.get(ProtectionEventRow, events[0]["id"])
    assert unchanged is not None
    assert unchanged.reason is None
    assert unchanged.action == "cancelled"


def test_bulk_updates_and_deletes_cannot_touch_the_trail(client_for, session: Session) -> None:
    """Bulk statements do not populate dirty/deleted; the statement itself is stopped."""
    _hold_position(session)
    client = client_for(protection.router)
    arm = _create_arm(client)

    with pytest.raises(AppendOnlyViolation):
        session.execute(update(ProtectionEventRow).values(reason="tampered"))
    session.rollback()

    with pytest.raises(AppendOnlyViolation):
        session.execute(delete(ProtectionEventRow))
    session.rollback()

    trail = client.get(f"{ARMS}/{arm['id']}/events").json()
    assert [(event["action"], event["reason"]) for event in trail] == [("armed", None)]


def test_an_update_event_carries_the_rule_it_replaced(client_for, session: Session) -> None:
    """The trail can reconstruct the previous rule, not only the new one."""
    _hold_position(session)
    client = client_for(protection.router)
    arm = _create_arm(client, price="90")

    patched = client.patch(f"{ARMS}/{arm['id']}", json={"params": {"price_usd": "85"}})
    assert patched.status_code == 200

    updated = next(
        event
        for event in client.get(f"{ARMS}/{arm['id']}/events").json()
        if event["action"] == "updated"
    )
    assert updated["rule_snapshot"]["before"] == {"price_usd": "90"}
    assert updated["rule_snapshot"]["after"] == {"price_usd": "85"}


# --- the extended profile model: ladder, match rules, smart table (issue #357) ---


def test_a_profile_carries_the_ladder_match_and_stop_move(client_for) -> None:
    client = client_for(protection.router)
    created = client.post(
        PROFILES,
        json={
            "name": "Young Solana coins",
            "chain": None,
            "kind": "smart",
            "params": {
                "stop_loss_pct": "20",
                "targets": [
                    {"gain_pct": "40", "size_pct": "50"},
                    {"gain_pct": "120", "size_pct": "30"},
                ],
                "match": {"chain": "solana", "type": "meme", "ages": ["young"]},
                "move_stop_to_entry": True,
            },
            "rules": ["Solana memes under a day."],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["targets"] == [
        {"gain_pct": "40", "size_pct": "50"},
        {"gain_pct": "120", "size_pct": "30"},
    ]
    assert body["match"]["chain"] == "solana"
    assert body["match"]["type"] == "meme"
    assert body["match"]["ages"] == ["young"]
    assert body["move_stop_to_entry"] is True
    assert body["builtin"] is False


def test_the_profile_list_starts_with_the_builtin_smart_table(client_for) -> None:
    client = client_for(protection.router)
    listed = client.get(PROFILES)
    assert listed.status_code == 200
    rows = listed.json()
    # The board's picker order.
    assert [row["name"] for row in rows[:4]] == [
        "Fast meme",
        "Standard",
        "Majors swing",
        "Stablecoin",
    ]
    assert all(row["builtin"] for row in rows[:4])
    assert rows[0]["targets"][0] == {"gain_pct": "50", "size_pct": "40"}


def test_the_effective_profile_is_smart_and_a_choice_wins(client_for) -> None:
    client = client_for(protection.router)
    tags = {"chain": "solana", "type": "meme", "age": "young"}

    smart = client.get(f"{PROFILES}/effective", params=tags)
    assert smart.status_code == 200
    assert smart.json()["profile"]["name"] == "Fast meme"
    assert smart.json()["smart"]["name"] == "Fast meme"
    assert smart.json()["source"] == "smart"

    chosen = client.get(
        f"{PROFILES}/effective", params={**tags, "profile_id": "builtin-majors-swing"}
    )
    assert chosen.json()["profile"]["name"] == "Majors swing"
    assert chosen.json()["source"] == "choice"
    # The smart pick is still reported beside the choice.
    assert chosen.json()["smart"]["name"] == "Fast meme"


def test_a_profile_is_patched_and_deleted(client_for) -> None:
    client = client_for(protection.router)
    created = client.post(
        PROFILES,
        json={
            "name": "Mine",
            "kind": "smart",
            "params": {
                "stop_loss_pct": "8",
                "targets": [{"gain_pct": "10", "size_pct": "40"}],
                "match": {"type": "meme"},
            },
            "rules": ["A rule."],
        },
    ).json()

    patched = client.patch(
        f"{PROFILES}/{created['id']}", json={"name": "Renamed", "params": {"stop_loss_pct": "6"}}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Renamed"
    assert patched.json()["stop_loss_pct"] == "6"
    # Params merge into the stored params: the ladder and match the PATCH did
    # not name survive, so a partial edit can never silently drop them.
    assert patched.json()["targets"] == [{"gain_pct": "10", "size_pct": "40"}]
    assert patched.json()["match"]["type"] == "meme"

    deleted = client.delete(f"{PROFILES}/{created['id']}")
    assert deleted.status_code == 204
    assert all(row["id"] != created["id"] for row in client.get(PROFILES).json())
    assert client.patch(f"{PROFILES}/{created['id']}", json={"name": "Gone"}).status_code == 404
    assert client.delete(f"{PROFILES}/{created['id']}").status_code == 404


def test_a_builtin_profile_cannot_be_edited_or_deleted(client_for) -> None:
    client = client_for(protection.router)
    assert (
        client.patch(f"{PROFILES}/builtin-fast-meme", json={"name": "Mine now"}).status_code == 404
    )
    assert client.delete(f"{PROFILES}/builtin-fast-meme").status_code == 404


@pytest.mark.parametrize(
    ("builtin_id", "stop_loss_pct"),
    [
        ("builtin-fast-meme", "25"),
        ("builtin-standard", "8"),
        ("builtin-majors-swing", "2.5"),
        ("builtin-stablecoin", "0.5"),
    ],
)
def test_an_arm_resolves_each_builtin_profile(
    client_for, session: Session, builtin_id: str, stop_loss_pct: str
) -> None:
    # The Trade picker sends the built-in id for its default choice; arming from
    # it must resolve the built-in's defaults, not 404 as an unknown profile.
    _hold_position(session)
    client = client_for(protection.router)
    arm = client.post(
        ARMS,
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {},
            "profile_id": builtin_id,
        },
    )
    assert arm.status_code == 201, arm.text
    assert arm.json()["profile_id"] == builtin_id
    assert arm.json()["params"]["loss_pct"] == stop_loss_pct


def test_a_profile_match_chain_must_be_a_known_chain(client_for) -> None:
    client = client_for(protection.router)
    created = client.post(
        PROFILES,
        json={
            "name": "Typo",
            "kind": "smart",
            "params": {"stop_loss_pct": "8", "match": {"chain": "notachain", "type": "meme"}},
            "rules": ["A rule."],
        },
    )
    assert created.status_code == 404
    assert created.json()["detail"]["code"] == "CHAIN_NOT_FOUND"

    saved = client.post(
        PROFILES,
        json={"name": "Mine", "kind": "manual", "params": {"stop_loss_pct": "8"}},
    ).json()
    patched = client.patch(f"{PROFILES}/{saved['id']}", json={"chain": "notachain"})
    assert patched.status_code == 404
    assert patched.json()["detail"]["code"] == "CHAIN_NOT_FOUND"


def test_a_profile_in_use_by_an_armed_exit_is_not_deleted(client_for, session: Session) -> None:
    _hold_position(session)
    client = client_for(protection.router)
    profile = client.post(
        PROFILES,
        json={"name": "Used", "kind": "manual", "params": {"stop_loss_pct": "8"}},
    ).json()
    arm = client.post(
        ARMS,
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            # No explicit threshold: the profile's 8% stop fills the arm.
            "params": {},
            "profile_id": profile["id"],
        },
    )
    assert arm.status_code == 201, arm.text
    used = next(row for row in client.get(PROFILES).json() if row["id"] == profile["id"])
    assert used["used_by_arms"] == 1

    refused = client.delete(f"{PROFILES}/{profile['id']}")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "PROFILE_IN_USE"

    assert client.post(f"{ARMS}/{arm.json()['id']}/cancel", json={}).status_code == 200
    assert client.delete(f"{PROFILES}/{profile['id']}").status_code == 204


def test_an_invalid_ladder_is_refused_by_the_api(client_for) -> None:
    client = client_for(protection.router)
    response = client.post(
        PROFILES,
        json={
            "name": "Overcommitted",
            "kind": "manual",
            "params": {
                "targets": [
                    {"gain_pct": "10", "size_pct": "60"},
                    {"gain_pct": "20", "size_pct": "60"},
                ]
            },
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "PROFILE_PARAM_RANGE"

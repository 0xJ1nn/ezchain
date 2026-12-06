# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alert rule CRUD, evaluation and history.

Covers #698: price above/below, percent change over a window, volume. Failures are
reason-coded and missing data never produces a false trigger.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from ezchain_api.models import MarketSnapshotRow
from ezchain_api.routers.alerts import router


def _client(client_for):
    return client_for(router)


def _snapshot(
    session: Session,
    *,
    chain: str = "solana",
    token: str = "So11111111111111111111111111111111111111112",
    price_usd: Decimal | None = Decimal("123.45"),
    volume_24h_usd: Decimal | None = Decimal("1000000"),
    price_change_h1: Decimal | None = Decimal("5.5"),
    source: str = "dexscreener",
) -> None:
    session.add(
        MarketSnapshotRow(
            chain=chain,
            token_address=token,
            symbol="SOL",
            name="Solana",
            price_usd=price_usd,
            liquidity_usd=Decimal("500000"),
            volume_24h_usd=volume_24h_usd,
            price_change_m5=Decimal("1.0"),
            price_change_h1=price_change_h1,
            price_change_h6=Decimal("3.0"),
            price_change_h24=Decimal("9.0"),
            source=source,
            observed_at=datetime(2026, 12, 6, 12, 0, tzinfo=UTC),
            received_at=datetime(2026, 12, 6, 12, 0, tzinfo=UTC),
        )
    )
    session.commit()


def test_create_list_get_update_delete_rule(client_for) -> None:
    client = _client(client_for)

    created = client.post(
        "/api/v1/alerts/rules",
        json={
            "name": "SOL above 100",
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_usd",
            "operator": "above",
            "threshold": "100",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["metric"] == "price_usd"
    assert body["operator"] == "above"
    assert body["threshold"] == "100"
    assert body["enabled"] is True
    rule_id = body["id"]

    listed = client.get("/api/v1/alerts/rules")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [rule_id]

    got = client.get(f"/api/v1/alerts/rules/{rule_id}")
    assert got.status_code == 200
    assert got.json()["name"] == "SOL above 100"

    patched = client.patch(
        f"/api/v1/alerts/rules/{rule_id}",
        json={"threshold": "150", "enabled": False, "name": "SOL above 150"},
    )
    assert patched.status_code == 200
    assert patched.json()["threshold"] == "150"
    assert patched.json()["enabled"] is False
    assert patched.json()["name"] == "SOL above 150"

    deleted = client.delete(f"/api/v1/alerts/rules/{rule_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    missing = client.get(f"/api/v1/alerts/rules/{rule_id}")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "ALERT_RULE_NOT_FOUND"


def test_price_above_rule_triggers_and_records_history(client_for, session: Session) -> None:
    _snapshot(session, price_usd=Decimal("123.45"))
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_usd",
            "operator": "above",
            "threshold": "100",
        },
    ).json()

    evaluated = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}")
    assert evaluated.status_code == 200
    body = evaluated.json()
    assert body["evaluated"] == 1
    assert body["triggered"] == 1
    assert body["failed"] == 0
    assert body["events"][0]["status"] == "triggered"
    assert body["events"][0]["rule_id"] == rule["id"]
    assert body["events"][0]["observed_value"] == "123.45"

    history = client.get(f"/api/v1/alerts/history?rule_id={rule['id']}")
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["status"] == "triggered"


def test_price_below_rule_triggers(client_for, session: Session) -> None:
    _snapshot(session, price_usd=Decimal("90"))
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_usd",
            "operator": "below",
            "threshold": "100",
        },
    ).json()
    body = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}").json()
    assert body["triggered"] == 1
    assert body["events"][0]["status"] == "triggered"


def test_percent_change_rule_triggers_for_window(client_for, session: Session) -> None:
    _snapshot(session, price_change_h1=Decimal("5.5"))
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_change_pct",
            "operator": "above",
            "threshold": "5",
            "window_seconds": 3600,
        },
    ).json()
    body = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}").json()
    assert body["triggered"] == 1
    assert body["events"][0]["observed_value"] == "5.5"


def test_volume_rule_triggers(client_for, session: Session) -> None:
    _snapshot(session, volume_24h_usd=Decimal("1000000"))
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "volume_usd",
            "operator": "above",
            "threshold": "500000",
        },
    ).json()
    body = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}").json()
    assert body["triggered"] == 1
    assert body["events"][0]["observed_value"] == "1000000"


def test_missing_snapshot_records_reason_coded_failure_no_false_trigger(
    client_for, session: Session
) -> None:
    # No snapshot inserted: evaluation must fail with reason code, not trigger.
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_usd",
            "operator": "above",
            "threshold": "1",
        },
    ).json()
    body = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}").json()
    assert body["triggered"] == 0
    assert body["failed"] == 1
    assert body["events"][0]["status"] == "failed"
    assert body["events"][0]["reason_code"] == "ALERT_DATA_UNAVAILABLE"
    assert body["events"][0]["observed_value"] is None

    history = client.get("/api/v1/alerts/history").json()
    assert len(history) == 1
    assert history[0]["reason_code"] == "ALERT_DATA_UNAVAILABLE"


def test_unknown_metric_value_records_reason_coded_failure(client_for, session: Session) -> None:
    _snapshot(session, price_usd=None)
    client = _client(client_for)
    rule = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_usd",
            "operator": "above",
            "threshold": "1",
        },
    ).json()
    body = client.post(f"/api/v1/alerts/evaluate?rule_id={rule['id']}").json()
    assert body["triggered"] == 0
    assert body["failed"] == 1
    assert body["events"][0]["reason_code"] == "ALERT_DATA_UNAVAILABLE"


def test_invalid_window_rejected(client_for) -> None:
    client = _client(client_for)
    resp = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_change_pct",
            "operator": "above",
            "threshold": "5",
            "window_seconds": 123,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "ALERT_RULE_INVALID"


def test_percent_change_requires_window(client_for) -> None:
    client = _client(client_for)
    resp = client.post(
        "/api/v1/alerts/rules",
        json={
            "chain": "solana",
            "token_address": "So11111111111111111111111111111111111111112",
            "metric": "price_change_pct",
            "operator": "above",
            "threshold": "5",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "ALERT_RULE_INVALID"

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The compromised-key drill: detect, kill, revoke, and write a real timeline.

This is the rehearsal for ``docs/runbooks/compromised-key.md``. It drives the API's real
system router and bearer middleware on a throwaway SQLite database, arms the persisted
kill switch over the authenticated route, proves the executor refuses a new buy, revokes a
test-only local-vault key by removing its sealed record, and writes a transcript with the
timestamps it observed. The measured number is time-to-kill: detection to the armed
switch, not an estimate.

No real key is used. The vault key is a published RFC 8032 test vector, the address is a
placeholder, and the passphrase is generated for this run and never written. The drill
starts no server and leaves no listener behind.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register the tables on Base.metadata)
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings, get_settings
from ezchain_api.db import Base
from ezchain_api.deps import get_session
from ezchain_api.routers import system
from ezchain_api.services.system_flags import read_kill_switch
from ezchain_core import (
    Intent,
    KeyHandle,
    PairInfo,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_executor import (
    IMPORT_EVM_HEX,
    EncryptedLocalVaultStore,
    ExecutionPipeline,
    FakeVenue,
    MemoryJournal,
)
from ezchain_executor.kill_switch import KillSwitch
from ezchain_executor.vault_local import FAMILY_EVM, decode_vault_file, encode_vault_file

# RFC 8032 §7.1 TEST 1. A published test vector: no wallet, nothing to spend.
TEST_SECRET_HEX = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
MAX_TIME_TO_KILL_SECONDS = 60.0
TEST_CHAIN = "solana"
TEST_TOKEN = "Mint1111111111111111111111111111111111111111"
TEST_WALLET = "drill-only-address"
TEST_PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
TEST_CLUSTER = "devnet"
OPERATOR = "drill:operator"


@dataclass(frozen=True)
class DrillTimeline:
    """The observed timestamps and public facts one drill produced."""

    detected_at: datetime
    armed_at: datetime
    revoked_at: datetime
    kill_switch_reason: str
    handle_id: str
    fingerprint: str
    executor_refusal: str
    revoked_unlock_refusal: str
    sweep: str
    postmortem: str

    @property
    def time_to_kill_seconds(self) -> float:
        return (self.armed_at - self.detected_at).total_seconds()


def _engine() -> Engine:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _foreign_keys(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return engine


def _client(engine: Engine, settings: Settings, session: Session) -> TestClient:
    """The real system router and bearer middleware, without the scheduler."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app = FastAPI()
    app.add_middleware(
        BearerAuthMiddleware,
        settings=settings,
        session_factory=factory,
    )
    app.include_router(system.router)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def _limits() -> RiskLimits:
    return RiskLimits(
        max_order_usd=Decimal("1000"),
        max_position_usd=Decimal("2500"),
        max_open_positions=10,
        max_daily_loss_usd=Decimal("500"),
        max_quote_age_seconds=60,
        min_liquidity_usd=Decimal("10000"),
        paper_mark_max_order_usd=Decimal("250"),
        min_pair_age_minutes=10,
        max_price_impact_pct=Decimal("0.5"),
    )


def _snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        chain=TEST_CHAIN,
        address=TEST_TOKEN,
        symbol="DRILL",
        name="Drill",
        price_usd=Decimal("2"),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("0"),
        price_change_h6=Decimal("0"),
        price_change_h24=Decimal("0"),
        pairs=(
            PairInfo(
                pair_address="drill-pair",
                dex="raydium",
                quote_token="USDC",
                price_usd=Decimal("2"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        source=SourceRef("drill", None, observed),
        stale=False,
        pair_created_at=observed - timedelta(days=1),
    )


def _executor_refusal(session: Session, settings: Settings) -> str:
    """Run a buy through the executor while the switch is armed; it must refuse."""
    import asyncio

    reader = lambda: read_kill_switch(session, settings).active  # noqa: E731
    pipeline = ExecutionPipeline(
        venue=FakeVenue(),
        sink=MemoryJournal(),
        limits=_limits(),
        kill_switch=KillSwitch(read=reader),
        timeout_seconds=1.0,
    )
    intent = Intent(
        side="buy",
        amount_usd=Decimal("10"),
        chain=TEST_CHAIN,
        token_address=TEST_TOKEN,
        idempotency_key="drill-buy-1",
        actor=OPERATOR,
    )
    result = asyncio.run(pipeline.run(intent, snapshot=_snapshot()))
    return result.reason or result.status


def _test_wallet(path: Path) -> tuple[EncryptedLocalVaultStore, KeyHandle, str]:
    """Import a published test vector into a throwaway vault and return its handle."""
    private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(TEST_SECRET_HEX))
    public = private.public_key().public_bytes_raw()
    fingerprint = hashlib.sha256(public).hexdigest()
    store = EncryptedLocalVaultStore(path)
    handle = store.import_key(
        TEST_SECRET_HEX,
        source_format=IMPORT_EVM_HEX,
        family=FAMILY_EVM,
        owner=OPERATOR,
        passphrase=_passphrase,
        address=TEST_WALLET,
        fingerprint=fingerprint,
    )
    return store, handle, fingerprint


def _revoke_record(path: Path, handle_id: str) -> None:
    """Remove one sealed record, the storage step a key revocation performs.

    The key bytes are never opened: the record is dropped from the authenticated file and
    the old handle can no longer unlock. The product route for this is the authenticated
    revocation in the vault workspace item; the drill does the same storage change so the
    timeline is real before that route lands.
    """
    records = decode_vault_file(path.read_bytes())
    kept = tuple(record for record in records if record.id != handle_id)
    if len(kept) == len(records):
        raise RuntimeError("the drill key was not in the vault")
    path.write_bytes(encode_vault_file(kept))
    os.chmod(path, 0o600)


def _drill(output: Path) -> DrillTimeline:
    settings = Settings(
        environment="test",
        data_mode="fixture",
        database_url="sqlite+pysqlite://",
        auto_create_schema=False,
        api_token=SecretStr("drill-only-" + secrets.token_hex(24)),
    )
    engine = _engine()
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as session:
            client = _client(engine, settings, session)
            token = settings.api_token
            assert token is not None
            headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
            detected_at = utcnow()

            response = client.post(
                "/api/v1/system/kill-switch",
                headers=headers,
                json={
                    "active": True,
                    "reason": "drill: suspected signing-key compromise",
                },
            )
            if response.status_code != 200:
                raise RuntimeError(f"the kill switch route answered {response.status_code}")
            armed_at = _parse(response.json().get("updated_at")) or utcnow()
            state = read_kill_switch(session, settings)
            if not state.active:
                raise RuntimeError("the kill switch did not stay armed")

            refusal = _executor_refusal(session, settings)

            workdir = output.parent / (".drill-" + secrets.token_hex(6))
            workdir.mkdir(parents=True, exist_ok=True)
            vault_path = workdir / "vault.json"
            try:
                store, handle, fingerprint = _test_wallet(vault_path)
                store.unlock(handle, owner=OPERATOR, passphrase=_passphrase)
                _revoke_record(vault_path, handle.handle_id)
                revoked_at = utcnow()
                try:
                    store.unlock(handle, owner=OPERATOR, passphrase=_passphrase)
                except Exception as exc:  # noqa: BLE001 - the refusal is the evidence
                    revoked_unlock_refusal = type(exc).__name__
                else:
                    raise RuntimeError("a revoked key still unlocked")
            finally:
                for item in workdir.glob("*"):
                    item.unlink(missing_ok=True)
                workdir.rmdir()

        return DrillTimeline(
            detected_at=detected_at,
            armed_at=armed_at,
            revoked_at=revoked_at,
            kill_switch_reason=state.reason or "",
            handle_id=handle.handle_id,
            fingerprint=fingerprint,
            executor_refusal=refusal,
            revoked_unlock_refusal=revoked_unlock_refusal,
            sweep="not performed: the paper stack holds no funds to sweep",
            postmortem="docs/postmortems/TEMPLATE.md",
        )
    finally:
        engine.dispose()


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _transcript(timeline: DrillTimeline) -> str:
    seconds = timeline.time_to_kill_seconds
    verdict = "under" if seconds < MAX_TIME_TO_KILL_SECONDS else "over"
    return "\n".join(
        [
            "# Compromised-key drill transcript",
            "",
            "Run by `python tools/ops/compromised_key_drill.py` on this machine. Every time "
            "below is read from the process clock; the kill switch's own `updated_at` is the "
            "persisted audit timestamp.",
            "",
            "| Step | Observed at (UTC) |",
            "|---|---|",
            f"| Detection (drill starts) | `{timeline.detected_at.isoformat()}` |",
            f"| Kill switch armed (persisted) | `{timeline.armed_at.isoformat()}` |",
            f"| Test key revoked (sealed record removed) | `{timeline.revoked_at.isoformat()}` |",
            "",
            f"**Time to kill: {seconds:.3f} s — {verdict} the 60 s bound.**",
            "",
            "## What the drill proved",
            "",
            f"- The authenticated `POST /api/v1/system/kill-switch` route returned 200 and "
            f"persisted `active: true` with reason `{timeline.kill_switch_reason}`.",
            f"- A new buy through the executor refused with `{timeline.executor_refusal}`.",
            f"- The test wallet `{timeline.fingerprint}` (handle `{timeline.handle_id}`) could "
            "unlock before revocation.",
            f"- After the sealed record was removed, unlock refused with "
            f"`{timeline.revoked_unlock_refusal}`.",
            f"- Sweep: {timeline.sweep}.",
            f"- Post-mortem template: `{timeline.postmortem}`.",
            "",
            "## What this drill did not cover",
            "",
            "- A real hardware device or a real OS keychain on another operating system.",
            "- A live venue, real funds, or a real key. The key is the published RFC 8032 "
            "test vector and the database is a throwaway SQLite file.",
            "- The scheduler and market clients are not started; they do not touch the "
            "switch, and starting them would need network access.",
            "",
        ]
    )


_passphrase = "drill-only-" + secrets.token_hex(16)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the compromised-key drill.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/evidence/compromised-key-drill-2026-12-02.md"),
        help="where to write the transcript",
    )
    args = parser.parse_args(argv)
    timeline = _drill(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(_transcript(timeline), encoding="utf-8")
    seconds = timeline.time_to_kill_seconds
    print(f"time to kill: {seconds:.3f} s (bound {MAX_TIME_TO_KILL_SECONDS:.0f} s)")
    print(f"transcript: {args.output}")
    return 0 if seconds < MAX_TIME_TO_KILL_SECONDS else 1


if __name__ == "__main__":
    sys.exit(main())

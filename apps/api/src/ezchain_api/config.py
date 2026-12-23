# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runtime settings. One home for every number."""

from __future__ import annotations

import ipaddress
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from ezchain_core import LiveSpendLimits, LiveStrategyGate
from ezchain_core.reason_codes import CHOICE_REASON_CODES
from ezchain_core.risk import LimitMode

DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/ezchain"
DEFAULT_CORS_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
MIN_PROD_TOKEN_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EZCHAIN_", env_file=".env", extra="ignore")

    app_name: str = "ezchain-api"
    environment: Literal["dev", "test", "prod", "desktop"] = "dev"
    database_url: str = DEFAULT_DATABASE_URL
    # Dev/test convenience only. Prod refuses this flag (see ``_validate_production``).
    auto_create_schema: bool = True
    log_level: str = "INFO"

    # Mutations are authenticated with a bearer token. Reads stay open so the UI and
    # health probes do not need a secret. In dev/test an unset token keeps mutations
    # available with a warning; prod refuses to start without one.
    auth_enabled: bool = True
    api_token: SecretStr | None = None
    # Scoped agent keys. Reads stay open by default for the self-hosted UI; a hosted
    # deployment that serves agents should set this true and hand each agent a key.
    require_auth_for_reads: bool = False
    api_key_pepper: SecretStr | None = None
    agent_key_default_ttl_days: int = Field(default=90, ge=1, le=3650)

    # User-supplied provider credentials. One deployment is one workspace; the id is
    # stored with every key so a shared database cannot mix two workspaces.
    workspace_id: str = Field(default="default", min_length=1, max_length=64)
    # ``auto`` prefers age when a recipient is configured, then the OS keyring. There is
    # no plaintext fallback: an unavailable store refuses creation.
    provider_key_store: Literal["auto", "age", "keyring"] = "auto"
    provider_key_age_recipient: str | None = None
    provider_key_age_identity: str | None = None
    provider_key_age_binary: str = "age"
    provider_key_fingerprint_pepper: SecretStr | None = None
    # The executor vault daemon this API relays signing requests to. The secret is made
    # for one daemon start and read from the environment; the transport is the user-owned
    # unix socket or a loopback address. Unset means this build has no signing client.
    vault_daemon_secret: SecretStr | None = None
    vault_daemon_socket: str | None = None
    vault_daemon_address: str | None = None
    # The executor's public identity list: signing handles and their policies, beside the
    # encrypted vault. It holds no key material. Unset means this build has no identity
    # surface; the API never guesses a path.
    identity_store_path: str | None = None
    # A peer in this list may supply X-Forwarded-For for the loopback test on
    # operational endpoints, in addition to a loopback peer. Empty by default. List the
    # reverse proxy's own address, never a client network.
    trusted_proxy_cidrs: list[str] = Field(default_factory=list)

    data_mode: Literal["live", "fixture"] = "live"
    # Server-derived execution mode. A client can never request a mode on an order or a
    # tool call. Live requires a signed gate record for this exact build (see mode.py).
    execution_mode: Literal["paper", "live"] = "paper"
    # Provenance the live gate record is bound to. A live start refuses a placeholder.
    build_hash: str = Field(default="", max_length=64)
    live_gate_record: str | None = None
    live_gate_key: SecretStr | None = None
    # A verified gate record is evidence for a bounded time: an old signature for the
    # current build is still stale. One day by default; an operator may raise it, never
    # below a minute.
    live_gate_max_age_seconds: int = Field(default=86400, ge=60)
    # An owner-signed revocation record that stops an approval before its age does.
    live_gate_revocation: str | None = None
    # Read-only RPC endpoints, one per chain, used by reconciliation. Empty is the inert
    # end: no chain can be read, so nothing is verified and no number is assumed.
    chain_rpc_urls: dict[str, str] = Field(default_factory=dict)
    # The executor's durable broadcast outbox. Unset runs no outbox boot pass; set, a
    # restarted process reconciles its claims against the chain before new work starts.
    executor_outbox_path: str | None = None
    # How often the chain-side verifier re-reads every book. The first pass runs at boot.
    onchain_reconcile_interval_seconds: int = Field(default=300, ge=60)
    # The live-only budget, in ledger minor units (1e-8 USD). Zero is the inert end: no
    # live order is accepted until an operator states a budget and names a chain. The
    # per-order, daily-notional and daily-loss caps are all required together, so a
    # partially configured budget refuses rather than running on one cap.
    live_max_order_minor: int = Field(default=0, ge=0)
    live_max_daily_notional_minor: int = Field(default=0, ge=0)
    live_max_daily_loss_minor: int = Field(default=0, ge=0)
    live_enabled_chains: list[str] = Field(default_factory=list)
    # The most a live order may add to the network's base fee, in lamports. Zero adds none.
    # The signer process holds its own copy of this cap and refuses anything above it.
    live_max_priority_fee_lamports: int = Field(default=0, ge=0)
    # Which key in the signer process this deployment trades with, and the principal it
    # belongs to. Both are public names; only that principal can place a live order.
    live_signer_handle: str | None = None
    live_signer_owner: str | None = None
    # Strategy id -> the paper-gate version that passed. A live intent that names a
    # strategy absent here is refused; a manual intent names none and skips this check.
    live_strategy_gate_versions: dict[str, str] = Field(default_factory=dict)
    engine_inline: bool = True
    engine_interval_seconds: int = 30
    # Seed for the persisted operator kill switch when ``system_flags`` has no row yet.
    engine_kill_switch: bool = False

    # External strategy plugins. Paths are directories containing a manifest or child
    # packages with one; installed entry points are discovered in addition.
    plugin_paths: str = ""
    plugin_timeout_seconds: float = Field(default=5.0, ge=0.1, le=60)
    plugin_memory_mb: int = Field(default=512, ge=64, le=8192)
    plugin_cpu_seconds: int = Field(default=10, ge=1, le=120)

    market_scan_inline: bool = True
    market_scan_interval_seconds: int = Field(default=90, ge=30)
    market_scan_limit: int = Field(default=200, ge=1, le=500)

    # Bound the market discovery fan-out so one slow or failing provider cannot hold
    # a scan or a request open. Safe defaults; validated below.
    market_discovery_deadline_seconds: float = Field(default=10.0, ge=0.1, le=120)
    market_provider_failure_threshold: int = Field(default=3, ge=1, le=20)
    market_provider_cooldown_seconds: float = Field(default=60.0, ge=1, le=3600)
    # Aliases kept for callers that use the shorter names. ``None`` means "use the
    # canonical setting", so an alias supplied on its own still takes effect.
    market_discovery_timeout_seconds: float | None = Field(default=None, ge=0.1, le=120)
    market_provider_max_failures: int | None = Field(default=None, ge=1, le=20)
    market_circuit_breaker_cooldown_seconds: float | None = Field(default=None, ge=1, le=3600)

    # An agent order under the ``manual`` automation tier waits this long for a person.
    # After it, the pending approval is expired and the order refuses closed.
    approval_ttl_seconds: int = Field(default=300, ge=30, le=86400)

    # How long a paper order may hold the HTTP response open. A venue slower than this
    # gets a 202 with the pending order id; the same id is polled and a retry with the
    # same idempotency key resumes it, never creating a second order.
    order_response_budget_seconds: float = Field(default=3.0, gt=0, le=60)

    paper_starting_cash_usd: Decimal = Field(default=Decimal("10000"))
    paper_fee_bps: int = 30
    # Paper-only no-risk mode: a buy that would overdraw cash is funded for the
    # exact shortfall through a labelled funding journal group instead of being
    # rejected. Never affects a real-risk gate and never leaves paper.
    paper_no_risk: bool = False
    # Upper bound on one no-risk shortfall. A buy whose fee-inclusive cost exceeds cash by
    # more than this is refused with TOPUP_CAP_REACHED; the cap keeps paper funding from
    # becoming an unbounded mint and is what the cap alert is measured against.
    paper_no_risk_topup_cap_usd: Decimal = Field(default=Decimal("1000"), gt=0)
    max_order_usd: Decimal = Field(default=Decimal("1000"))
    max_position_usd: Decimal = Field(default=Decimal("2500"))
    max_open_positions: int = 10
    max_daily_loss_usd: Decimal = Field(default=Decimal("500"))
    max_quote_age_seconds: int = 60
    # A mark is a different read from an executable quote, so it has its own budget. A
    # mark older than this never prices an order or sizes a sell, whatever the adapter's
    # ``stale`` flag says; the per-class budgets are one policy in ezchain_core.freshness.
    max_mark_age_seconds: int = Field(default=60, gt=0)
    max_candle_age_seconds: int = Field(default=300, gt=0)
    max_feed_age_seconds: int = Field(default=60, gt=0)
    min_pair_age_minutes: int = 10
    min_liquidity_usd: Decimal = Field(default=Decimal("10000"))
    paper_mark_max_order_usd: Decimal = Field(default=Decimal("250"))
    # Size of the sell simulation a safety check runs against the one quote router. It is
    # the size a new position would take, so a token whose exit fails at this size is not
    # tradeable. Zero disables the simulation, which leaves every row non-tradeable.
    safety_probe_order_usd: Decimal = Field(default=Decimal("250"), ge=0)
    # Read budget per caller. One dashboard render is about twenty reads and the web app
    # reaches the API as a single principal, so the budget covers a person moving through
    # pages quickly. Providers keep their own, tighter limits. Zero disables it (dev only).
    read_rate_limit_per_minute: int = Field(default=600, ge=0, le=100000)
    # State-changing writes (orders, keys, approvals, backtests) have a tighter budget
    # than reads so a burst cannot create unbounded rows. Zero disables it (dev only).
    write_rate_limit_per_minute: int = Field(default=10, ge=0, le=100000)
    # Caps on a single quote request. Exceeded before any provider call.
    max_quote_notional_usd: Decimal = Field(default=Decimal("1000"), gt=0)
    max_quote_slippage_bps: int = Field(default=500, ge=0, le=10000)
    # Execution-cost ceiling for a new position, as a ratio (0.05 = 5%). Applies to
    # executable quotes only; a paper_mark reports no impact and a sell is never blocked.
    max_price_impact_pct: Decimal = Field(default=Decimal("0.05"), ge=0, le=1)
    # One setting per choice check for a person's own orders: warn (the default) or stop.
    # Automation always stops at the limit, so an override can only tighten a person's
    # own limits, never loosen the agent's.
    choice_limit_modes: dict[str, LimitMode] = Field(default_factory=dict)
    # The named choice thresholds themselves, all off at zero (or None). A deployment
    # turns one on here and limits_from_settings threads it into the order gate; a
    # person is warned and an agent is stopped when one is crossed.
    max_concentration_pct: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    max_single_asset_pct: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    max_priority_fee_usd: Decimal = Field(default=Decimal("0"), ge=0)
    new_token_min_age_minutes: int = Field(default=0, ge=0)
    new_token_min_liquidity_usd: Decimal = Field(default=Decimal("0"), ge=0)
    require_stop: bool = False
    # A trading window as (start, end) in UTC hours, 0-23; it may wrap midnight, so
    # (22, 6) means 22:00 through 05:59. None means no hour check.
    allowed_hours: tuple[int, int] | None = None
    # Default trade risk profile. This is only the default: an order may name any
    # defined profile, which shapes that order's gates for its owner.
    trade_risk_profile: Literal["low", "mid", "high"] | None = Field(
        default=None,
        validation_alias=AliasChoices("trade_risk_profile", "risk_profile", "trade_profile"),
    )
    # Paper-to-live promotion gate (ADR-0009). Computed, never auto-promoted.
    paper_gate_min_days: int = Field(default=14, ge=1, le=365)
    paper_gate_min_intents: int = Field(default=100, ge=1)
    paper_gate_min_fills: int = Field(default=20, ge=1)
    paper_gate_require_backtest: bool = True

    cors_origins: list[str] = Field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))

    @field_validator(
        "api_token",
        "api_key_pepper",
        "provider_key_fingerprint_pepper",
        "live_gate_key",
        "vault_daemon_secret",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        """An empty env var means "unset", matching the documented dev fallback."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("choice_limit_modes")
    @classmethod
    def _valid_choice_limit_modes(cls, values: dict[str, LimitMode]) -> dict[str, LimitMode]:
        unknown = sorted(set(values) - set(CHOICE_REASON_CODES))
        if unknown:
            raise ValueError(
                f"EZCHAIN_CHOICE_LIMIT_MODES names unknown checks: {', '.join(unknown)}"
            )
        return values

    @field_validator("trade_risk_profile")
    @classmethod
    def _valid_trade_risk_profile(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value not in {"low", "mid", "high"}:
            raise ValueError("EZCHAIN_TRADE_RISK_PROFILE must be one of low, mid, high")
        return value

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def _valid_trusted_proxies(cls, values: list[str]) -> list[str]:
        """Refuse a typo and a list that trusts the whole internet."""
        cleaned: list[str] = []
        for value in values:
            item = value.strip()
            if not item:
                continue
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"EZCHAIN_TRUSTED_PROXY_CIDRS contains an invalid network: {item!r}"
                ) from exc
            if network.prefixlen == 0:
                raise ValueError(
                    "EZCHAIN_TRUSTED_PROXY_CIDRS must not trust every address; "
                    "list the proxy's own network"
                )
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def _validate_production(self) -> Settings:
        """Refuse an unsafe boot, naming the exact configuration key."""
        if self.execution_mode == "live":
            # One derivation decides the mode. A live start without a signed record for
            # this build refuses with the record's name, not a stack trace.
            from .mode import LiveGateRefused, derive_execution_mode

            try:
                derive_execution_mode(self)
            except LiveGateRefused as exc:
                raise ValueError(str(exc)) from None
        if self.environment != "prod":
            return self

        if not self.auth_enabled:
            raise ValueError("EZCHAIN_AUTH_ENABLED must be true in prod")
        token = None if self.api_token is None else self.api_token.get_secret_value()
        if token is None or len(token) < MIN_PROD_TOKEN_LENGTH:
            raise ValueError(
                f"EZCHAIN_API_TOKEN must be set and at least {MIN_PROD_TOKEN_LENGTH} "
                "characters in prod"
            )
        if not token.isascii():
            raise ValueError("EZCHAIN_API_TOKEN must be ASCII in prod")
        if self.auto_create_schema:
            raise ValueError("EZCHAIN_AUTO_CREATE_SCHEMA must be false in prod")
        if self.database_url == DEFAULT_DATABASE_URL:
            raise ValueError("EZCHAIN_DATABASE_URL must not use the local development default")
        try:
            password = make_url(self.database_url).password
        except Exception as exc:  # noqa: BLE001 - any parse failure is a bad production URL
            raise ValueError("EZCHAIN_DATABASE_URL must be a valid database URL") from exc
        if not password:
            raise ValueError("EZCHAIN_DATABASE_URL must include a password in prod")
        if self.data_mode == "fixture":
            raise ValueError("EZCHAIN_DATA_MODE must not be fixture in prod")
        if "*" in self.cors_origins:
            raise ValueError("EZCHAIN_CORS_ORIGINS must not contain '*' in prod")
        if self.read_rate_limit_per_minute == 0:
            raise ValueError("EZCHAIN_READ_RATE_LIMIT_PER_MINUTE must be greater than zero in prod")
        if self.write_rate_limit_per_minute == 0:
            raise ValueError(
                "EZCHAIN_WRITE_RATE_LIMIT_PER_MINUTE must be greater than zero in prod"
            )
        if self.paper_no_risk:
            raise ValueError("EZCHAIN_PAPER_NO_RISK must be false in prod")
        return self

    @property
    def plugin_path_list(self) -> list[str]:
        return [item.strip() for item in self.plugin_paths.split(",") if item.strip()]

    @property
    def risk_profile(self) -> str | None:
        return self.trade_risk_profile

    @property
    def trade_profile(self) -> str | None:
        return self.trade_risk_profile

    def live_spend_limits(self) -> LiveSpendLimits:
        """The live budget in the type the pipeline enforces.

        One home for the numbers: the pipeline never reads an environment variable, and
        the settings surface and the gate cannot disagree. A chain not listed here is not
        enabled, and an empty list enables none.
        """
        return LiveSpendLimits(
            max_order_minor=self.live_max_order_minor,
            max_daily_notional_minor=self.live_max_daily_notional_minor,
            max_daily_loss_minor=self.live_max_daily_loss_minor,
            enabled_chains=frozenset(
                chain.strip() for chain in self.live_enabled_chains if chain.strip()
            ),
            strategy_gates={
                strategy_id: LiveStrategyGate(strategy_id=strategy_id, version=version)
                for strategy_id, version in self.live_strategy_gate_versions.items()
                if strategy_id.strip() and version.strip()
            },
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

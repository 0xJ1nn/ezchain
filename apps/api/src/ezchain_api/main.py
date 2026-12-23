# SPDX-License-Identifier: AGPL-3.0-or-later
"""ezCHAIN API entrypoint."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from ezchain_adapters import (
    CetusClient,
    DecimalsResolver,
    DexScreenerClient,
    GeckoTerminalClient,
    HttpQuoteProvider,
    JsonApiClient,
    JupiterClient,
    KyberSwapClient,
    LifiClient,
    OsmosisSqsClient,
    ProviderBudgetManager,
    ProviderKeyUnavailable,
    QuoteProvider,
    QuoteRouter,
    StonfiClient,
    VeloraClient,
)
from ezchain_adapters.chains.rpc_simulate import HttpJsonRpcCall
from ezchain_adapters.metadata import TokenMetadataClient
from ezchain_adapters.safety import TokenSafetyChecker
from ezchain_engine import KillSwitchExecutor, PluginHost, PluginRegistry, StrategyScheduler
from ezchain_executor import IdentityStore

from .auth import BearerAuthMiddleware
from .bootstrap import BootstrapState
from .composition import verify_composition
from .config import Settings, get_settings
from .db import session_factory
from .errors import request_validation_error
from .observability import (
    ObservabilityMiddleware,
    VenueLatencyProvider,
    configure_logging,
)
from .rate_limit import ReadRateLimitMiddleware
from .routers import (
    account,
    agent,
    agent_permissions,
    alerts,
    approvals,
    backtests,
    buckets,
    devices,
    discovery,
    graph,
    live_orders,
    markets,
    metadata,
    paper,
    plugins,
    protection,
    provider_keys,
    risk,
    signals,
    strategies,
    stream,
    system,
    trade_policy,
    vault,
    watchlist,
)
from .services import executor_reconcile, onchain_reconcile
from .services import provider_keys as provider_key_service
from .services.alerts import MetadataAlertRunner
from .services.chain_rpc import ChainRpc
from .services.executor import PaperOrderExecutor
from .services.graph import PaperGraphRuntime
from .services.key_rotation import KeyRotationService
from .services.live_execution import build_live_execution
from .services.market_browse import MarketBrowse
from .services.market_monitor import MarketMonitor
from .services.paper import freshness_from_settings
from .services.plugin_runtime import PaperPluginRuntime
from .services.provider_secrets import build_secret_cipher
from .services.stream import StreamHub
from .services.system_flags import read_kill_switch
from .version import PRODUCT_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = get_settings()
    # The first bootstrap attempt may fail while the database is still starting;
    # /readyz retries it and stays unready until it has succeeded.
    app.state.bootstrap = BootstrapState()
    app.state.bootstrap.attempt(settings)

    dexscreener = DexScreenerClient()
    gecko = GeckoTerminalClient()
    decimals = DecimalsResolver(gecko)
    # Jupiter's documented keyed limit is one request per second. The bounded budget
    # wraps its client so concurrent quotes wait instead of bursting past it.
    provider_budget = ProviderBudgetManager()
    provider_cipher = build_secret_cipher(settings)

    async def jupiter_api_key() -> str | None:
        """Resolve the workspace key per request so create and revoke take effect now."""

        def load() -> str | None:
            try:
                with session_factory()() as session:
                    return provider_key_service.resolve_secret(
                        session,
                        workspace_id=settings.workspace_id,
                        provider="jupiter",
                        cipher=provider_cipher,
                    )
            except provider_key_service.ProviderKeyNotFound:
                return None
            except provider_key_service.ProviderKeyError as exc:
                # A stored key that cannot be decrypted must fail the provider call, not
                # silently downgrade to the keyless endpoint. Retryability follows the
                # store's: a rotated identity or deleted entry never fixes itself.
                raise ProviderKeyUnavailable(
                    "the stored Jupiter key is unavailable", retryable=exc.retryable
                ) from exc

        return await asyncio.to_thread(load)

    jupiter = JupiterClient(budget=provider_budget, api_key_provider=jupiter_api_key)
    app.state.provider_budget = provider_budget
    # One instance per provider: each owns its own bucket, cache and circuit breaker, so a
    # provider that starts failing cannot slow the ones that still answer.
    providers: list[HttpQuoteProvider] = [
        KyberSwapClient(decimals=decimals),
        VeloraClient(decimals=decimals),
        LifiClient(decimals=decimals),
        CetusClient(decimals=decimals),
        StonfiClient(decimals=decimals),
        OsmosisSqsClient(decimals=decimals),
        jupiter,
    ]
    clients: list[JsonApiClient] = [dexscreener, gecko, *providers]
    for client in clients:
        await client.__aenter__()
    app.state.dexscreener = dexscreener
    # Token safety is the built-in ``data_source`` slot implementation (ADR-0047). One
    # client, so its bucket, cache and breaker are shared by every discovery read.
    safety_checker = TokenSafetyChecker()
    await safety_checker.__aenter__()
    app.state.safety_checker = safety_checker
    clients.append(safety_checker)
    # Reuse the opened DexScreener client so metadata reads leave the process through the
    # shared, paced HTTP client. Without a key there is no Birdeye enrichment: this is the
    # free-source path only. The fetcher owns no client, so shutdown closes nothing twice.
    app.state.metadata_fetcher = TokenMetadataClient(dexscreener=dexscreener)
    # Alert rules are evaluated here, not in the browser, so a closed app still watches
    # the tokens the user configured. An exit rule only arms the protection path.
    alert_runner = MetadataAlertRunner(
        session_factory(),
        app.state.metadata_fetcher,
        interval_seconds=settings.engine_interval_seconds,
        mode=settings.execution_mode,
    )
    alert_task = asyncio.create_task(alert_runner.run_forever())
    app.state.metadata_alerts = alert_runner
    # Candle history uses the same GeckoTerminal client as decimals resolution.
    app.state.geckoterminal = gecko
    app.state.quote_router = QuoteRouter(
        # Each provider is timed at its own call boundary, so
        # ``ezchain_venue_latency_seconds`` measures the venue and not the ladder. The
        # wrapper forwards ``kind``, ``supports``, ``breaker_state`` and
        # ``record_timeout``, so the circuit breaker stays the provider's own. The cast is
        # the wrapper's dynamic ``kind``: the protocol declares it as a class variable,
        # which a per-instance wrapper cannot state structurally.
        providers=cast(
            "list[QuoteProvider]",
            [VenueLatencyProvider(provider) for provider in providers],
        ),
        dexscreener=dexscreener,
        freshness=freshness_from_settings(settings),
    )

    def kill_switch_active() -> bool:
        """Read the persisted flag per order so arming applies across processes."""
        with session_factory()() as session:
            return read_kill_switch(session, settings).active

    executor = KillSwitchExecutor(
        PaperOrderExecutor(session_factory(), settings, dexscreener, app.state.quote_router),
        kill_switch_active,
    )
    # A live process trades through the live pipeline or not at all: the paper service
    # refuses the live book. Nothing here can switch live on; a missing precondition leaves
    # the live routes at 503 and names itself in the readiness report.
    settle_task: asyncio.Task[None] | None = None
    live = await build_live_execution(
        settings,
        session_factory(),
        dexscreener=dexscreener,
        jupiter=jupiter,
        call=HttpJsonRpcCall(),
    )
    if live is not None:
        app.state.live_execution = live
        settle_task = asyncio.create_task(live.settle_forever())
        executor = KillSwitchExecutor(live, kill_switch_active)
    app.state.order_executor = executor
    # Fail at startup, not on the first order, if a collaborator every order route needs
    # was not wired. The routes read the same state directly; there is no fallback path.
    verify_composition(app)

    # Rotation and revocation are Red actions. The registry is process state; the audit
    # line is durable in the database. Signing through it needs a vault client, wired
    # separately, so this surface can rotate and audit before one exists.
    app.state.key_rotation = KeyRotationService(session_factory=session_factory())
    # The public identity list beside the encrypted vault: handles and policies only.
    # Unset means no identity surface, and the route says so instead of guessing a path.
    if settings.identity_store_path:
        app.state.identity_store = IdentityStore(Path(settings.identity_store_path))

    # The boot pass over the executor's durable outbox. A claim written before a crash
    # is reconciled before new work starts, so a restarted process never broadcasts a
    # second order under a key that may already have reached a venue. Unconfigured
    # (no outbox path or no chain endpoint) it runs nothing rather than guessing.
    chain_rpc = ChainRpc.from_settings(settings)
    app.state.chain_rpc = chain_rpc
    verifier: onchain_reconcile.ChainVerifier | None = None
    verifier_task: asyncio.Task[None] | None = None
    if chain_rpc is not None:
        await executor_reconcile.reconcile_outbox_on_boot(
            settings, session_factory(), chain_rpc.status_readers()
        )
        # The chain-side watch: one pass now, then every interval, so a running
        # deployment notices an altered balance without an operator asking.
        verifier = onchain_reconcile.build_chain_verifier(
            settings, session_factory(), chain_rpc.balance_readers()
        )
        if verifier is not None:
            verifier_task = asyncio.create_task(verifier.run_forever())
    app.state.chain_verifier = verifier

    # One context builder for the scheduler and the HTTP dry run. It owns candle and
    # ledger reads; the engine only sees the frozen EvalContext contract.
    graph_runtime = PaperGraphRuntime(
        gecko, dexscreener, settings.data_mode, settings.execution_mode
    )
    app.state.graph_runtime = graph_runtime

    plugin_registry = PluginRegistry(paths=settings.plugin_path_list)
    plugin_host = PluginHost(
        timeout_seconds=settings.plugin_timeout_seconds,
        memory_mb=settings.plugin_memory_mb,
        cpu_seconds=settings.plugin_cpu_seconds,
    )
    plugin_runtime = PaperPluginRuntime(gecko, dexscreener, settings, plugin_registry)
    app.state.plugin_registry = plugin_registry
    app.state.plugin_host = plugin_host
    app.state.plugin_runtime = plugin_runtime

    scheduler: StrategyScheduler | None = None
    scheduler_task: asyncio.Task[None] | None = None
    if settings.engine_inline:
        scheduler = StrategyScheduler(
            session_factory(),
            dexscreener,
            executor,
            graph_runtime=graph_runtime,
            plugin_runtime=plugin_runtime,
            plugin_host=plugin_host,
            plugin_registry=plugin_registry,
            interval_seconds=settings.engine_interval_seconds,
            max_mark_age_seconds=settings.max_mark_age_seconds,
            mode=settings.execution_mode,
        )
        scheduler_task = asyncio.create_task(scheduler.run_forever())

    monitor: MarketMonitor | None = None
    monitor_task: asyncio.Task[None] | None = None
    if settings.market_scan_inline:
        monitor = MarketMonitor(session_factory(), dexscreener, settings)
        monitor_task = asyncio.create_task(monitor.run_forever())
    app.state.market_monitor = monitor

    try:
        yield
    finally:
        if settle_task is not None:
            settle_task.cancel()
            with suppress(asyncio.CancelledError):
                await settle_task
        alert_runner.stop()
        alert_task.cancel()
        with suppress(asyncio.CancelledError):
            await alert_task
        if monitor is not None:
            monitor.stop()
        if monitor_task is not None:
            try:
                await asyncio.wait_for(monitor_task, timeout=5)
            except TimeoutError:
                monitor_task.cancel()
                with suppress(asyncio.CancelledError):
                    await monitor_task
        if scheduler is not None:
            scheduler.stop()
        if scheduler_task is not None:
            await scheduler_task
        await plugin_host.close_all()
        if verifier is not None:
            verifier.stop()
        if verifier_task is not None:
            await verifier_task
        if chain_rpc is not None:
            await chain_rpc.aclose()
        # A browse scan may still be reading through a client that is about to close.
        browse = getattr(app.state, "market_browse", None)
        if isinstance(browse, MarketBrowse):
            await browse.close()
        for client in clients:
            await client.__aexit__(None, None, None)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="ezCHAIN API",
        version=PRODUCT_VERSION,
        description="Live market browsing and paper execution. No keys, no live money.",
        lifespan=lifespan,
    )
    # One process-wide hub: producers append a session's trace tail here and every SSE or
    # WebSocket client on that session follows the same channel.
    app.state.stream_hub = StreamHub()
    # Later additions are outermost: access logs wrap CORS, and CORS wraps auth so a
    # 401 still carries CORS headers for the browser. The read limiter runs inside
    # auth so it can see the resolved principal.
    app.add_middleware(ReadRateLimitMiddleware, settings=settings)
    app.add_middleware(
        BearerAuthMiddleware,
        settings=settings,
        session_factory=session_factory(),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    app.add_middleware(ObservabilityMiddleware)

    app.add_exception_handler(RequestValidationError, cast(Any, request_validation_error))

    app.include_router(system.router)
    app.include_router(markets.router)
    app.include_router(metadata.router)
    app.include_router(signals.router)
    app.include_router(stream.router)
    app.include_router(discovery.router)
    app.include_router(devices.router)
    app.include_router(paper.router)
    app.include_router(live_orders.router)
    app.include_router(approvals.router)
    app.include_router(vault.router)
    app.include_router(account.router)
    app.include_router(strategies.router)
    app.include_router(graph.router)
    app.include_router(backtests.router)
    app.include_router(plugins.router)
    app.include_router(agent.router)
    app.include_router(agent_permissions.router)
    app.include_router(buckets.router)
    app.include_router(protection.router)
    app.include_router(provider_keys.router)
    app.include_router(trade_policy.router)
    app.include_router(risk.router)
    app.include_router(watchlist.router)
    app.include_router(alerts.router)
    return app


app = create_app()

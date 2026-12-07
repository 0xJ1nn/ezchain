# SPDX-License-Identifier: AGPL-3.0-or-later
"""Installed plugin catalogue, local install, enablement, capabilities, logs and limits.

Installation is an operator action on a local folder: the manifest is read and validated
before any plugin module is imported, and nothing is downloaded. Plugins are off until an
operator enables them; a disabled plugin cannot enter the context builder, so it cannot
propose an intent. Everything a plugin proposes still goes through the engine's ordinary
risk path — this router never creates an order.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_engine import PluginHost, PluginNotFound, PluginRecord, PluginRegistry
from ezchain_sdk import (
    MANIFEST_FILENAME,
    ManifestError,
    ParamsError,
    check_compatible,
    load_manifest,
    validate_params,
)

from ..config import Settings, get_settings
from ..deps import get_plugin_host, get_plugin_registry, get_session
from ..models import StrategyRow, StrategyRunRow
from ..services.plugin_runtime import DEFAULT_ENABLEMENT, PluginEnablement

router = APIRouter(prefix="/api/v1/plugins", tags=["plugins"])


class PluginParamsIn(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


class PluginInstallIn(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


def _not_found(plugin_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "PLUGIN_NOT_FOUND", "message": f"unknown plugin {plugin_id}"},
    )


def _refusal(code: str, message: str, *, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _enablement(request: Request) -> PluginEnablement:
    """The process-local on/off state, shared with the context builder by default."""
    current = getattr(request.app.state, "plugin_enablement", None)
    if not isinstance(current, PluginEnablement):
        current = DEFAULT_ENABLEMENT
        request.app.state.plugin_enablement = current
    return current


def _require(plugin_id: str, registry: PluginRegistry) -> PluginRecord:
    try:
        return registry.get(plugin_id)
    except PluginNotFound as exc:
        raise _not_found(plugin_id) from exc


@router.get("")
def list_plugins(
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    catalog = registry.catalog()
    enabled = _enablement(request).snapshot()
    for plugin in catalog.get("plugins", []):
        plugin["enabled"] = enabled.get(plugin.get("id"), False)
    catalog["enabled"] = enabled
    return catalog


@router.post("/install")
def install_plugin(
    payload: PluginInstallIn,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    """Validate a local folder's manifest, then add it to the catalogue. No import, no fetch."""
    root = Path(payload.path).expanduser().resolve()
    manifest_path = root / MANIFEST_FILENAME
    if not root.is_dir():
        raise _refusal("PLUGIN_PATH_MISSING", f"plugin folder does not exist: {root}")
    if not manifest_path.is_file():
        raise _refusal("PLUGIN_MANIFEST_MISSING", f"no {MANIFEST_FILENAME} in {root}")
    try:
        manifest = load_manifest(manifest_path)
        check_compatible(manifest)
    except ManifestError as exc:
        raise _refusal(exc.code, exc.message) from exc
    paths = [str(item) for item in registry.paths]
    if str(root) not in paths:
        paths.append(str(root))
        registry.paths = paths
        registry.reload()
    record = _require(manifest.id, registry)
    return {
        "plugin": record.to_dict(),
        "issues": [issue.to_dict() for issue in registry.issues],
    }


@router.post("/reload")
async def reload_plugins(
    registry: PluginRegistry = Depends(get_plugin_registry),
    host: PluginHost = Depends(get_plugin_host),
) -> dict[str, Any]:
    """Rescan installed entry points and configured paths, then retire live workers."""
    registry.reload()
    await host.close_all()
    return registry.catalog()


@router.get("/{plugin_id}")
def get_plugin(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    body = _require(plugin_id, registry).to_dict()
    body["enabled"] = _enablement(request).is_enabled(plugin_id)
    return body


@router.post("/{plugin_id}/enable")
def enable_plugin(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    _require(plugin_id, registry)
    _enablement(request).enable(plugin_id)
    return {"plugin_id": plugin_id, "enabled": True}


@router.post("/{plugin_id}/disable")
def disable_plugin(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    _require(plugin_id, registry)
    _enablement(request).disable(plugin_id)
    return {"plugin_id": plugin_id, "enabled": False}


@router.get("/{plugin_id}/capabilities")
def plugin_capabilities(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    manifest = _require(plugin_id, registry).manifest
    return {
        "plugin_id": plugin_id,
        "enabled": _enablement(request).is_enabled(plugin_id),
        "permissions": list(manifest.permissions),
        "entrypoint": manifest.entrypoint,
        "chains": list(manifest.chains),
        "venues": list(manifest.venues),
        "modes": list(manifest.modes),
        "sdk": manifest.sdk,
    }


@router.get("/{plugin_id}/logs")
def plugin_logs(
    plugin_id: str,
    registry: PluginRegistry = Depends(get_plugin_registry),
    session: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Bounded diagnostics from this plugin's own strategy runs, newest first."""
    _require(plugin_id, registry)
    rows = session.execute(
        select(StrategyRunRow.created_at, StrategyRunRow.inputs)
        .join(StrategyRow, StrategyRunRow.strategy_id == StrategyRow.id)
        .where(StrategyRow.plugin_id == plugin_id)
        .order_by(StrategyRunRow.created_at.desc(), StrategyRunRow.id.desc())
        .limit(limit)
    ).all()
    entries: list[dict[str, Any]] = []
    for created_at, inputs in rows:
        if not isinstance(inputs, dict):
            continue
        for item in inputs.get("logs") or ():
            if isinstance(item, dict) and len(entries) < limit:
                entries.append({**item, "plugin_id": plugin_id, "at": created_at.isoformat()})
    return {"plugin_id": plugin_id, "logs": entries, "truncated": len(entries) >= limit}


@router.get("/{plugin_id}/limits")
def plugin_limits(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """The limits the host will enforce, not a request the plugin may widen."""
    _require(plugin_id, registry)
    return {
        "plugin_id": plugin_id,
        "enabled": _enablement(request).is_enabled(plugin_id),
        "host": {
            "timeout_s": settings.plugin_timeout_seconds,
            "memory_mb": settings.plugin_memory_mb,
            "cpu_s": settings.plugin_cpu_seconds,
        },
        "allocation": {
            "max_notional_usd": str(settings.max_position_usd),
            "max_positions": settings.max_open_positions,
            "max_daily_loss_usd": str(settings.max_daily_loss_usd),
        },
        "proposes_only": True,
    }


@router.post("/{plugin_id}/validate")
def validate_plugin_config(
    plugin_id: str,
    payload: PluginParamsIn,
    registry: PluginRegistry = Depends(get_plugin_registry),
) -> dict[str, Any]:
    """Validate and default a configuration without creating a strategy."""
    record = _require(plugin_id, registry)
    try:
        config = validate_params(record.manifest.params_schema, payload.config)
    except ParamsError as exc:
        raise HTTPException(
            status_code=422,
            detail={**exc.to_dict(), "retryable": False},
        ) from exc
    return {"plugin_id": plugin_id, "config": config, "manifest_sha256": record.manifest_sha256}


@router.get("/{plugin_id}/health")
def plugin_health(
    plugin_id: str,
    request: Request,
    registry: PluginRegistry = Depends(get_plugin_registry),
    host: PluginHost = Depends(get_plugin_host),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    record = _require(plugin_id, registry)
    quarantined = host.quarantined()
    strategy_ids = set(
        session.scalars(select(StrategyRow.id).where(StrategyRow.plugin_id == plugin_id)).all()
    )
    return {
        "plugin_id": plugin_id,
        "enabled": _enablement(request).is_enabled(plugin_id),
        "status": "available",
        "manifest_sha256": record.manifest_sha256,
        "quarantined_strategies": {
            strategy_id: reason
            for strategy_id, reason in quarantined.items()
            if strategy_id in strategy_ids
        },
    }

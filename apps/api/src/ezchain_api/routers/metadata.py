# SPDX-License-Identifier: AGPL-3.0-or-later
"""The token metadata router: one read per token, with provenance and fail-closed checks.

The response is a read model, not a verdict. Every value is wrapped with its unit, a
``known`` flag, the source that was asked and when that source answered. Unknown stays
null, a window longer than the pair's age is null, and a source outage returns the values
that are known together with a reason code. Nothing in this module calls a provider
directly: the adapter fetches server-side, and a Birdeye enrichment is only attempted
when a user credential has been supplied to that adapter.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ezchain_adapters.metadata import TokenMetadataClient

from ..actor import ACTOR_AGENT, from_principal
from ..config import Settings, get_settings
from ..deps import get_session
from ..schemas import SourceOut
from ..services import agent_permissions, alerts
from ..services.metadata.service import MetadataFetcher, MetadataService

router = APIRouter(tags=["metadata"])


class MetricOut(BaseModel):
    """One displayed value with the source and observation time behind it."""

    value: str | bool | None = None
    known: bool = False
    unit: str
    source: SourceOut | None = None
    observed_at: str | None = None


class CheckOut(BaseModel):
    """A safety verdict. ``unknown`` is a first-class status, never a false pass."""

    status: Literal["pass", "fail", "unknown"] = "unknown"
    value: str | bool | None = None
    reason: str | None = None
    source: SourceOut | None = None
    observed_at: str | None = None


class WindowOut(BaseModel):
    price_change_pct: MetricOut
    buys: MetricOut
    sells: MetricOut
    buy_volume_usd: MetricOut
    sell_volume_usd: MetricOut
    buying_makers: MetricOut
    selling_makers: MetricOut
    bsr: MetricOut


class MarketOut(BaseModel):
    price_usd: MetricOut
    market_cap_usd: MetricOut
    fdv_usd: MetricOut
    liquidity_usd: MetricOut
    liquidity_change_pct: MetricOut


class LiquidityOut(BaseModel):
    state: MetricOut
    lp_burned_pct: MetricOut
    lp_locked_pct: MetricOut
    lp_lock_duration_seconds: MetricOut


class HoldersOut(BaseModel):
    count: MetricOut
    change_h1_pct: MetricOut
    top_10_pct: MetricOut
    dev_holdings_pct: MetricOut


class SafetyOut(BaseModel):
    checks: dict[str, CheckOut]
    buy_tax_pct: MetricOut
    sell_tax_pct: MetricOut


class ProfileTagsOut(BaseModel):
    """Evidence-led tags. A null tag means the sources answered nothing for it."""

    chain: str | None = None
    type: str | None = None
    age: str | None = None
    liquidity: str | None = None
    risk: str | None = None


class ProfileOut(BaseModel):
    """The coin's tags, its default exit profile and any warning the user should see."""

    tags: ProfileTagsOut
    default_exit_profile: str
    warnings: list[str] = Field(default_factory=list)


class TokenMetadataOut(BaseModel):
    chain: str
    address: str
    symbol: MetricOut
    name: MetricOut
    market: MarketOut
    liquidity: LiquidityOut
    holders: HoldersOut
    pair_age_seconds: MetricOut
    windows: dict[str, WindowOut]
    safety: SafetyOut
    profile: ProfileOut
    degraded: list[str] = Field(default_factory=list)


def get_metadata_fetcher(request: Request) -> MetadataFetcher:
    """The process fetcher, or a keyless one for an embedder that did not configure it.

    No credential is read from a browser request. A deployment that wants Birdeye
    enrichment supplies a client with a user-provided key on the application state; a
    process without one keeps the free-source path.
    """
    configured = getattr(request.app.state, "metadata_fetcher", None)
    return configured if configured is not None else TokenMetadataClient()


def get_metadata_service(request: Request) -> MetadataService:
    """One service per application, so the short per-token cache survives across reads."""
    service = getattr(request.app.state, "metadata_service", None)
    if service is None:
        service = MetadataService(fetcher=get_metadata_fetcher(request))
        request.app.state.metadata_service = service
    return service


@router.get("/api/tokens/{chain}/{address}/metadata", response_model=TokenMetadataOut)
async def token_metadata(
    chain: str,
    address: str,
    service: MetadataService = Depends(get_metadata_service),
) -> TokenMetadataOut:
    """Market, liquidity, holders, per-window activity and safety checks for one token.

    The response never claims more than the sources answered. A missing field is null
    with ``known: false``; a window older than the pair is null with a reason under
    ``degraded``; and a failed source contributes a reason instead of invented values.
    """
    result: dict[str, Any] = await service.read(chain, address)
    return TokenMetadataOut.model_validate(result)


class MetadataAlertIn(BaseModel):
    """A threshold on one served metadata field over one activity window."""

    field: str
    direction: Literal["down", "up"]
    threshold_pct: str
    window: str
    action: Literal["notify", "exit"] = "notify"


class MetadataAlertOut(BaseModel):
    id: str
    chain: str
    token_address: str
    field: str
    direction: str
    threshold_pct: str
    window: str
    action: str
    created_at: str | None = None
    last_triggered_at: str | None = None


class MetadataAlertEventOut(BaseModel):
    id: str
    rule_id: str
    code: str
    detail: str
    arm_id: str | None = None
    triggered_at: str


def _rule_refusal(exc: alerts.AlertRuleError) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _owner(request: Request, settings: Settings) -> str:
    """The user this request acts for, so one principal never reads or writes another's rule.

    A rule is per person, not per workspace: an ``exit`` rule arms the position a person
    would sell, so listing, deleting and the fired log are scoped to the caller. An absent
    credential is the single-workspace deployment the rest of the API already serves, and
    it acts as the workspace, exactly like the permission routes.
    """
    actor = from_principal(getattr(request.state, "principal", None))
    return actor.principal or settings.workspace_id


def _guard_write(
    request: Request, session: Session, settings: Settings, change: str, action: str
) -> str:
    """Decide one alert write before it lands and return the owner it is stamped with.

    A rule outlives the app, so an agent's write goes through the same permission mode as a
    strategy or a protection change: ``read_only`` refuses, ``ask`` holds and ``auto``
    allows. A person is not gated. An ``exit`` rule arms a reduce-only sell of a position,
    which no agent key may do even in ``auto``: the person arming the exit is the one who
    owns what it sells.
    """
    actor = from_principal(getattr(request.state, "principal", None))
    try:
        agent_permissions.gate_configure(
            session,
            actor=actor,
            settings=settings,
            change=change,
        )
    except agent_permissions.ConfigureError as exc:
        raise agent_permissions.configure_http(exc) from exc
    if action == "exit" and actor.kind == ACTOR_AGENT:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "METADATA_ALERT_AGENT_WRITE_REFUSED",
                "message": "an exit rule arms a position, so only a person may create it",
                "retryable": False,
            },
        )
    return _owner(request, settings)


@router.post(
    "/api/tokens/{chain}/{address}/alerts", response_model=MetadataAlertOut, status_code=200
)
def create_metadata_alert(
    chain: str,
    address: str,
    payload: MetadataAlertIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MetadataAlertOut:
    """Persist one rule for the caller. A repeated rule with the same terms returns the row."""
    owner = _guard_write(request, session, settings, "metadata.alert.create", payload.action)
    try:
        row = alerts.add_rule(
            session,
            owner=owner,
            chain=chain,
            token_address=address,
            field=payload.field,
            direction=payload.direction,
            threshold_pct=payload.threshold_pct,
            window=payload.window,
            action=payload.action,
            now=datetime.now(UTC),
            mode=settings.execution_mode,
        )
    except alerts.AlertRuleError as exc:
        raise _rule_refusal(exc) from exc
    return MetadataAlertOut.model_validate(alerts.rule_to_dict(row))


@router.get("/api/tokens/{chain}/{address}/alerts", response_model=list[MetadataAlertOut])
def list_metadata_alerts(
    chain: str,
    address: str,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> list[MetadataAlertOut]:
    """The caller's own rules on one token, never another owner's."""
    return [
        MetadataAlertOut.model_validate(row)
        for row in alerts.list_rules(
            session, owner=_owner(request, settings), chain=chain, token_address=address
        )
    ]


@router.delete("/api/tokens/{chain}/{address}/alerts/{rule_id}", response_model=dict[str, bool])
def delete_metadata_alert(
    chain: str,
    address: str,
    rule_id: str,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Remove a rule the caller owns; another owner's rule is never removed."""
    owner = _guard_write(request, session, settings, "metadata.alert.delete", "delete")
    row = session.get(alerts.MetadataAlertRuleRow, rule_id)
    if row is None or row.chain != chain or row.token_address != address or row.owner != owner:
        return {"removed": False}
    return {"removed": alerts.remove_rule(session, rule_id, owner=owner)}


@router.get(
    "/api/tokens/{chain}/{address}/alerts/fired", response_model=list[MetadataAlertEventOut]
)
def fired_metadata_alerts(
    chain: str,
    address: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> list[MetadataAlertEventOut]:
    """Alerts the caller's own rules already raised, newest first. Missing data never appears."""
    return [
        MetadataAlertEventOut.model_validate(row)
        for row in alerts.events(
            session,
            owner=_owner(request, settings),
            chain=chain,
            token_address=address,
            limit=limit,
        )
    ]

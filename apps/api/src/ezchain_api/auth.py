# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bearer authentication and operational endpoint boundaries.

Reads stay open by default for a self-hosted workspace. Every non-read route under
``/api/`` requires a principal, either the deployment ``EZCHAIN_API_TOKEN`` (admin) or a
scoped key created through ``POST /api/v1/agent/keys``.

A hosted deployment that serves agents should set ``EZCHAIN_REQUIRE_AUTH_FOR_READS=true``
so even reads need a ``read`` scope.

The endpoints at the API root fall into four classes. ``/healthz`` and ``/readyz`` are
public orchestration probes: they carry no ledger data and answer without a credential.
``/health`` and ``/metrics`` describe the process, the scheduler and paper order counts, so
they are served only to a loopback client or to a request carrying the deployment token.
The interactive schema under ``/docs``, ``/redoc`` and ``/openapi.json`` is a developer
surface and is loopback-only. ``/api/v1/agent/state`` aggregates the whole workspace, so it
needs a principal even when ordinary reads are open.

A few reads answer per caller: ``/api/v1/agent/buckets`` shows a person every capped agent and
a scoped key only its own row. Those routes stay open, but a credential that is supplied is
resolved so the answer is scoped to it. An absent credential reads the workspace view, which
is what keeps a self-hosted deployment without a token working exactly as before.

The client address is the TCP peer. ``X-Forwarded-For`` is read only when that peer is
loopback or listed in ``EZCHAIN_TRUSTED_PROXY_CIDRS``, which is empty by default; the
rightmost address the nearest proxy did not add is the client. A remote client cannot
claim loopback with a spoofed header.

The check lives in middleware rather than per-route dependencies so a route added later
is protected by default. A development process with no token permits protected requests
and logs one warning so the existing local workflow keeps working. That fallback never
applies to a non-loopback request for an operational endpoint: those fail closed.
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import re
from collections.abc import Callable, Iterable

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from .config import Settings
from .rate_limit import (
    LimiterMiddleware,
    RateLimiterMiddleware,
    RateLimitMiddleware,
    ReadRateLimiter,
    ReadRateLimitMiddleware,
)
from .services import api_keys, device_pairing

logger = logging.getLogger(__name__)

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
PROTECTED_PREFIX = "/api/"
READ_ONLY_POST_PATHS = frozenset(
    {
        "/api/v1/graph/validate",
        "/api/v1/graph/dry-run",
    }
)
# Process and ledger diagnostics. A loopback client may read them without a token;
# every other client needs the deployment token.
OPERATIONAL_PATHS = frozenset({"/health", "/metrics"})
# The interactive schema reveals every route and is not a product surface.
LOOPBACK_ONLY_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})
# Reads that aggregate the workspace need a principal even when ordinary reads are open.
AUTHENTICATED_READ_PATHS = frozenset(
    {
        "/api/v1/agent/state",
        "/api/v1/agent/permission-mode",
        "/api/v1/agent/permission-decisions",
        "/api/v1/agent/pin",
    }
)
# The one device route that is open: a device redeeming a code has no credential yet, and
# the code itself is the bearer secret. Every other device route needs a principal.
DEVICE_PAIR_PATH = "/api/v1/devices/pair"
# Reads whose answer depends on *who* is asking. They stay open like any other read — a
# self-hosted workspace must keep working without a token — but a credential that is
# supplied is resolved, because the answer is scoped to it. Without that step the route
# would answer for the whole workspace to a key that may only see its own row.
PRINCIPAL_READ_PREFIXES = (
    "/api/v1/agent/buckets",
    "/api/v1/agent/permission",
    "/api/v1/strategies",
    "/api/v1/paper/approvals",
    "/api/v1/backtests",
    "/api/v1/vault/rotation",
    "/api/v1/vault/identities",
)
_warned_missing_token = False


def reads_as_principal(method: str, path: str) -> bool:
    """True for a read whose answer is scoped to the resolved principal."""
    if method.upper() not in READ_METHODS:
        return False
    key = _path_key(path)
    return any(key == prefix or key.startswith(f"{prefix}/") for prefix in PRINCIPAL_READ_PREFIXES)


def _path_key(path: str) -> str:
    """Classify a path independently of a trailing slash."""
    return path.rstrip("/") or "/"


def _address(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not value:
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _in_networks(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address, networks: Iterable[str]
) -> bool:
    for value in networks:
        try:
            if address in ipaddress.ip_network(value, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_host(request: Request, settings: Settings) -> str | None:
    """The address used for the loopback test.

    The direct peer is authoritative unless it is loopback or a configured proxy. In
    those cases ``X-Forwarded-For`` is walked from the right, past loopback and trusted
    proxy hops, to the first address the nearest proxy did not add. A malformed hop is
    returned as-is so the loopback test fails closed.

    Reading the header from a loopback peer matters: a reverse proxy on the same host
    forwards public traffic from 127.0.0.1. Using the header there means a public client
    behind that proxy is still classified as remote. A remote peer can never reach this
    branch, so a spoofed header alone does not grant loopback.
    """
    peer = request.client.host if request.client is not None else None
    peer_address = _address(peer)
    if peer_address is None:
        return peer
    trusted = _in_networks(peer_address, settings.trusted_proxy_cidrs)
    if not peer_address.is_loopback and not trusted:
        return peer

    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        return peer
    hops = [part.strip() for part in forwarded.split(",") if part.strip()]
    local_hop: str | None = None
    for hop in reversed(hops):
        hop_address = _address(hop)
        if hop_address is None:
            return hop
        if hop_address.is_loopback:
            local_hop = hop
            continue
        if _in_networks(hop_address, settings.trusted_proxy_cidrs):
            continue
        return hop
    return local_hop or peer


def is_loopback_client(request: Request, settings: Settings) -> bool:
    address = _address(client_host(request, settings))
    return address is not None and address.is_loopback


def is_protected_request(method: str, path: str) -> bool:
    """True when the request can change state and therefore needs a principal."""
    return method.upper() not in READ_METHODS and path.startswith(PROTECTED_PREFIX)


def requires_auth(method: str, path: str, settings: Settings) -> bool:
    key = _path_key(path)
    if key == DEVICE_PAIR_PATH:
        return False
    if key.startswith("/api/v1/devices"):
        return True
    if key.startswith("/api/v1/agent/keys") or key.startswith("/api/v1/provider-keys"):
        return True
    if key in AUTHENTICATED_READ_PATHS:
        return True
    if key in OPERATIONAL_PATHS:
        return True
    if is_protected_request(method, path):
        return True
    return (
        settings.require_auth_for_reads
        and method.upper() in READ_METHODS
        and key.startswith(PROTECTED_PREFIX)
    )


def required_scope(method: str, path: str) -> str:
    """The least privilege a route requires. Admin routes win over the method."""
    key = _path_key(path)
    if key.startswith("/api/v1/devices"):
        if key in {DEVICE_PAIR_PATH, "/api/v1/devices/me"}:
            return "read"
        return "admin"
    if key.startswith("/api/v1/agent/keys") or key.startswith("/api/v1/provider-keys"):
        return "admin"
    if key.startswith("/api/v1/vault/keys"):
        return "admin"
    if key in OPERATIONAL_PATHS:
        return "admin"
    if method.upper() in READ_METHODS:
        return "read"
    if key.startswith("/api/v1/plugins/reload"):
        return "admin"
    if key.startswith("/api/v1/system/"):
        return "admin"
    if key in READ_ONLY_POST_PATHS:
        return "read"
    if key.startswith("/api/v1/plugins/") and key.endswith("/validate"):
        return "read"
    return "trade"


_APPROVAL_DECISION = re.compile(r"^/api/v1/paper/approvals/[^/]+/(?:approve|reject)$")


def device_request_denied(method: str, path: str, principal: api_keys.Principal) -> bool:
    """True when a paired device may not make this request at all.

    A device never holds admin, so every admin route is refused before the scope check.
    A write is allowed only where its one scope says so: paper orders for ``trade-paper``,
    an approve or reject for ``approve``, and the read-only preview posts for any device.
    Everything else is refused with ``DEVICE_SCOPE_DENIED`` rather than a generic 403.
    """
    if principal.device_id is None:
        return False
    key = _path_key(path)
    if required_scope(method, key) == "admin":
        return True
    if method.upper() in READ_METHODS or key in READ_ONLY_POST_PATHS:
        return False
    if key == "/api/v1/paper/orders":
        return "trade-paper" not in principal.device_scopes
    if _APPROVAL_DECISION.match(key):
        return "approve" not in principal.device_scopes
    return True


def _unauthorized(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={
            "detail": {
                "code": "UNAUTHORIZED",
                "message": message,
                "retryable": False,
            }
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def _not_found() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Not Found"})


def _forbidden(scope: str) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "detail": {
                "code": "FORBIDDEN",
                "message": f"this principal lacks the {scope!r} scope",
                "retryable": False,
            }
        },
    )


def _device_forbidden() -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "detail": {
                "code": "DEVICE_SCOPE_DENIED",
                "message": "this paired device's scope does not allow the request",
                "retryable": False,
            }
        },
    )


def _bearer_token(header: str | None) -> str | None:
    if header is None:
        return None
    scheme, separator, value = header.partition(" ")
    if not separator or scheme.lower() != "bearer" or not value:
        return None
    return value.strip() or None


class BearerAuthMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        settings: Settings,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        super().__init__(app)
        self._settings = settings
        self._session_factory = session_factory

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        key = _path_key(path)
        # Product routes do not pay for address parsing or a forwarded-header read.
        needs_loopback = key in LOOPBACK_ONLY_PATHS or key in OPERATIONAL_PATHS
        loopback = is_loopback_client(request, self._settings) if needs_loopback else False

        if key in LOOPBACK_ONLY_PATHS and not loopback:
            # The schema is a developer surface; a remote client cannot tell it exists.
            return _not_found()
        if key in OPERATIONAL_PATHS and loopback:
            return await call_next(request)
        if not requires_auth(request.method, path, self._settings):
            if not reads_as_principal(request.method, path):
                return await call_next(request)
            # A read whose answer is scoped to the caller: resolve the credential, but do
            # not turn a missing or unusable one into a 401 on a route that is otherwise
            # open. An absent principal reads the workspace view, as it did before.
            principal = self._read_principal(request)
            if principal is not None:
                request.state.principal = principal
            return await call_next(request)
        # A remote operational request always needs a credential, even when auth is
        # explicitly disabled for the rest of the process.
        if not self._settings.auth_enabled and key not in OPERATIONAL_PATHS:
            return await call_next(request)

        expected = (
            None
            if self._settings.api_token is None
            else self._settings.api_token.get_secret_value()
        )
        supplied = _bearer_token(request.headers.get("authorization"))
        principal = self._principal(supplied, expected)

        if principal is None:
            if supplied is not None:
                return _unauthorized("missing or invalid bearer token")
            if (
                expected is None
                and self._settings.environment != "prod"
                and key not in OPERATIONAL_PATHS
            ):
                global _warned_missing_token
                if not _warned_missing_token:
                    _warned_missing_token = True
                    logger.warning(
                        "EZCHAIN_API_TOKEN is unset; allowing protected requests in %s. "
                        "Set a token before exposing this process.",
                        self._settings.environment,
                    )
                return await call_next(request)
            return _unauthorized("missing or invalid bearer token")

        scope = required_scope(request.method, request.url.path)
        if device_request_denied(request.method, request.url.path, principal):
            return _device_forbidden()
        if not principal.has_scope(scope):
            return _forbidden(scope)
        request.state.principal = principal
        return await call_next(request)

    def _principal(self, supplied: str | None, expected: str | None) -> api_keys.Principal | None:
        """The principal a bearer token names, or ``None`` when it names none."""
        if supplied is None:
            return None
        if expected is not None and hmac.compare_digest(
            supplied.encode("utf-8"), expected.encode("utf-8")
        ):
            return api_keys.Principal(
                subject="deployment",
                scopes=frozenset(api_keys.SCOPES),
                legacy=True,
            )
        return self._resolve_key(supplied)

    def _read_principal(self, request: Request) -> api_keys.Principal | None:
        """The principal for an open read, or ``None`` when the caller brought no credential.

        A read is open by default, so an absent credential is not an error here: it reads the
        workspace view. A credential that is supplied but does not resolve is also treated as
        absent rather than refused, which keeps an open route open and leaves every
        ``401`` on the routes that require a principal. The response it gets is the one an
        anonymous caller gets, never a workspace-wide answer on a scoped key's behalf.
        """
        expected = (
            None
            if self._settings.api_token is None
            else self._settings.api_token.get_secret_value()
        )
        return self._principal(_bearer_token(request.headers.get("authorization")), expected)

    def _resolve_key(self, token: str) -> api_keys.Principal | None:
        if self._session_factory is None:
            return None
        pepper = (
            None
            if self._settings.api_key_pepper is None
            else self._settings.api_key_pepper.get_secret_value()
        )
        try:
            with self._session_factory() as session:
                row = api_keys.verify_token(session, token, pepper)
                if row is not None:
                    return api_keys.Principal(
                        subject=row.subject,
                        scopes=frozenset(row.scopes or []),
                        key_id=row.id,
                        write_limit=row.write_rate_limit_per_minute,
                        owner=row.owner,
                        allowed_resources=frozenset(row.allowed_resources or []),
                        max_notional_usd=row.max_notional_usd,
                    )
                device = device_pairing.verify_token(session, token, pepper)
                if device is not None:
                    return device_pairing.principal(device)
        except Exception:
            logger.exception("credential verification failed; denying the request")
            return None
        return None


__all__ = [
    "AUTHENTICATED_READ_PATHS",
    "DEVICE_PAIR_PATH",
    "LOOPBACK_ONLY_PATHS",
    "OPERATIONAL_PATHS",
    "PRINCIPAL_READ_PREFIXES",
    "PROTECTED_PREFIX",
    "READ_METHODS",
    "READ_ONLY_POST_PATHS",
    "BearerAuthMiddleware",
    "LimiterMiddleware",
    "RateLimitMiddleware",
    "RateLimiterMiddleware",
    "ReadRateLimitMiddleware",
    "ReadRateLimiter",
    "client_host",
    "device_request_denied",
    "is_loopback_client",
    "is_protected_request",
    "reads_as_principal",
    "required_scope",
    "requires_auth",
]

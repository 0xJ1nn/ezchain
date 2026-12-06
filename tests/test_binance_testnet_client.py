# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for the Binance Spot Testnet client outage handling (#683).

Recorded responses only. No live HTTP call is made.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest
from tools.testbench.binance import (
    TESTNET_BASE_URL,
    BinanceSpotTestnetClient,
    BinanceSpotTestnetCredentials,
    BinanceTestnetError,
)


def _creds() -> BinanceSpotTestnetCredentials:
    return BinanceSpotTestnetCredentials(
        api_key="test-key",
        api_secret="test-secret",
        base_url=TESTNET_BASE_URL,
    )


class _FakeResponse:
    def __init__(self, body: str, status: int = 200) -> None:
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _http_error(status: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url=f"{TESTNET_BASE_URL}/api/v3/ping",
        code=status,
        msg="error",
        hdrs=None,
        fp=io.BytesIO(body.encode("utf-8")),
    )


def test_502_html_retries_once_then_reports_testnet_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    html_502 = "<html><head><title>502 Bad Gateway</title></head><body>Bad Gateway</body></html>"

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        raise _http_error(502, html_502)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(BinanceTestnetError) as err:
        client.ping()

    assert calls["n"] == 2  # one bounded retry, then fail
    assert err.value.code == "TESTNET_UNAVAILABLE"
    assert err.value.status == 502
    message = str(err.value)
    assert "testnet unavailable" in message.lower()
    assert "502" in message
    assert "Bad Gateway" in message or "502" in message


def test_recvwindow_error_retries_once_then_reports_testnet_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    body = json.dumps(
        {"code": -1021, "msg": "Timestamp for this request is outside of the recvWindow."}
    )

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        raise _http_error(400, body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(BinanceTestnetError) as err:
        client.ping()

    assert calls["n"] == 2
    assert err.value.code == "TESTNET_UNAVAILABLE"
    assert err.value.status == 400
    message = str(err.value)
    assert "testnet unavailable" in message.lower()
    assert "recvWindow" in message or "-1021" in message or "Timestamp" in message


def test_real_api_error_minus_1013_fails_exactly_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    body = json.dumps(
        {
            "code": -1013,
            "msg": "Filter failure: MIN_NOTIONAL",
        }
    )

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        raise _http_error(400, body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(BinanceTestnetError) as err:
        client.ping()

    assert calls["n"] == 1  # no retry for a real API error
    assert err.value.code == "-1013"
    assert err.value.status == 400
    assert "MIN_NOTIONAL" in str(err.value)
    # It must NOT be reported as a testnet outage.
    assert err.value.code != "TESTNET_UNAVAILABLE"


def test_outage_recovers_on_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    html_502 = "<html><body>502 Bad Gateway</body></html>"

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(502, html_502)
        return _FakeResponse(json.dumps({"serverTime": 1}))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    result = client.ping()
    assert calls["n"] == 2
    assert result["serverTime"] == 1


def test_200_html_then_json_retries_once_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    html_200 = "<html><head><title>Gateway</title></head><body>blocked</body></html>"

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResponse(html_200, status=200)
        return _FakeResponse(json.dumps({"serverTime": 1}))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    result = client.ping()

    assert calls["n"] == 2
    assert result["serverTime"] == 1


def test_200_html_twice_retries_once_then_reports_testnet_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = BinanceSpotTestnetClient(_creds())
    calls = {"n": 0}
    html_200 = "<html><head><title>Gateway</title></head><body>blocked</body></html>"

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0) -> _FakeResponse:
        calls["n"] += 1
        return _FakeResponse(html_200, status=200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(BinanceTestnetError) as err:
        client.ping()

    assert calls["n"] == 2
    assert err.value.code == "TESTNET_UNAVAILABLE"
    assert err.value.status == 200
    assert "testnet unavailable" in str(err.value).lower()

"""Layer 1: REST client against a mocked cloud (TESTING.md C1–C13)."""

from __future__ import annotations

import re
import time

import aiohttp
import pytest

from custom_components.watts_home.api import TokenManager, TokenSet, WattsDevice, WattsHomeClient
from custom_components.watts_home.api.const import API_BASE_URL, TOKEN_URL, USER_AGENT
from custom_components.watts_home.api.exceptions import (
    WattsHomeApiError,
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
)
from custom_components.watts_home.api.retry import parse_retry_after

from .conftest import load_fixture

DEV = "dev-1"
ANY_API_URL = re.compile(rf"^{re.escape(API_BASE_URL)}/")


def ok(body):
    return {"json": {"errorNumber": 0, "errorMessage": None, "body": body}}


@pytest.fixture
def client(http):
    return WattsHomeClient(http.session, TokenManager(http.session, TokenSet("AT", "RT", time.time() + 3600)))


# C1–C3 -----------------------------------------------------------------------
async def test_c1_headers_and_c2_envelope(http, client):
    http.add("get", f"{API_BASE_URL}/Location", ok([{"locationId": "l1", "name": "Home"}]))
    locs = await client.get_locations()
    headers = http.calls("get")[0][3]
    assert [loc.id for loc in locs] == ["l1"]
    assert headers["Authorization"] == "Bearer AT" and headers["Api-Version"] == "2.0"
    assert headers["User-Agent"] == USER_AGENT and USER_AGENT.startswith("ha-watts-home/")


async def test_c3_error_number(http, client):
    http.add("get", f"{API_BASE_URL}/Device/{DEV}", {"json": {"errorNumber": 42, "errorMessage": "nope", "body": None}})
    with pytest.raises(WattsHomeApiError) as err:
        await client.get_device(DEV)
    assert err.value.error_number == 42 and "nope" in str(err.value)


# C4–C7 -----------------------------------------------------------------------
async def test_c4_401_refreshes_and_retries(http):
    c = WattsHomeClient(http.session, TokenManager(http.session, TokenSet("OLD", "RT", time.time() + 3600)))
    http.add("get", f"{API_BASE_URL}/Location", {"status": 401}, ok([]))
    http.add("post", TOKEN_URL, {"json": {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600}})
    assert await c.get_locations() == []
    auths = [call[3]["Authorization"] for call in http.calls("get")]
    assert auths == ["Bearer OLD", "Bearer NEW"]


async def test_c5_401_twice_is_auth_error(http):
    c = WattsHomeClient(http.session, TokenManager(http.session, TokenSet("OLD", "RT", time.time() + 3600)))
    http.add("get", f"{API_BASE_URL}/Location", {"status": 401})
    http.add("post", TOKEN_URL, {"json": {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600}})
    with pytest.raises(WattsHomeAuthError):
        await c.get_locations()


@pytest.mark.parametrize("status", [403, 404, 422, 500, 503])
async def test_c6_http_errors(http, client, status):
    http.add("get", f"{API_BASE_URL}/Device/{DEV}", {"status": status, "text": "err"})
    with pytest.raises(WattsHomeApiError) as err:
        await client.get_device(DEV)
    assert err.value.status == status


@pytest.mark.parametrize("exc", [aiohttp.ClientConnectionError("down"), TimeoutError()])
async def test_c7_connection_errors(http, client, exc):
    http.add("get", f"{API_BASE_URL}/Location", {"exc": exc})
    with pytest.raises(WattsHomeConnectionError):
        await client.get_locations()


# C8 --------------------------------------------------------------------------
async def test_c8_read_endpoints(http, client):
    sunstat = load_fixture("sunstat_core_plus.json")
    http.add("get", f"{API_BASE_URL}/Location/loc-1/Devices", ok([sunstat]))
    http.add("get", f"{API_BASE_URL}/Device/{DEV}/Refresh", ok(sunstat))
    http.add("get", f"{API_BASE_URL}/Device/{DEV}", ok(sunstat))
    http.add("get", f"{API_BASE_URL}/Location/loc-1", ok({"locationId": "loc-1"}))
    http.add("get", f"{API_BASE_URL}/User/Details", ok({"firstName": "J"}))
    assert [d.id for d in await client.get_location_devices("loc-1")] == [sunstat["deviceId"]]
    assert (await client.get_device(DEV)).model_name == "SunStat Core Plus"
    assert (await client.refresh_device(DEV)).mode == "Heat"
    assert (await client.get_location("loc-1")).id == "loc-1"
    assert await client.get_user() == {"firstName": "J"}
    urls = [str(c[1]) for c in http.calls("get")]
    assert urls == [
        f"{API_BASE_URL}/Location/loc-1/Devices",
        f"{API_BASE_URL}/Device/{DEV}",
        f"{API_BASE_URL}/Device/{DEV}/Refresh",
        f"{API_BASE_URL}/Location/loc-1",
        f"{API_BASE_URL}/User/Details",
    ]


# C9–C12: exact write payloads -------------------------------------------------
async def _writes(http, coro):
    http.mock.clear_requests()
    http.add("patch", ANY_API_URL, ok(None))
    await coro
    return [(str(c[1]).removeprefix(API_BASE_URL + "/"), c[2]) for c in http.calls("patch")]


async def test_c9_simple_writes(http, client):
    assert await _writes(http, client.set_mode(DEV, "Off")) == [(f"Device/{DEV}", {"Settings": {"Mode": "Off"}})]
    assert await _writes(http, client.set_fan_mode(DEV, "On")) == [(f"Device/{DEV}", {"Settings": {"Fan": "On"}})]
    assert await _writes(http, client.set_schedule_enabled(DEV, True)) == [
        (f"Device/{DEV}", {"Settings": {"SchedEnable": "On"}})
    ]
    assert await _writes(http, client.set_location_away("loc-1", True)) == [("Location/loc-1/State", {"awayState": 1})]
    assert await _writes(http, client.set_location_away("loc-1", False)) == [("Location/loc-1/State", {"awayState": 0})]


def _device(mode="Heat", schedule="On", heat=72.0, cool=78.0):
    return WattsDevice({
        "deviceId": DEV,
        "data": {"Mode": {"Val": mode}, "SchedEnable": {"Val": schedule}, "Target": {"Heat": heat, "Cool": cool},
                 "Schedule": {}},
    })


async def test_c10_schedule_on_uses_hold(http, client):
    assert await _writes(http, client.set_temperature(_device(), heat=70)) == [
        (f"Device/{DEV}", {"Settings": {"HeatHold": 70}})
    ]
    assert await _writes(http, client.set_temperature(_device(mode="Cool"), cool=80)) == [
        (f"Device/{DEV}", {"Settings": {"CoolHold": 80}})
    ]
    assert await _writes(http, client.set_temperature(_device(), heat=72)) == []  # unchanged → nothing sent


async def test_c11_schedule_off_writes_setpoints(http, client):
    assert await _writes(http, client.set_temperature(_device(mode="Auto", schedule="Off"), heat=69, cool=77)) == [
        (f"Device/{DEV}", {"Settings": {"Heat": 69}}),
        (f"Device/{DEV}", {"Settings": {"Cool": 77}}),
    ]


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("Heat", [{"Settings": {"HeatHold": None}}]),
        ("Emer", [{"Settings": {"HeatHold": None}}]),
        ("Cool", [{"Settings": {"CoolHold": None}}]),
        ("Auto", [{"Settings": {"HeatHold": None, "CoolHold": None}}]),
        ("Off", []),
    ],
)
async def test_c12_cancel_hold(http, client, mode, expected):
    assert [body for _, body in await _writes(http, client.cancel_hold(_device(mode=mode)))] == expected


async def test_patch_reply_parsed(http, client):
    http.add("patch", f"{API_BASE_URL}/Device/{DEV}", ok(load_fixture("sunstat_core_plus.json")))
    device = await client.set_mode(DEV, "Heat")
    assert isinstance(device, WattsDevice) and device.heat_setpoint == 70


# C13 -------------------------------------------------------------------------
@pytest.mark.parametrize("body", [[{"deviceId": "a"}], {"items": [{"deviceId": "a"}], "start": 0, "count": 1}])
async def test_c13_list_shapes(http, client, body):
    http.add("get", f"{API_BASE_URL}/Location/loc-1/Devices", ok(body))
    assert [d.id for d in await client.get_location_devices("loc-1")] == ["a"]


async def test_non_envelope_and_empty_bodies(http, client):
    http.add("get", f"{API_BASE_URL}/Device/x", {"json": {"deviceId": "x"}})
    http.add("get", f"{API_BASE_URL}/Device/y", {"text": ""})
    assert (await client.get_device("x")).id == "x"
    assert await client.request("GET", "Device", "y") is None


# Rate limiting (TESTING.md C14–C16) ------------------------------------------------
async def test_c14_429_raises_rate_limit_with_retry_after(http, client):
    http.add("get", f"{API_BASE_URL}/Location", {"status": 429, "text": "slow down", "headers": {"Retry-After": "90"}})
    with pytest.raises(WattsHomeRateLimitError) as err:
        await client.get_locations()
    assert err.value.status == 429 and err.value.retry_after == 90
    assert isinstance(err.value, WattsHomeApiError)  # callers that catch API errors still catch it
    assert len(http.calls("get")) == 1  # no retry inside the client


async def test_c15_503_keeps_retry_after(http, client):
    http.add("get", f"{API_BASE_URL}/Location", {"status": 503, "text": "busy", "headers": {"Retry-After": "30"}})
    with pytest.raises(WattsHomeApiError) as err:
        await client.get_locations()
    assert not isinstance(err.value, WattsHomeRateLimitError) and err.value.retry_after == 30


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, None), ("", None), ("120", 120), (" 5 ", 5), ("-3", 0), ("soon", None)],
)
def test_c16_parse_retry_after(value, expected):
    assert parse_retry_after(value) == expected


def test_c16_parse_retry_after_http_date():
    from email.utils import formatdate

    assert 55 <= parse_retry_after(formatdate(time.time() + 60, usegmt=True)) <= 60
    assert parse_retry_after(formatdate(time.time() - 60, usegmt=True)) == 0

"""Shared Gizwits client and CaperPlus login against a local fake cloud."""
import pytest

from custom_components.caperplus import api as caperplus_api
from custom_components.caperplus.gizwits_cloud import (
    GizwitsAuthError,
    GizwitsCloudClient,
    GizwitsError,
    create_ssl_context,
    extract_bindings,
)


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def json(self, content_type=None):
        if isinstance(self._body, str):
            raise ValueError("not json")
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeCloud:
    """aiohttp-like session answering like the Gizwits cloud (no sockets)."""

    base = "https://cloud.test"

    def __init__(self):
        self.requests = []
        self.reject_token = "old"
        self.session = self

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def request(self, method, url, headers=None, json=None, timeout=None, ssl=None):
        assert ssl is not None, "TLS context must always be passed"
        path = url.removeprefix(self.base)
        token = (headers or {}).get("X-Gizwits-User-token")
        self.requests.append((method, path, token, json))
        bare = path.split("?")[0]
        if bare == "/app/login":
            if json["password"] != "secret":
                return FakeResponse(400, {"error": "nope"})
            return FakeResponse(200, {"token": "new"})
        if token == self.reject_token:
            return FakeResponse(401, {})
        if bare == "/app/bindings":
            return FakeResponse(200, {"devices": [{"did": "a", "product_key": caperplus_api.Q2_PRODUCT_KEY}, {"did": "b", "product_key": "x"}]})
        if bare == "/app/devdata/a/latest":
            return FakeResponse(200, {"attr": {"ph": 812}})
        if bare == "/broken":
            return FakeResponse(200, "<html>")
        if bare == "/fail":
            return FakeResponse(500, {})
        if bare.startswith("/app/control/") and not (set(json or {}) & {"attrs", "raw"}):
            # Like the real cloud: bare datapoints are rejected.
            return FakeResponse(400, {"error_code": 9015, "error_message": "form invalid!"})
        return FakeResponse(200, {"ok": True})


@pytest.fixture
def cloud():
    return FakeCloud()


def test_ssl_context_keeps_verification():
    context = create_ssl_context()
    assert context.check_hostname and context.verify_mode.name == "CERT_REQUIRED"
    assert "AES128-SHA" in {c["name"] for c in context.get_ciphers()}


def test_extract_bindings_shapes():
    assert extract_bindings({"data": [{"did": 1}, "junk"]}) == [{"did": 1}]
    assert extract_bindings([{"did": 2}]) == [{"did": 2}]
    with pytest.raises(GizwitsError):
        extract_bindings({"devices": "x"})


async def test_relogin_once_on_401(cloud):
    async def relogin():
        return "new"
    client = GizwitsCloudClient(cloud.session, "app", api_base=cloud.base, token="old", relogin=relogin)
    assert [d["did"] for d in await client.async_bindings()] == ["a", "b"]
    assert [r[2] for r in cloud.requests] == ["old", "new"]


async def test_rejected_session_without_relogin(cloud):
    client = GizwitsCloudClient(cloud.session, "app", api_base=cloud.base, token="old")
    with pytest.raises(GizwitsAuthError):
        await client.async_latest("a")


async def test_http_and_json_errors(cloud):
    client = GizwitsCloudClient(cloud.session, "app", api_base=cloud.base, token="t")
    with pytest.raises(GizwitsError, match="HTTP 500"):
        await client.async_request("GET", "/fail")
    with pytest.raises(GizwitsError, match="JSON"):
        await client.async_request("GET", "/broken")


async def test_control_wraps_attrs(cloud):
    client = GizwitsCloudClient(cloud.session, "app", api_base=cloud.base, token="t")
    await client.async_control("a", {"Power": True})
    assert cloud.requests[-1][:2] == ("POST", "/app/control/a") and cloud.requests[-1][3] == {"attrs": {"Power": True}}


async def test_caperplus_login_devices_and_calibration(cloud, monkeypatch):
    monkeypatch.setattr(caperplus_api, "API_BASE_URL", cloud.base)
    monkeypatch.setattr(caperplus_api, "async_get_clientsession", lambda hass: cloud.session)
    api = caperplus_api.CaperPlusApi(None, "me", "secret")
    assert [d["did"] for d in await api.async_get_q2_devices()] == ["a"]
    assert (await api.async_get_latest("a"))["attr"] == {"ph": 812}
    await api.async_start_ph_calibration("a", 7.0)
    assert cloud.requests[0][1] == "/app/login"
    assert cloud.requests[-1][3] == {"attrs": {"cal_start": 1, "cal_end": 0, "cal_val": 700}}


async def test_cloud_error_detail_is_reported(cloud):
    client = GizwitsCloudClient(cloud.session, "app", api_base=cloud.base, token="t")
    with pytest.raises(GizwitsError, match=r"HTTP 400 \(9015, form invalid!\)"):
        await client.async_request("POST", "/app/control/a", {"cal_start": 1}, phase="Kalibrierung")


async def test_caperplus_wrong_password(cloud, monkeypatch):
    monkeypatch.setattr(caperplus_api, "API_BASE_URL", cloud.base)
    monkeypatch.setattr(caperplus_api, "async_get_clientsession", lambda hass: cloud.session)
    with pytest.raises(caperplus_api.CaperPlusAuthError):
        await caperplus_api.CaperPlusApi(None, "me", "wrong").async_login()

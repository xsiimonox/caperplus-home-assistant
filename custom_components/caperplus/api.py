"""CaperPlus Q2 on top of the shared Gizwits cloud client."""

from __future__ import annotations

import ssl
from typing import Any

import aiohttp

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import API_BASE_URL, APPLICATION_ID, Q2_PRODUCT_KEY
from .gizwits_cloud import (
    GizwitsAuthError,
    GizwitsCloudClient,
    GizwitsError,
    extract_bindings,
    ssl_error_detail,
)

# Kept as names of this integration; they are the shared error types.
CaperPlusApiError = GizwitsError
CaperPlusAuthError = GizwitsAuthError


class CaperPlusApi:
    """Login of the CaperPlus app plus the shared Gizwits requests."""

    def __init__(self, hass, username: str, password: str) -> None:
        self._session = async_get_clientsession(hass)
        self._username = username
        self._password = password
        self._client = GizwitsCloudClient(
            self._session, APPLICATION_ID, api_base=API_BASE_URL, relogin=self._async_fetch_token
        )

    async def async_login(self) -> None:
        """Authenticate using the same username/password endpoint as the app."""
        self._client.token = await self._async_fetch_token()

    async def _async_fetch_token(self) -> str:
        self._client.token = None
        try:
            async with self._session.post(
                f"{API_BASE_URL}/app/login",
                headers=self._client.headers(),
                json={"username": self._username, "password": self._password},
                timeout=aiohttp.ClientTimeout(total=30),
                ssl=await self._client.async_ssl_context(),
            ) as response:
                status = response.status
                data = await response.json(content_type=None)
        except TimeoutError as err:
            raise CaperPlusApiError("Anmeldung: Cloud antwortet nicht innerhalb von 30 Sekunden") from err
        except aiohttp.ClientError as err:
            os_error = getattr(err, "os_error", None)
            if isinstance(os_error, ssl.SSLError):
                raise CaperPlusApiError(ssl_error_detail("Anmeldung", os_error)) from err
            raise CaperPlusApiError(f"Anmeldung: Verbindungsfehler ({type(err).__name__})") from err
        except ValueError as err:
            raise CaperPlusApiError(f"Anmeldung: ungültige JSON-Antwort (HTTP {status})") from err

        if status in (400, 401, 403):
            raise CaperPlusAuthError("CaperPlus login was rejected")
        if status >= 400:
            raise CaperPlusApiError(f"CaperPlus login failed ({status})")
        if not isinstance(data, dict) or not data.get("token"):
            raise CaperPlusApiError("Anmeldung: Cloud-Antwort enthält kein Sitzungstoken")
        return data["token"]

    async def _async_get(self, path: str) -> dict[str, Any] | list[Any]:
        return await self._client.async_request("GET", path)

    async def async_get_q2_devices(self) -> list[dict[str, Any]]:
        """Return the Q2 devices bound to the configured CaperPlus account."""
        devices = extract_bindings(await self._async_get("/app/bindings?limit=200&skip=0"))
        return [device for device in devices if device.get("product_key") == Q2_PRODUCT_KEY]

    async def async_get_latest(self, did: str) -> dict[str, Any]:
        """Return the newest published datapoints for a Q2 device."""
        data = await self._async_get(f"/app/devdata/{did}/latest")
        if not isinstance(data, dict):
            raise CaperPlusApiError("CaperPlus Cloud returned invalid device data")
        return data

    async def async_start_ph_calibration(self, did: str, target_ph: float) -> None:
        """Start pH calibration using the flow observed in the official app."""
        if not 1.0 <= target_ph <= 14.0:
            raise CaperPlusApiError("Calibration target must be from pH 1 to 14")
        # Gizwits' control endpoint only accepts datapoints inside "attrs"
        # (or bytes inside "raw"); the bare datapoints were rejected with HTTP 400.
        await self._client.async_request("POST", f"/app/control/{did}", {
            "attrs": {
                "cal_start": 1,
                "cal_end": 0,
                "cal_val": round(target_ph * 100),
            },
        }, phase="Kalibrierung")

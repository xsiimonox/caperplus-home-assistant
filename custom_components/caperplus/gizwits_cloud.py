"""Gizwits cloud REST client shared by the Aquarium integrations.

Shared module 1.0.0. Identical copies live in jebao-studio (jebao_studio) and
caperplus-home-assistant (caperplus). Do not edit a copy on its own: change
the source and run sync_shared_code.py, which copies it into every repository.

Shared: TLS context, authenticated requests with one re-login on 401/403,
device bindings, latest datapoints and control commands. Login stays in each
integration because every vendor app uses its own login endpoint.
No Home Assistant imports, so the module can be tested on its own.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import ssl
from typing import Any

import aiohttp
import certifi

#: REST API host per Gizwits region.
API_BASE_URLS = {
    "eu": "https://euapi.gizwits.com",
    "us": "https://usapi.gizwits.com",
    "cn": "https://api.gizwits.com",
}


class GizwitsError(Exception):
    """The Gizwits cloud could not be reached or returned an unusable answer."""


class GizwitsAuthError(GizwitsError):
    """The account credentials or the session token were rejected."""


def create_ssl_context() -> ssl.SSLContext:
    """Verified TLS context that also offers the cipher api.gizwits.com needs.

    api.gizwits.com negotiates TLS 1.2 AES128-SHA only. CA and hostname checks
    stay on; Home Assistant's shared context is not modified. Blocking (reads
    the CA bundle): call it in an executor.
    """
    context = ssl.create_default_context(cafile=certifi.where())
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(":".join([*[c["name"] for c in context.get_ciphers()], "AES128-SHA"]))
    return context


def ssl_error_detail(phase: str, error: ssl.SSLError) -> str:
    """Expose only OpenSSL's diagnostic reason, never request data."""
    reason = getattr(error, "verify_message", None) or getattr(error, "reason", "TLS_ERROR")
    return f"{phase}: TLS-Verbindung fehlgeschlagen ({reason})"


def cloud_error_detail(data: Any) -> str:
    """Gizwits' own error code and message, if the response carries them."""
    if not isinstance(data, dict):
        return ""
    code = data.get("error_code")
    message = data.get("error_message") or data.get("detail_message")
    parts = [str(part)[:120] for part in (code, message) if part not in (None, "")]
    return f" ({', '.join(parts)})" if parts else ""


def extract_bindings(data: Any) -> list[dict[str, Any]]:
    """Device list from a /app/bindings answer (``devices``, ``data`` or a bare list)."""
    devices = data.get("devices", data.get("data", data)) if isinstance(data, dict) else data
    if not isinstance(devices, list):
        raise GizwitsError("Gizwits-Cloud lieferte keine gültige Geräteliste")
    return [device for device in devices if isinstance(device, dict)]


class GizwitsCloudClient:
    """Authenticated requests against the Gizwits REST API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        app_id: str,
        *,
        api_base: str,
        token: str | None = None,
        relogin: Callable[[], Awaitable[str]] | None = None,
        timeout: float = 30,
    ) -> None:
        self._session = session
        self._app_id = app_id
        self.api_base = api_base.rstrip("/")
        self.token = token
        self._relogin = relogin
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._ssl: ssl.SSLContext | None = None

    async def async_ssl_context(self) -> ssl.SSLContext:
        """Create the TLS context once, outside the event loop."""
        if self._ssl is None:
            self._ssl = await asyncio.get_running_loop().run_in_executor(None, create_ssl_context)
        return self._ssl

    def headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Gizwits-Application-Id": self._app_id,
        }
        if self.token:
            headers["X-Gizwits-User-token"] = self.token
        return headers

    async def async_request(
        self, method: str, url_or_path: str, payload: dict[str, Any] | None = None, *, phase: str = "Datenabruf"
    ) -> dict[str, Any] | list[Any]:
        """Send a request; re-login once on 401/403 when a relogin callback is set."""
        url = url_or_path if url_or_path.startswith("https://") else f"{self.api_base}{url_or_path}"
        if not self.token and self._relogin is not None:
            self.token = await self._relogin()
        for attempt in range(2):
            try:
                async with self._session.request(
                    method, url, headers=self.headers(), json=payload,
                    timeout=self._timeout, ssl=await self.async_ssl_context(),
                ) as response:
                    status = response.status
                    data = await response.json(content_type=None)
            except asyncio.TimeoutError as err:
                raise GizwitsError(f"{phase}: Cloud antwortet nicht rechtzeitig") from err
            except aiohttp.ClientError as err:
                os_error = getattr(err, "os_error", None)
                if isinstance(os_error, ssl.SSLError):
                    raise GizwitsError(ssl_error_detail(phase, os_error)) from err
                raise GizwitsError(f"{phase}: Verbindungsfehler ({type(err).__name__})") from err
            except ValueError as err:
                raise GizwitsError(f"{phase}: ungültige JSON-Antwort (HTTP {status})") from err

            if status in (401, 403):
                if attempt == 0 and self._relogin is not None:
                    self.token = await self._relogin()
                    continue
                raise GizwitsAuthError(f"{phase}: Sitzung abgelehnt (HTTP {status})")
            if status >= 400:
                raise GizwitsError(f"{phase}: Cloud meldet HTTP {status}{cloud_error_detail(data)}")
            if not isinstance(data, (dict, list)):
                raise GizwitsError(f"{phase}: unerwartete Antwort")
            return data
        raise GizwitsAuthError(f"{phase}: Sitzung konnte nicht erneuert werden")

    async def async_bindings(self, limit: int = 200) -> list[dict[str, Any]]:
        """Devices bound to the account."""
        return extract_bindings(await self.async_request("GET", f"/app/bindings?limit={limit}&skip=0", phase="Geräteliste"))

    async def async_latest(self, did: str) -> dict[str, Any]:
        """Newest datapoints of a device; values are usually under ``attr``."""
        data = await self.async_request("GET", f"/app/devdata/{did}/latest")
        if not isinstance(data, dict):
            raise GizwitsError("Datenabruf: Cloud lieferte keine Gerätedaten")
        return data

    async def async_control(self, did: str, attrs: dict[str, Any]) -> dict[str, Any] | list[Any]:
        """Write datapoints to a device."""
        return await self.async_request("POST", f"/app/control/{did}", {"attrs": attrs}, phase="Steuerbefehl")

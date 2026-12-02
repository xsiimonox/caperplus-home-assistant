"""Data coordinator for CaperPlus Q2 devices."""

from __future__ import annotations

from datetime import timedelta
import asyncio
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CaperPlusApi, CaperPlusApiError, CaperPlusAuthError
from .const import CALIBRATION_TIMEOUT, DEFAULT_SCAN_INTERVAL, DOMAIN, MAX_SCAN_INTERVAL, MIN_SCAN_INTERVAL
from .stability import StabilityCriteria, StabilityTracker

# Phases shown by the calibration status sensor.
PHASE_IDLE = "idle"
PHASE_STABILIZING = "stabilizing"
PHASE_CALIBRATING = "calibrating"
PHASE_DONE = "done"
PHASE_ERROR = "error"
PHASE_CANCELLED = "cancelled"
CALIBRATION_PHASES = [
    PHASE_IDLE, PHASE_STABILIZING, PHASE_CALIBRATING, PHASE_DONE, PHASE_ERROR, PHASE_CANCELLED,
]
# Readings kept in the status for the live curve.
STATUS_SAMPLES = 60
# Seconds between polls while waiting for the device confirmation.
CONFIRMATION_POLL = 1


class CalibrationCancelled(CaperPlusApiError):
    """The user stopped the calibration while waiting for a stable reading."""


def _ph(attrs: dict[str, Any]) -> float | None:
    value = attrs.get("ph")
    return value / 100 if isinstance(value, (int, float)) else None


def _entity_data(payload: dict[str, Any]) -> dict[str, Any]:
    """Find Gizwits' entity0 payload despite minor response-shape variations."""
    # The documented current endpoint returns values directly in ``attr``.
    if isinstance(payload.get("attr"), dict):
        return payload["attr"]
    if isinstance(payload.get("entity0"), dict):
        return payload["entity0"]
    nested = payload.get("data")
    if isinstance(nested, dict) and isinstance(nested.get("entity0"), dict):
        return nested["entity0"]
    return {}


def clamp_interval(seconds: float) -> int:
    """Measurement interval in seconds, kept inside the supported range."""
    return int(min(MAX_SCAN_INTERVAL, max(MIN_SCAN_INTERVAL, round(seconds))))


class CaperPlusCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Poll all Q2 devices registered in the CaperPlus Cloud."""

    def __init__(
        self, hass: HomeAssistant, api: CaperPlusApi, scan_interval: float = DEFAULT_SCAN_INTERVAL
    ) -> None:
        super().__init__(
            hass,
            logger=logging.getLogger(__name__),
            name=DOMAIN,
            update_interval=timedelta(seconds=clamp_interval(scan_interval)),
        )
        self.api = api
        self.devices: dict[str, dict[str, Any]] = {}
        self._calibrating: set[str] = set()
        self._cancel: dict[str, asyncio.Event] = {}
        # Live calibration status per device, shown by a status sensor.
        self.calibration: dict[str, dict[str, Any]] = {}

    @property
    def scan_interval(self) -> int:
        """Seconds between two regular cloud queries."""
        return int(self.update_interval.total_seconds())

    async def async_set_scan_interval(self, seconds: float) -> int:
        """Change the regular measurement interval and fetch fresh values now."""
        self.update_interval = timedelta(seconds=clamp_interval(seconds))
        await self.async_request_refresh()
        return self.scan_interval

    def calibration_status(self, did: str) -> dict[str, Any]:
        """Current calibration status of one Q2."""
        return self.calibration.get(did) or {"phase": PHASE_IDLE}

    def _set_status(self, did: str, **changes: Any) -> None:
        self.calibration[did] = {**self.calibration_status(did), **changes}
        self.async_update_listeners()

    async def async_calibrate_ph(
        self, did: str, target_ph: float, criteria: StabilityCriteria | None = None
    ) -> None:
        """Run one Q2 buffer calibration and wait for device confirmation.

        With ``criteria`` the pH is first read at regular intervals and the
        calibration command is only sent once the reading is stable.
        """
        if did in self._calibrating:
            raise CaperPlusApiError("Für diesen Q2 läuft bereits eine Kalibrierung")
        self._calibrating.add(did)
        self._cancel[did] = asyncio.Event()
        self.calibration[did] = {
            "phase": PHASE_IDLE,
            "target_ph": target_ph,
            "started_at": time.time(),
            "message": None,
        }
        try:
            if criteria is not None:
                await self._async_wait_for_stable(did, target_ph, criteria)
            self._set_status(did, phase=PHASE_CALIBRATING, calibration_started_at=time.time())
            await self._async_calibrate_ph(did, target_ph)
        except CalibrationCancelled as err:
            self._set_status(did, phase=PHASE_CANCELLED, message=str(err), finished_at=time.time())
            raise
        except CaperPlusApiError as err:
            self._set_status(did, phase=PHASE_ERROR, message=str(err), finished_at=time.time())
            raise
        except Exception:
            self._set_status(did, phase=PHASE_ERROR, message="Unerwarteter Fehler", finished_at=time.time())
            raise
        else:
            self._set_status(did, phase=PHASE_DONE, message=None, finished_at=time.time())
        finally:
            self._calibrating.discard(did)
            self._cancel.pop(did, None)

    def cancel_calibration(self, did: str) -> bool:
        """Stop waiting for a stable reading. The device itself is untouched."""
        if self.calibration_status(did).get("phase") != PHASE_STABILIZING:
            return False
        event = self._cancel.get(did)
        if event is None:
            return False
        event.set()
        return True

    async def _async_wait_for_stable(
        self, did: str, target_ph: float, criteria: StabilityCriteria
    ) -> None:
        """Read the pH regularly until it stays within the tolerance."""
        tracker = StabilityTracker(criteria)
        cancel = self._cancel[did]
        start = time.monotonic()
        # The cloud keeps the last report of the Q2. A value counts only once
        # the Q2 has sent at least one new report since the start, so an old
        # reading from before the probe went into the buffer is never used.
        first_report = None
        reports: set[Any] = set()
        self._set_status(
            did,
            phase=PHASE_STABILIZING,
            tolerance=criteria.tolerance,
            required_seconds=criteria.duration,
            interval=criteria.interval,
            timeout=criteria.timeout,
            stable_seconds=0,
            progress=0,
            spread=None,
            ph=None,
            samples=[],
            readings=0,
        )
        while True:
            data = await self.api.async_get_latest(did)
            attrs = _entity_data(data)
            now = time.monotonic()
            self.async_set_updated_data({**(self.data or {}), did: attrs})
            updated_at = data.get("updated_at")
            if first_report is None:
                first_report = updated_at
            elif updated_at is not None and updated_at != first_report:
                reports.add(updated_at)
            fresh = updated_at is None or bool(reports)
            ph = _ph(attrs)
            if ph is not None:
                tracker.add(now, ph)
            spread = tracker.spread
            self._set_status(
                did,
                ph=ph,
                spread=None if spread is None else round(spread, 3),
                stable_seconds=round(tracker.stable_seconds),
                # Never show 100 % while the Q2 has not reported since the start.
                progress=round(tracker.progress * 100) if fresh else min(99, round(tracker.progress * 100)),
                elapsed=round(now - start),
                readings=self.calibration_status(did).get("readings", 0) + 1,
                device_updated_at=updated_at,
                device_reports=len(reports),
                waiting_for_report=not fresh,
                last_reading_at=time.time(),
                samples=[
                    [round(at - start, 1), value]
                    for at, value in tracker.samples[-STATUS_SAMPLES:]
                ],
            )
            if tracker.is_stable and fresh:
                return
            if now - start >= criteria.timeout and not fresh:
                raise CaperPlusApiError(
                    f"Der Q2 hat in {round(criteria.timeout / 60)} Minuten keinen neuen Messwert an die "
                    "Cloud gemeldet. Kalibrierung nicht gestartet. Verbindung des Q2 prüfen."
                )
            if now - start >= criteria.timeout:
                raise CaperPlusApiError(
                    f"pH-Wert wurde innerhalb von {round(criteria.timeout / 60)} Minuten nicht stabil "
                    f"(Schwankung zuletzt {spread if spread is None else round(spread, 3)} pH, "
                    f"erlaubt {criteria.tolerance} pH). Kalibrierung nicht gestartet."
                )
            try:
                await asyncio.wait_for(cancel.wait(), criteria.interval)
            except TimeoutError:
                continue
            raise CalibrationCancelled("Abgebrochen, bevor die Kalibrierung gestartet wurde")

    async def _async_calibrate_ph(self, did: str, target_ph: float) -> None:
        baseline = await self.api.async_get_latest(did)
        await self.api.async_start_ph_calibration(did, target_ph)
        seen_reset = False
        for _ in range(round(CALIBRATION_TIMEOUT / CONFIRMATION_POLL)):
            await asyncio.sleep(CONFIRMATION_POLL)
            data = await self.api.async_get_latest(did)
            attrs = _entity_data(data)
            self.async_set_updated_data({**(self.data or {}), did: attrs})
            if attrs.get("cal_end") == 0:
                seen_reset = True
            if not seen_reset and data.get("updated_at") == baseline.get("updated_at"):
                continue
            if attrs.get("cal_end") == 1:
                await self.async_request_refresh()
                return
            if isinstance(attrs.get("cal_end"), (int, float)) and attrs["cal_end"] > 1:
                raise CaperPlusApiError("Der Q2 meldet einen Fehler bei der pH-Kalibrierung")
        raise CaperPlusApiError("Der Q2 hat die pH-Kalibrierung nicht rechtzeitig bestätigt")

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            devices = await self.api.async_get_q2_devices()
            self.devices = {device["did"]: device for device in devices if device.get("did")}
            return {
                did: _entity_data(await self.api.async_get_latest(did))
                for did in self.devices
            }
        except CaperPlusAuthError as err:
            raise ConfigEntryAuthFailed from err
        except CaperPlusApiError as err:
            raise UpdateFailed(str(err)) from err

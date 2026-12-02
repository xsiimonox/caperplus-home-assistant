"""CaperPlus Cloud integration."""

from __future__ import annotations
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
import voluptuous as vol
from homeassistant.helpers import config_validation as cv

from .api import CaperPlusApi
from .const import CONF_PASSWORD, CONF_SCAN_INTERVAL, CONF_USERNAME, DEFAULT_SCAN_INTERVAL, DOMAIN
from .api import CaperPlusApiError
from .coordinator import CaperPlusCoordinator
from .stability import StabilityCriteria
from .panel import async_register_panel, async_remove_panel

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.NUMBER]


CALIBRATE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("target_ph"): vol.All(vol.Coerce(float), vol.In([4.00, 6.86, 7.00, 9.18, 9.21, 10.00])),
        # Wait for a stable reading before the calibration command is sent.
        vol.Optional("wait_for_stable", default=True): cv.boolean,
        vol.Optional("stable_tolerance", default=0.02): vol.All(vol.Coerce(float), vol.Range(min=0.005, max=0.2)),
        vol.Optional("stable_seconds", default=60): vol.All(vol.Coerce(int), vol.Range(min=20, max=600)),
        vol.Optional("max_wait_minutes", default=15): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
    }
)


def _find_coordinator(hass: HomeAssistant, device_id: str) -> tuple[CaperPlusCoordinator, str]:
    """Map a Home Assistant device to its coordinator and Gizwits device id."""
    device = hass_device_registry(hass).devices.get(device_id)
    if device is None:
        raise vol.Invalid("Unknown Home Assistant device")
    identifier = next((item for item in device.identifiers if item[0] == DOMAIN), None)
    if identifier is None:
        raise vol.Invalid("Selected device is not a CaperPlus Q2")
    did = identifier[1]
    for coordinator in hass.data[DOMAIN].values():
        if did in coordinator.devices:
            return coordinator, did
    raise vol.Invalid("CaperPlus device is not loaded")


def stability_criteria(data: dict) -> StabilityCriteria | None:
    """Stability criteria from the service data, or None to skip the check."""
    if not data.get("wait_for_stable", True):
        return None
    return StabilityCriteria(
        tolerance=data.get("stable_tolerance", 0.02),
        duration=data.get("stable_seconds", 60),
        timeout=data.get("max_wait_minutes", 15) * 60,
    )


async def _async_calibrate_ph(hass: HomeAssistant, call) -> dict:
    """Start pH calibration for a configured CaperPlus device."""
    coordinator, did = _find_coordinator(hass, call.data["device_id"])
    try:
        await coordinator.async_calibrate_ph(did, call.data["target_ph"], stability_criteria(call.data))
    except CaperPlusApiError as err:
        raise HomeAssistantError(str(err)) from err
    return {"status": "confirmed"}


async def _async_cancel_calibration(hass: HomeAssistant, call) -> dict:
    """Stop a calibration that is still waiting for a stable reading."""
    coordinator, did = _find_coordinator(hass, call.data["device_id"])
    if not coordinator.cancel_calibration(did):
        raise HomeAssistantError(
            "Nichts abzubrechen: Es wird gerade nicht auf einen stabilen Messwert gewartet. "
            "Eine bereits gestartete Gerätekalibrierung lässt sich nicht abbrechen."
        )
    return {"status": "cancelled"}


def hass_device_registry(hass):
    """Get HA's device registry."""
    from homeassistant.helpers import device_registry as dr

    return dr.async_get(hass)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up CaperPlus from a config entry."""
    api = CaperPlusApi(hass, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    coordinator = CaperPlusCoordinator(
        hass, api, entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    )
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    if not hass.services.has_service(DOMAIN, "calibrate_ph"):
        hass.services.async_register(
            DOMAIN,
            "calibrate_ph",
            partial(_async_calibrate_ph, hass),
            supports_response=SupportsResponse.OPTIONAL,
            schema=CALIBRATE_SCHEMA,
        )
        hass.services.async_register(
            DOMAIN,
            "cancel_ph_calibration",
            partial(_async_cancel_calibration, hass),
            supports_response=SupportsResponse.OPTIONAL,
            schema=vol.Schema({vol.Required("device_id"): cv.string}),
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if len(hass.data[DOMAIN]) == 1:
        await async_register_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload CaperPlus entities."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, "calibrate_ph")
            hass.services.async_remove(DOMAIN, "cancel_ph_calibration")
            async_remove_panel(hass)
    return unloaded

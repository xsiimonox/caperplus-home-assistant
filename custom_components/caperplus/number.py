"""Adjustable measurement interval of the CaperPlus cloud polling."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SCAN_INTERVAL, DOMAIN, MAX_SCAN_INTERVAL, MIN_SCAN_INTERVAL
from .coordinator import CaperPlusCoordinator
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """One interval setting per Q2 (all Q2 of an account share the value)."""
    coordinator: CaperPlusCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(CaperPlusIntervalNumber(coordinator, entry, did) for did in coordinator.devices)


class CaperPlusIntervalNumber(CoordinatorEntity[CaperPlusCoordinator], NumberEntity):
    """Seconds between two regular measurements fetched from the cloud."""

    _attr_has_entity_name = True
    _attr_name = "Messintervall"
    _attr_icon = "mdi:timer-cog-outline"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = MIN_SCAN_INTERVAL
    _attr_native_max_value = MAX_SCAN_INTERVAL
    _attr_native_step = 5
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: CaperPlusCoordinator, entry: ConfigEntry, did: str) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._did = did
        self._attr_unique_id = f"{did}_scan_interval"

    @property
    def device_info(self):
        return _device_info(self.coordinator, self._did)

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int:
        return self.coordinator.scan_interval

    async def async_set_native_value(self, value: float) -> None:
        seconds = await self.coordinator.async_set_scan_interval(value)
        # Saved in the entry options so it survives a restart; no reload needed.
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, CONF_SCAN_INTERVAL: seconds}
        )
        self.coordinator.async_update_listeners()

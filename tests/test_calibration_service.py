"""calibrate_ph service end to end inside Home Assistant with a simulated Q2."""
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from custom_components.caperplus import coordinator as coord_module
from custom_components.caperplus.const import DOMAIN, Q2_PRODUCT_KEY


class SimulatedQ2:
    """Q2 whose probe settles to pH 6.86 and then confirms the calibration."""

    def __init__(self, hass, username, password):
        self.readings = [7.5, 7.2, 7.0, 6.9] + [6.86] * 1000
        self.started = None
        self.reads = 0

    async def async_get_q2_devices(self):
        return [{"did": "q2", "product_key": Q2_PRODUCT_KEY, "dev_alias": "Becken"}]

    async def async_get_latest(self, did):
        self.reads += 1
        if self.started is None:
            ph = self.readings.pop(0)
            return {"updated_at": self.reads, "attr": {"ph": round(ph * 100), "temp": 2500, "cal_end": 0}}
        return {"updated_at": self.reads, "attr": {"ph": 686, "temp": 2500, "cal_end": 1}}

    async def async_start_ph_calibration(self, did, target):
        self.started = target


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def setup(hass, monkeypatch):
    monkeypatch.setattr(coord_module, "CONFIRMATION_POLL", 0.01)
    # Fast stability criteria: the service limits are for real use.
    import custom_components.caperplus as integration

    original = integration.stability_criteria

    def fast(data):
        criteria = original(data)
        if criteria is None:
            return None
        return type(criteria)(tolerance=criteria.tolerance, duration=0.05, interval=0.01, timeout=2)

    monkeypatch.setattr(integration, "stability_criteria", fast)
    # The sidebar panel is not part of this test; skip its frontend dependencies.
    hass.config.components.update({"http", "frontend", "panel_custom"})
    entry = MockConfigEntry(domain=DOMAIN, data={"username": "u", "password": "p"})
    entry.add_to_hass(hass)
    with patch("custom_components.caperplus.CaperPlusApi", SimulatedQ2), patch(
        "custom_components.caperplus.async_register_panel"
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "q2")})
    return entry, device


def _status_entity(hass):
    return next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("kalibrierung"))


async def test_service_waits_for_stability_and_reports_live(hass, setup):
    entry, device = setup
    status = _status_entity(hass)
    assert status.state == "idle"

    phases = []
    hass.bus.async_listen(
        "state_changed",
        lambda event: event.data["entity_id"] == status.entity_id
        and phases.append((event.data["new_state"].state, dict(event.data["new_state"].attributes))),
    )
    result = await hass.services.async_call(
        DOMAIN, "calibrate_ph", {"device_id": device.id, "target_ph": "6.86"}, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    assert result == {"status": "confirmed"}
    states = [state for state, _ in phases]
    assert "stabilizing" in states and states[-1] == "done"
    assert states.index("stabilizing") < states.index("calibrating")
    waiting = [attrs for state, attrs in phases if state == "stabilizing"]
    assert waiting[0]["progress"] < waiting[-1]["progress"] == 100
    assert waiting[-1]["ph"] == 6.86 and waiting[-1]["spread"] is not None
    api = hass.data[DOMAIN][entry.entry_id].api
    assert api.started == 6.86
    # pH sensor followed the live readings.
    assert hass.states.get(next(s.entity_id for s in hass.states.async_all("sensor") if s.entity_id.endswith("_ph"))).state == "6.86"


async def test_cancel_without_running_calibration_fails(hass, setup):
    _, device = setup
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "cancel_ph_calibration", {"device_id": device.id}, blocking=True)


async def test_measurement_interval_is_adjustable_and_saved(hass, setup):
    entry, _ = setup
    coordinator = hass.data[DOMAIN][entry.entry_id]
    number = next(s for s in hass.states.async_all("number") if s.entity_id.endswith("messintervall"))
    assert float(number.state) == 60 and coordinator.scan_interval == 60
    reads = coordinator.api.reads

    await hass.services.async_call("number", "set_value", {"entity_id": number.entity_id, "value": 15}, blocking=True)
    await hass.async_block_till_done()

    assert coordinator.scan_interval == 15
    assert entry.options["scan_interval"] == 15
    assert float(hass.states.get(number.entity_id).state) == 15
    # Fresh values are fetched right away, not only after the next interval.
    assert coordinator.api.reads > reads


def test_interval_is_kept_in_range():
    from custom_components.caperplus.coordinator import clamp_interval

    assert clamp_interval(1) == 10
    assert clamp_interval(99999) == 3600
    assert clamp_interval(30.4) == 30

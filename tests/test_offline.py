"""Offline checks for CaperPlus response parsing (no cloud, no device)."""
import pytest

from custom_components.caperplus.api import CaperPlusApi, CaperPlusApiError
from custom_components.caperplus.const import Q2_PRODUCT_KEY
from custom_components.caperplus.coordinator import _entity_data
from custom_components.caperplus.sensor import SENSORS


def test_entity_data_accepts_known_response_shapes():
    assert _entity_data({"attr": {"ph": 812}}) == {"ph": 812}
    assert _entity_data({"entity0": {"ph": 1}}) == {"ph": 1}
    assert _entity_data({"data": {"entity0": {"tds": 3}}}) == {"tds": 3}
    assert _entity_data({"unexpected": True}) == {}


def test_sensor_values_are_scaled():
    values = {d.key: d.value({"ph": 812, "temp": 2550, "tds": 180, "rssi": -61}) for d in SENSORS}
    assert values == {"ph": 8.12, "temperature": 25.5, "tds": 180, "rssi": -61}


def test_missing_or_invalid_values_are_unknown():
    values = {d.key: d.value({"ph": None, "temp": "x"}) for d in SENSORS}
    assert values == {"ph": None, "temperature": None, "tds": None, "rssi": None}


class _FakeApi(CaperPlusApi):
    def __init__(self, response):
        self._response = response

    async def _async_get(self, path):
        return self._response


async def test_only_q2_devices_are_returned():
    api = _FakeApi({"devices": [{"did": "a", "product_key": Q2_PRODUCT_KEY}, {"did": "b", "product_key": "other"}, "junk"]})
    assert [d["did"] for d in await api.async_get_q2_devices()] == ["a"]


async def test_invalid_device_list_raises():
    with pytest.raises(CaperPlusApiError):
        await _FakeApi({"devices": "nope"}).async_get_q2_devices()


async def test_calibration_target_is_range_checked():
    with pytest.raises(CaperPlusApiError):
        await _FakeApi({}).async_start_ph_calibration("did", 15.0)

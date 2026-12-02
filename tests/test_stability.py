"""pH stability check before calibration (no cloud, no device)."""
import asyncio

import pytest

from custom_components.caperplus import coordinator as coord_module
from custom_components.caperplus import stability_criteria
from custom_components.caperplus.api import CaperPlusApiError
from custom_components.caperplus.coordinator import (
    PHASE_CANCELLED,
    PHASE_DONE,
    PHASE_ERROR,
    CalibrationCancelled,
    CaperPlusCoordinator,
)
from custom_components.caperplus.stability import StabilityCriteria, StabilityTracker


def _tracker(values, step=5.0, **criteria):
    tracker = StabilityTracker(StabilityCriteria(**criteria))
    for index, value in enumerate(values):
        tracker.add(index * step, value)
    return tracker


def test_drifting_reading_is_not_stable():
    tracker = _tracker([7.50, 7.40, 7.30, 7.20, 7.10, 7.00, 6.95], duration=20)
    assert not tracker.is_stable
    assert tracker.progress < 0.5


def test_settled_reading_becomes_stable_after_duration():
    values = [7.6, 7.3, 7.0] + [6.87, 6.86, 6.87, 6.86, 6.86]
    tracker = _tracker(values, duration=20, tolerance=0.02)
    assert tracker.stable_seconds == 20
    assert tracker.progress == 1.0
    assert tracker.is_stable


def test_progress_grows_while_settling():
    tracker = _tracker([7.2, 6.86, 6.87], duration=20, tolerance=0.02)
    assert tracker.progress == 0.25
    assert not tracker.is_stable


def test_outlier_restarts_the_stable_time():
    tracker = _tracker([6.86] * 5 + [6.95] + [6.86] * 2, duration=20, tolerance=0.02)
    assert tracker.stable_seconds == 5
    assert not tracker.is_stable


def test_spread_covers_recent_window():
    tracker = _tracker([7.0, 6.9, 6.86, 6.87], duration=10)
    assert tracker.spread == pytest.approx(0.04)
    assert StabilityTracker(StabilityCriteria()).spread is None


def test_single_reading_is_never_stable():
    assert not _tracker([6.86], duration=0).is_stable


def test_service_data_maps_to_criteria():
    assert stability_criteria({"wait_for_stable": False}) is None
    criteria = stability_criteria({"stable_tolerance": 0.05, "stable_seconds": 120, "max_wait_minutes": 2})
    assert (criteria.tolerance, criteria.duration, criteria.timeout) == (0.05, 120, 120)


class FakeQ2:
    """Device answering with a list of pH readings, then confirming calibration."""

    def __init__(self, readings, confirm=1):
        self.readings = list(readings)
        self.confirm = confirm
        self.started = None
        self.reads = 0

    async def async_get_latest(self, did):
        self.reads += 1
        if self.started is None:
            ph = self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]
            return {"updated_at": self.reads, "attr": {"ph": round(ph * 100), "cal_end": 0}}
        return {"updated_at": self.reads, "attr": {"ph": 686, "cal_end": self.confirm}}

    async def async_start_ph_calibration(self, did, target):
        self.started = target


FAST = StabilityCriteria(tolerance=0.02, duration=0.05, interval=0.01, timeout=2)


@pytest.fixture
def make_coordinator(hass, monkeypatch):
    monkeypatch.setattr(coord_module, "CONFIRMATION_POLL", 0.01)

    def make(device):
        coordinator = CaperPlusCoordinator(hass, device)
        coordinator.devices = {"q2": {}}
        coordinator.async_request_refresh = _noop
        return coordinator

    return make


async def _noop():
    return None


async def test_calibration_starts_only_after_stable_reading(make_coordinator):
    device = FakeQ2([7.4, 7.1, 6.9] + [6.86] * 50)
    coordinator = make_coordinator(device)
    seen = []
    coordinator.async_add_listener(lambda: seen.append(dict(coordinator.calibration_status("q2"))))

    await coordinator.async_calibrate_ph("q2", 6.86, FAST)

    assert device.started == 6.86
    phases = [entry["phase"] for entry in seen]
    assert phases.index("stabilizing") < phases.index("calibrating") < phases.index("done")
    last_waiting = [entry for entry in seen if entry["phase"] == "stabilizing"][-1]
    assert last_waiting["progress"] == 100
    assert last_waiting["ph"] == 6.86
    assert last_waiting["samples"]
    assert coordinator.calibration_status("q2")["phase"] == PHASE_DONE


async def test_unstable_reading_never_starts_calibration(make_coordinator):
    device = FakeQ2([7.0 + (i % 2) * 0.1 for i in range(500)])
    coordinator = make_coordinator(device)
    criteria = StabilityCriteria(tolerance=0.02, duration=0.05, interval=0.01, timeout=0.1)
    with pytest.raises(CaperPlusApiError, match="nicht stabil"):
        await coordinator.async_calibrate_ph("q2", 7.0, criteria)
    assert device.started is None
    assert coordinator.calibration_status("q2")["phase"] == PHASE_ERROR


async def test_cancel_while_waiting_does_not_touch_device(make_coordinator):
    device = FakeQ2([7.0 + (i % 2) * 0.1 for i in range(500)])
    coordinator = make_coordinator(device)
    task = asyncio.create_task(coordinator.async_calibrate_ph("q2", 7.0, FAST))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if coordinator.calibration_status("q2")["phase"] == "stabilizing":
            break
    assert coordinator.cancel_calibration("q2")
    with pytest.raises(CalibrationCancelled):
        await task
    assert device.started is None
    assert coordinator.calibration_status("q2")["phase"] == PHASE_CANCELLED
    assert not coordinator.cancel_calibration("q2")


async def test_without_stability_check_calibrates_immediately(make_coordinator):
    device = FakeQ2([7.4, 7.0, 6.5])
    coordinator = make_coordinator(device)
    await coordinator.async_calibrate_ph("q2", 6.86, None)
    assert device.started == 6.86
    assert device.reads <= 3


async def test_device_error_is_reported(make_coordinator):
    device = FakeQ2([6.86] * 50, confirm=2)
    coordinator = make_coordinator(device)
    with pytest.raises(CaperPlusApiError, match="Fehler"):
        await coordinator.async_calibrate_ph("q2", 6.86, FAST)
    assert coordinator.calibration_status("q2")["phase"] == PHASE_ERROR


class StaleCloud(FakeQ2):
    """Cloud keeps returning the same old report until ``fresh_after`` reads."""

    def __init__(self, fresh_after=None):
        super().__init__([6.61] * 1000)
        self.fresh_after = fresh_after

    async def async_get_latest(self, did):
        data = await super().async_get_latest(did)
        if self.started is None and (self.fresh_after is None or self.reads < self.fresh_after):
            data["updated_at"] = 1000
        return data


async def test_old_cloud_value_alone_never_counts_as_stable(make_coordinator):
    device = StaleCloud()
    coordinator = make_coordinator(device)
    criteria = StabilityCriteria(tolerance=0.02, duration=0.05, interval=0.01, timeout=0.15)
    with pytest.raises(CaperPlusApiError, match="keinen neuen Messwert"):
        await coordinator.async_calibrate_ph("q2", 6.86, criteria)
    assert device.started is None
    status = coordinator.calibration_status("q2")
    assert status["device_reports"] == 0 and status["waiting_for_report"]


async def test_calibrates_once_the_q2_reports_again(make_coordinator):
    device = StaleCloud(fresh_after=20)
    coordinator = make_coordinator(device)
    await coordinator.async_calibrate_ph("q2", 6.86, FAST)
    assert device.started == 6.86
    assert device.reads > 20

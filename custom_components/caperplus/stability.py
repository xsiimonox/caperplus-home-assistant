"""Detect when the pH reading has settled before a calibration starts.

Pure Python, no Home Assistant imports, so it can be tested offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class StabilityCriteria:
    """When a pH reading counts as stable."""

    # Largest allowed difference between highest and lowest value (pH).
    tolerance: float = 0.02
    # How long the reading must stay inside the tolerance (seconds).
    duration: float = 60.0
    # Pause between two readings (seconds).
    interval: float = 5.0
    # Give up when the reading does not settle within this time (seconds).
    timeout: float = 900.0
    # At least this many readings must lie inside the stable stretch.
    min_samples: int = 3


@dataclass
class StabilityTracker:
    """Collect timed pH readings and judge how stable they are."""

    criteria: StabilityCriteria
    samples: list[tuple[float, float]] = field(default_factory=list)

    def add(self, at: float, ph: float) -> None:
        """Record one reading taken at monotonic time ``at``."""
        self.samples.append((at, ph))
        # Keep enough history for the stable stretch plus some context.
        keep_from = at - max(self.criteria.duration * 3, 180.0)
        while len(self.samples) > 2 and self.samples[0][0] < keep_from:
            self.samples.pop(0)

    def _stable_run(self) -> list[tuple[float, float]]:
        """Newest readings that all lie within the tolerance band."""
        run: list[tuple[float, float]] = []
        low = high = None
        for sample in reversed(self.samples):
            value = sample[1]
            new_low = value if low is None else min(low, value)
            new_high = value if high is None else max(high, value)
            if new_high - new_low > self.criteria.tolerance + 1e-9:
                break
            low, high = new_low, new_high
            run.append(sample)
        run.reverse()
        return run

    @property
    def stable_seconds(self) -> float:
        """How long the reading has stayed inside the tolerance band."""
        run = self._stable_run()
        if len(run) < 2:
            return 0.0
        return run[-1][0] - run[0][0]

    @property
    def spread(self) -> float | None:
        """Max minus min over the last ``duration`` seconds."""
        if not self.samples:
            return None
        newest = self.samples[-1][0]
        recent = [ph for at, ph in self.samples if at >= newest - self.criteria.duration]
        return max(recent) - min(recent)

    @property
    def progress(self) -> float:
        """0.0 … 1.0: share of the required stable time already reached."""
        if self.criteria.duration <= 0:
            return 1.0 if self.samples else 0.0
        return min(1.0, self.stable_seconds / self.criteria.duration)

    @property
    def is_stable(self) -> bool:
        """True once the reading stayed within tolerance long enough."""
        return (
            len(self._stable_run()) >= self.criteria.min_samples
            and self.stable_seconds >= self.criteria.duration
        )

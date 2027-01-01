"""Public, edge-triggered alarms. No access to faults, actions, repair outcomes or future samples."""

from CausalDiagnosis.datasets.dataset_loader.evidence_source import band_field
from .layers.layer_2_real_time import REARM_NORMAL_SAMPLES


class SnapshotMonitor:
    def __init__(self, profile, bands, panel, rearm):
        self.channels = tuple(panel["channels"])
        self.limits = {}
        self.quantities = {}
        for channel in self.channels:
            field = band_field(channel, profile)
            self.quantities[field] = profile.channels[channel]["quantity"]
            low, high = bands[field]["low"], bands[field]["high"]
            critical_low = panel["critical_low"].get(channel)
            critical_high = panel["critical_high"].get(channel)
            if ((critical_low is not None and critical_low >= low) or
                    (critical_high is not None and critical_high <= high)):
                raise ValueError(f"critical thresholds for {field} must lie outside its normal range")
            self.limits[field] = low, high, critical_low, critical_high
        self.rearm = rearm
        self.active = {}
        self.seen = set()
        self.initial = True
        self.pending = {}
        self.confirmed = []
        self.previous = {}

    def sample(self, t, values):
        """Return public alarm facts for one operating sample. Paused cycles never call this method."""
        alerts = []
        self.confirmed = []
        shifts = set()
        for field, (low, high, minimum, maximum) in self.limits.items():
            value = values[field]
            # Funding is a panel-level event. Compare operating samples in channel-specific units.
            if field in self.previous and abs(value - self.previous[field]) > high - low:
                shifts.add(self.quantities[field])
            self.previous[field] = value
            # One follow-up sample confirms a new excursion for funding, never for the alarm itself.
            pending = self.pending.pop(field, None)
            if pending and ((pending[0] == "low" and value < low) or (pending[0] == "high" and value > high)):
                self.confirmed.append(pending[1])
            direction, level, normal = self.active.get(field, (None, None, 0))
            if low <= value <= high:
                if direction and self.rearm:
                    if normal + 1 >= REARM_NORMAL_SAMPLES:
                        del self.active[field]
                    else:
                        self.active[field] = (direction, level, normal + 1)
                continue
            side = "low" if value < low else "high"
            critical = minimum if side == "low" else maximum
            severe = critical is not None and (value <= critical if side == "low" else value >= critical)
            if side == direction and (level == "critical" or not severe):
                self.active[field] = (side, level, 0)
                continue
            level = "critical" if severe else "warning"
            kind = ("initial" if self.initial else "first_crossing" if field not in self.seen else
                    "rearmed" if direction is None else "escalation" if direction == side else "direction_change")
            self.active[field] = (side, level, 0)
            self.seen.add(field)
            if kind == "first_crossing":
                self.pending[field] = side, f"alarm/{t}/{field}"
            alerts.append(dict(channel=field, value=value, direction=side, severity=level, trigger=kind,
                               threshold=critical if severe else low if side == "low" else high,
                               evidence_id=f"alarm/{t}/{field}"))
        # Multiple probes of the same physical quantity count as one signal.
        if len(shifts) < min(2, len(self.limits)):
            self.pending.clear()
        self.initial = False
        return alerts

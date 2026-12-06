"""The cycle clock of an episode as AssetOpsBench's documents spell it.

A record of cycle c carries the timestamp epoch + c * seconds_per_cycle as a naive ISO date time, since the iot server
refuses bounds whose timezone awareness differs from the records, and one format per episode, so that string order equals
time order across the prehistory at negative cycles. wo stamps its documents through a
conversion to UTC that reads a naive datetime as local time, so wo gets the same instant as an aware UTC datetime. The
timeline of an episode (episode_timeline) puts cycle 0 at EPOCH, or at the last cycle of its day on a configuration with
an anchor, for the server processes and the question of the rows alike.
"""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_TOLERANCE = 1e-9  # cycles; a bound on a record's own timestamp must not round past it
EPOCH = datetime(2026, 1, 1)  # the timestamp of cycle 0 in every episode without an anchor, so that two runs of one seed write the same documents


@dataclass(frozen=True)
class Timeline:
    epoch: datetime
    seconds_per_cycle: float

    def __post_init__(self):
        if self.epoch.tzinfo is not None:
            raise ValueError("the epoch is a naive datetime, as the records' timestamps are")
        if not self.seconds_per_cycle > 0:
            raise ValueError("seconds_per_cycle must be positive")

    def at(self, cycle):
        return self.epoch + timedelta(seconds=self.seconds_per_cycle * cycle)

    def utc(self, cycle):
        """The cycle's instant as wo needs it, the record timestamp read as UTC."""
        return self.at(cycle).replace(tzinfo=timezone.utc)

    def timestamp(self, cycle):
        """Whole seconds when every cycle of the episode falls on one, microseconds otherwise."""
        whole = float(self.seconds_per_cycle).is_integer() and self.epoch.microsecond == 0
        return self.at(cycle).strftime("%Y-%m-%dT%H:%M:%S" if whole else "%Y-%m-%dT%H:%M:%S.%f")

    def cycle_of(self, moment):
        """The cycle whose record carries this naive timestamp, or the fraction between two cycles."""
        return (moment - self.epoch).total_seconds() / self.seconds_per_cycle

    def first_cycle_from(self, moment):
        """The first cycle whose timestamp is at or after the moment, which turns history's inclusive start and
        exclusive end into cycle bounds."""
        return math.ceil(self.cycle_of(moment) - _TOLERANCE)


def episode_timeline(config):
    """The timeline of the records of an episode: cycle 0 at EPOCH, and on a configuration with an anchor at the last cycle of
    the day of cycle 0 (EpisodeConfig.date_of), the last minute of that day at one minute per cycle, so that the timestamps fall
    on the day that the clock and the question name, cycle 1 opens the next day, and a window of whole days up to and including
    that day ends with cycle 0."""
    if config.anchors is None:
        return Timeline(EPOCH, config.seconds_per_cycle)
    next_day = datetime.fromisoformat(config.date_of(0)) + timedelta(days=1)
    return Timeline(next_day - timedelta(seconds=config.seconds_per_cycle), config.seconds_per_cycle)

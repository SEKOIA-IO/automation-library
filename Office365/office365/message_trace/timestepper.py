import datetime
import logging
import time
from collections.abc import Generator

from sekoia_automation.trigger import Trigger

from office365.metrics import EVENTS_LAG

logger = logging.getLogger(__name__)

# Minimum interval between two progress logs sent to the platform.
# The platform keeps a limited number of connector logs per hour: logging every time window
# (each minute in steady state, every few seconds while catching up a backlog) exhausts this quota
# and hides the recent activity of the connector.
PROGRESS_LOG_INTERVAL = datetime.timedelta(minutes=5)


class TimeStepper:
    def __init__(
        self,
        trigger: Trigger,
        start: datetime.datetime,
        end: datetime.datetime,
        frequency: datetime.timedelta,
        timedelta: datetime.timedelta,
        progress_log_interval: datetime.timedelta = PROGRESS_LOG_INTERVAL,
    ):
        self.trigger = trigger
        self.start = start
        self.end = end
        self.frequency = frequency
        self.timedelta = timedelta
        self.progress_log_interval = progress_log_interval

        self._last_progress_log: datetime.datetime | None = None
        self._forwarded_events = 0

    def add_forwarded_events(self, count: int) -> None:
        """
        Account events forwarded to the intake, reported in the next progress log
        """
        self._forwarded_events += count

    def _log_progress(self, now: datetime.datetime, current_lag: datetime.timedelta) -> None:
        """
        Summarize the collection progress, at most once per `progress_log_interval`
        """
        if self._last_progress_log is not None and now - self._last_progress_log < self.progress_log_interval:
            return

        self.trigger.log(
            message=(
                f"Time ranges queried up to {self.end.isoformat()}. "
                f"{self._forwarded_events} events forwarded since the last report. "
                f"Current lag {int(current_lag.total_seconds())} seconds."
            ),
            level="info",
        )
        self._last_progress_log = now
        self._forwarded_events = 0

    def ranges(
        self,
    ) -> Generator[tuple[datetime.datetime, datetime.datetime]]:
        while True:
            # return the current time range
            yield (self.start, self.end)

            # compute the next time range
            next_end = self.end + self.frequency
            now = datetime.datetime.now(datetime.UTC) - self.timedelta

            # Compute current lag
            current_lag = now - next_end
            self._log_progress(now, current_lag)
            EVENTS_LAG.labels(intake_key=self.trigger.configuration.intake_key).set(int(current_lag.total_seconds()))

            # If the next end is in the future
            if next_end > now:
                # compute the max date allowed in the future and set the next_end according
                current_difference = int((next_end - now).total_seconds())
                max_difference = min(
                    current_difference, self.frequency.total_seconds()
                )  # limit the end date in the future
                next_end = now + datetime.timedelta(seconds=max_difference)

                logger.debug(f"Timerange in the future. Waiting {max_difference} seconds for next batch.")
                time.sleep(max_difference)

            self.start = self.end
            self.end = next_end

    @classmethod
    def create(
        cls,
        trigger: Trigger,
        frequency: int = 60,
        timedelta: int = 1,
        start_time: int = 1,
    ) -> TimeStepper:
        t_frequency = datetime.timedelta(seconds=frequency)
        t_timedelta = datetime.timedelta(minutes=timedelta)

        if start_time == 0:
            end = datetime.datetime.now(datetime.UTC) - t_timedelta
        else:
            end = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=start_time)

        start = end - t_frequency

        return cls(trigger, start, end, t_frequency, t_timedelta)

    @classmethod
    def create_from_time(
        cls,
        trigger: Trigger,
        start: datetime.datetime,
        frequency: int = 60,
        timedelta: int = 1,
    ) -> TimeStepper:
        t_frequency = datetime.timedelta(seconds=frequency)
        t_timedelta = datetime.timedelta(minutes=timedelta)

        end = start + t_frequency

        return cls(trigger, start, end, t_frequency, t_timedelta)

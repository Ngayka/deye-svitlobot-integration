import logging
import math
import time
from enum import Enum

from app.config import Config
from app.deye_client import DeyeClient, DeyeAPIError
from app.svitlobot_client import SvitlobotClient, SvitlobotAPIError


logger = logging.getLogger(__name__)


class GridState(str, Enum):
    GRID_ON = "GRID_ON"
    GRID_OFF = "GRID_OFF"
    GRID_PARTIAL = "GRID_PARTIAL"
    UNKNOWN = "UNKNOWN"


class GridMonitor:

    def __init__(
        self,
        config: Config,
        deye_client: DeyeClient,
        svitlobot_client: SvitlobotClient,
    ) -> None:
        self.config = config
        self.deye_client = deye_client
        self.svitlobot_client = svitlobot_client

        self.state = GridState.UNKNOWN

        self._last_collection_time: int | None = None
        self._last_ping_at: float | None = None

        self._off_confirmations = 0
        self._off_resolved = False
        self._off_attempts = 0
        self._next_status_at = 0.0
        self._svitlobot_retry_at = 0.0
        self._last_signal_at: float | None = None
        self._last_voltages: tuple[float, float, float] | None = None

    def _get_voltages(
        self,
        data: dict,
    ) -> tuple[float, float, float]:
        """Extract grid voltage for all three phases."""

        phases = ("GridVoltageL1", "GridVoltageL2", "GridVoltageL3")
        rows = data["dataList"]
        if not isinstance(rows, list):
            raise ValueError("Invalid telemetry list")

        values = {}
        for item in rows:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                raise ValueError("Invalid telemetry item")
            key = item["key"]
            if key in phases:
                value = item["value"]
                if key in values or isinstance(value, bool):
                    raise ValueError("Invalid grid voltage field")
                values[key] = float(value)

        voltages = tuple(values[key] for key in phases)

        if any(
            not math.isfinite(value) or value < 0
            for value in voltages
        ):
            raise ValueError("Invalid grid voltage")

        return voltages

    def _detect_state(
        self,
        voltages: tuple[float, float, float],
    ) -> GridState:
        """Determine grid state from phase voltages."""

        active_phases = sum(
            voltage >= self.config.grid_voltage_threshold
            for voltage in voltages
        )

        if active_phases == 3:
            return GridState.GRID_ON

        if active_phases == 0:
            return GridState.GRID_OFF

        return GridState.GRID_PARTIAL

    def _set_state(self, new_state: GridState) -> None:
        """Update and log grid state."""

        if new_state != self.state:
            logger.info(
                "Grid state changed: %s -> %s",
                self.state.value,
                new_state.value,
            )

            self.state = new_state

    def _handle_unknown(self) -> None:
        self._off_confirmations = 0
        self._set_state(GridState.UNKNOWN)

    def _handle_grid_on(self, state: GridState) -> None:
        """Handle full or partial grid availability."""

        self._off_confirmations = 0
        self._off_resolved = False
        self._off_attempts = 0
        self._set_state(state)
        now = time.monotonic()
        if (
            self._signal_due(now)
            and (
                self._last_ping_at is None
                or now - self._last_ping_at >= self.config.ping_interval
            )
        ):
            self._last_ping_at = self._last_signal_at = now
            self.svitlobot_client.ping()

    def _signal_due(self, now: float) -> bool:
        return now >= self._svitlobot_retry_at and (
            self._last_signal_at is None or now - self._last_signal_at >= 60
        )

    def _handle_grid_off(self, is_new_sample: bool, collection_time: int) -> None:
        """Confirm outage using distinct telemetry samples."""
        if is_new_sample:
            self._off_confirmations = min(2, self._off_confirmations + 1)

        if self._off_confirmations < 2:
            logger.info("Possible outage: confirmation %s/2", self._off_confirmations)
            return

        self._set_state(GridState.GRID_OFF)
        now = time.monotonic()
        if self._off_resolved or now < self._next_status_at or not self._signal_due(now):
            return

        self._next_status_at = now + self.config.ping_interval
        if not self.config.dry_run:
            status_id = self.svitlobot_client.get_status()["status"]["id"]
            if status_id == 2:
                self._off_resolved = True
                logger.info("Svitlobot channel already reports GRID OFF")
                return
            if status_id != 1:
                logger.warning(
                    "Svitlobot channel state is inconclusive | status_id=%s",
                    status_id,
                )

                return

        if self._off_attempts >= 2:
            self._off_resolved = True
            logger.error("Svitlobot outage notification attempt limit reached")
            return

        if time.time() - collection_time > self.config.max_data_age:
            self._handle_unknown()
            logger.warning("Telemetry expired while checking channel status")
            return

        self._off_attempts += 1
        self._last_signal_at = time.monotonic()
        self.svitlobot_client.ping_off()
        self._off_resolved = True

    def poll(self) -> None:
        """Execute one monitoring cycle."""

        try:
            data = self.deye_client.get_latest_data()

            timestamp = data["collectionTime"]
            if type(timestamp) is not int and not (
                isinstance(timestamp, str) and timestamp.isascii() and timestamp.isdecimal()
            ):
                raise ValueError("Invalid collectionTime")
            collection_time = int(timestamp)
            if collection_time <= 0:
                raise ValueError("Invalid collectionTime")
            now = time.time()
            data_age = now - collection_time

            if (
                data_age > self.config.max_data_age or data_age < -10
            ):
                logger.warning(
                    "Invalid telemetry age: %.0f sec",
                    data_age,
                )

                self._handle_unknown()
                return

            if (
                self._last_collection_time is not None
                and collection_time < self._last_collection_time
            ):
                logger.warning("Out-of-order telemetry")
                self._handle_unknown()
                return

            is_new_sample = (
                collection_time != self._last_collection_time
            )

            if is_new_sample:
                if (
                    self._last_collection_time is not None
                    and now - self._last_collection_time > self.config.max_data_age
                ):
                    self._off_confirmations = 0
                self._last_collection_time = collection_time
                self._last_voltages = None

            try:
                voltages = self._get_voltages(data)
            except (KeyError, ValueError, TypeError, OverflowError):
                self._last_voltages = None
                raise

            if not is_new_sample and voltages != self._last_voltages:
                self._last_voltages = None
                raise ValueError("Conflicting or invalid telemetry for collectionTime")
            self._last_voltages = voltages
            if not is_new_sample and self.state == GridState.UNKNOWN:
                return

            detected_state = self._detect_state(voltages)

            logger.info(
                "L1=%.2f V | L2=%.2f V | L3=%.2f V | "
                "Age=%.0f sec | Detected=%s",
                *voltages,
                data_age,
                detected_state.value,
            )

        except (
            DeyeAPIError,
            KeyError,
            ValueError,
            TypeError,
            OverflowError,
        ) as error:
            logger.warning(
                "Telemetry error: %s",
                type(error).__name__,
            )

            self._handle_unknown()
            return

        try:
            if detected_state == GridState.GRID_OFF:
                self._handle_grid_off(is_new_sample, collection_time)

            else:
                if detected_state == GridState.GRID_PARTIAL:
                    logger.warning("Partial grid phase loss")

                self._handle_grid_on(detected_state)

        except SvitlobotAPIError as error:
            if error.retry_after:
                self._svitlobot_retry_at = time.monotonic() + error.retry_after
            logger.error("Svitlobot error: %s", error)

    def run(self) -> None:
        """Run continuous monitoring."""

        logger.info(
            "Grid monitoring started | DRY_RUN=%s",
            self.config.dry_run,
        )

        while True:
            started_at = time.monotonic()

            self.poll()

            elapsed = time.monotonic() - started_at

            time.sleep(
                max(0, self.config.poll_interval - elapsed)
            )

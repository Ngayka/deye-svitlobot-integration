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
        self._off_signal_sent = False

    def _get_voltages(
        self,
        data: dict,
    ) -> tuple[float, float, float]:
        """Extract grid voltage for all three phases."""

        values = {
            item["key"]: item["value"]
            for item in data["dataList"]
        }

        voltages = (
            float(values["GridVoltageL1"]),
            float(values["GridVoltageL2"]),
            float(values["GridVoltageL3"]),
        )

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
        self._off_signal_sent = False

        previous_state = self.state

        self._set_state(state)

        now = time.monotonic()

        restored = previous_state in (
            GridState.GRID_OFF,
            GridState.UNKNOWN,
        )

        ping_due = (
                self._last_ping_at is None
                or now - self._last_ping_at
                >= self.config.ping_interval - 5
        )

        if restored or ping_due:
            self.svitlobot_client.ping()
            self._last_ping_at = time.monotonic()

    def _handle_grid_off(self, is_new_sample: bool) -> None:
        """Confirm outage using distinct telemetry samples."""

        if is_new_sample:
            self._off_confirmations += 1

        if self._off_confirmations < 2:
            logger.info(
                "Possible outage: confirmation %s/2",
                self._off_confirmations,
            )
            return

        self._set_state(GridState.GRID_OFF)

        if not self._off_signal_sent:
            self.svitlobot_client.ping_off()
            self._off_signal_sent = True
            self._last_ping_at = None

    def poll(self) -> None:
        """Execute one monitoring cycle."""

        try:
            data = self.deye_client.get_latest_data()

            collection_time = int(data["collectionTime"])
            data_age = time.time() - collection_time

            if (
                data_age > self.config.max_data_age
                or data_age < -10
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

            voltages = self._get_voltages(data)
            detected_state = self._detect_state(voltages)

            is_new_sample = (
                collection_time != self._last_collection_time
            )

            self._last_collection_time = collection_time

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
                self._handle_grid_off(is_new_sample)

            else:
                if detected_state == GridState.GRID_PARTIAL:
                    logger.warning("Partial grid phase loss")

                self._handle_grid_on(detected_state)

        except SvitlobotAPIError as error:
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
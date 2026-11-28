import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def get_required_env(name: str) -> str:
    value = os.getenv(name)

    if value is None or not value.strip():
        raise ValueError(
            f"Required environment variable is missing: {name}"
        )

    return value


def get_bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name, str(default)).strip().lower()

    if value in ("true", "1", "yes"):
        return True

    if value in ("false", "0", "no"):
        return False

    raise ValueError(f"Invalid boolean value for {name}")


@dataclass(frozen=True)
class Config:
    # Deye Cloud API
    deye_base_url: str
    deye_app_id: str
    deye_app_secret: str = field(repr=False)
    deye_email: str = field(repr=False)
    deye_password: str = field(repr=False)
    deye_station_id: int
    deye_inverter_sn: str

    # Svitlobot API
    svitlobot_base_url: str
    svitlobot_channel_key: str = field(repr=False)

    # Monitoring
    poll_interval: int
    ping_interval: int
    max_data_age: int
    grid_voltage_threshold: float
    request_timeout: int

    # Application
    dry_run: bool
    log_level: str

    def __post_init__(self) -> None:
        positive_fields = (
            "deye_station_id",
            "poll_interval",
            "ping_interval",
            "max_data_age",
            "grid_voltage_threshold",
            "request_timeout",
        )

        for name in positive_fields:
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")

        if self.ping_interval < 60:
            raise ValueError(
                "PING_INTERVAL must be at least 60 seconds"
            )

        if self.log_level not in (
            "DEBUG",
            "INFO",
            "WARNING",
            "ERROR",
            "CRITICAL",
        ):
            raise ValueError("Invalid LOG_LEVEL")


def load_config() -> Config:
    return Config(
        # Deye Cloud API
        deye_base_url=get_required_env(
            "DEYE_BASE_URL"
        ).rstrip("/"),
        deye_app_id=get_required_env("DEYE_APP_ID"),
        deye_app_secret=get_required_env("DEYE_APP_SECRET"),
        deye_email=get_required_env("DEYE_EMAIL"),
        deye_password=get_required_env("DEYE_PASSWORD"),
        deye_station_id=int(
            get_required_env("DEYE_STATION_ID")
        ),
        deye_inverter_sn=get_required_env(
            "DEYE_INVERTER_SN"
        ),

        # Svitlobot API
        svitlobot_base_url=get_required_env(
            "SVITLOBOT_BASE_URL"
        ).rstrip("/"),
        svitlobot_channel_key=get_required_env(
            "SVITLOBOT_CHANNEL_KEY"
        ),

        # Monitoring
        poll_interval=int(os.getenv("POLL_INTERVAL", "60")),
        ping_interval=int(os.getenv("PING_INTERVAL", "120")),
        max_data_age=int(os.getenv("MAX_DATA_AGE", "300")),
        grid_voltage_threshold=float(
            os.getenv("GRID_VOLTAGE_THRESHOLD", "100")
        ),
        request_timeout=int(
            os.getenv("REQUEST_TIMEOUT", "15")
        ),

        # Application
        dry_run=get_bool_env("DRY_RUN", default=True),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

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
    deye_base_url: str = field(repr=False)
    deye_app_id: str = field(repr=False)
    deye_app_secret: str = field(repr=False)
    deye_email: str = field(repr=False)
    deye_password: str = field(repr=False)
    deye_station_id: int = field(repr=False)
    deye_inverter_sn: str = field(repr=False)

    # Svitlobot API
    svitlobot_base_url: str = field(repr=False)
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
            value = getattr(self, name)
            valid_type = type(value) is int or (
                name == "grid_voltage_threshold" and type(value) is float
            )
            if not valid_type or value <= 0 or (
                type(value) is float and not math.isfinite(value)
            ):
                raise ValueError(f"{name} must be a finite positive number")

        for name in (
            "deye_app_id", "deye_app_secret", "deye_email", "deye_password",
            "deye_inverter_sn", "svitlobot_channel_key",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Required configuration: {name}")

        for name in ("deye_base_url", "svitlobot_base_url"):
            value = getattr(self, name)
            try:
                url = urlsplit(value)
                valid = (
                    url.scheme == "https" and url.hostname and url.username is None
                    and url.port != 0
                    and not any(c.isspace() or not c.isprintable() for c in value)
                    and not any(c in value for c in ("\\", "?", "#"))
                )
            except (ValueError, TypeError, AttributeError):
                valid = False
            if not valid:
                raise ValueError(f"Invalid HTTPS base URL: {name}")

        if type(self.dry_run) is not bool:
            raise ValueError("Invalid DRY_RUN")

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


def get_number_env(name: str, converter, default: str | None = None):
    value = get_required_env(name) if default is None else os.getenv(name, default)
    try:
        return converter(value)
    except ValueError:
        raise ValueError(f"Invalid numeric value for {name}") from None


def load_config() -> Config:
    load_dotenv(BASE_DIR / ".env", interpolate=False)
    return Config(
        # Deye Cloud API
        deye_base_url=get_required_env(
            "DEYE_BASE_URL"
        ).rstrip("/"),
        deye_app_id=get_required_env("DEYE_APP_ID"),
        deye_app_secret=get_required_env("DEYE_APP_SECRET"),
        deye_email=get_required_env("DEYE_EMAIL"),
        deye_password=get_required_env("DEYE_PASSWORD"),
        deye_station_id=get_number_env("DEYE_STATION_ID", int),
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
        poll_interval=get_number_env("POLL_INTERVAL", int, "60"),
        ping_interval=get_number_env("PING_INTERVAL", int, "120"),
        max_data_age=get_number_env("MAX_DATA_AGE", int, "180"),
        grid_voltage_threshold=get_number_env("GRID_VOLTAGE_THRESHOLD", float, "100"),
        request_timeout=get_number_env("REQUEST_TIMEOUT", int, "15"),

        # Application
        dry_run=get_bool_env("DRY_RUN", default=True),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )

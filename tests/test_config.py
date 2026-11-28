from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.config import load_config


@pytest.fixture
def isolated_env(config, monkeypatch):
    monkeypatch.setattr("app.config.load_dotenv", Mock())
    for name, value in vars(config).items():
        key = name.upper()
        if name.startswith(("deye_", "svitlobot_")):
            monkeypatch.setenv(key, str(value))
        else:
            monkeypatch.delenv(key, raising=False)


def test_default_config(isolated_env):
    config = load_config()
    assert config.dry_run is True
    assert (config.poll_interval, config.ping_interval, config.max_data_age) == (60, 120, 180)


@pytest.mark.parametrize("value, expected", [(" TRUE ", True), ("1", True), ("No", False)])
def test_boolean_values(isolated_env, monkeypatch, value, expected):
    monkeypatch.setenv("DRY_RUN", value)
    assert load_config().dry_run is expected


@pytest.mark.parametrize("key, value", [
    ("DRY_RUN", "unexpected-private-value"),
    ("GRID_VOLTAGE_THRESHOLD", "NaN"),
    ("GRID_VOLTAGE_THRESHOLD", "-Infinity"),
    ("GRID_VOLTAGE_THRESHOLD", "Infinity"),
    ("PING_INTERVAL", "59"),
    ("POLL_INTERVAL", "0"),
    ("MAX_DATA_AGE", "-1"),
    ("REQUEST_TIMEOUT", "unexpected-private-value"),
    ("DEYE_STATION_ID", "unexpected-private-value"),
    ("DEYE_APP_SECRET", "  "),
    ("DEYE_BASE_URL", "http://example.com"),
    ("DEYE_BASE_URL", "https://user:unexpected-private-value@example.com"),
    ("SVITLOBOT_BASE_URL", "https://example.com?key=unexpected-private-value"),
    ("SVITLOBOT_BASE_URL", "https://example.com:invalid"),
])
def test_invalid_settings(isolated_env, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError) as error:
        load_config()
    assert key.lower() in str(error.value).lower()
    assert "unexpected-private-value" not in str(error.value)


def test_missing_settings(isolated_env, monkeypatch):
    monkeypatch.delenv("SVITLOBOT_CHANNEL_KEY")
    with pytest.raises(ValueError, match="SVITLOBOT_CHANNEL_KEY"):
        load_config()


def test_config_repr_omits_credentials(config):
    for name in ("deye_app_id", "deye_app_secret", "deye_email", "deye_password",
                 "deye_inverter_sn", "svitlobot_channel_key"):
        assert getattr(config, name) not in repr(config)


def test_constructor_rejects_string_dry_run(config):
    with pytest.raises(ValueError, match="DRY_RUN"):
        replace(config, dry_run="false")

import pytest

from app.config import Config


@pytest.fixture
def config():
    return Config(
        deye_base_url="https://example.com/v1.0",
        deye_app_id="test-app-id",
        deye_app_secret="test-secret",
        deye_email="test@example.com",
        deye_password="test-password",
        deye_station_id=123,
        deye_inverter_sn="1234567890",
        svitlobot_base_url="https://example.com",
        svitlobot_channel_key="test-key",
        poll_interval=60,
        ping_interval=120,
        max_data_age=180,
        grid_voltage_threshold=100,
        request_timeout=15,
        dry_run=True,
        log_level="INFO",
    )
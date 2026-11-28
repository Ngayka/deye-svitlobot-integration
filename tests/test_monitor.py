import time
from unittest.mock import Mock

import pytest

from app.deye_client import DeyeAPIError
from app.monitor import GridMonitor, GridState
from app.svitlobot_client import SvitlobotAPIError


def make_telemetry(l1, l2, l3, timestamp=None):
    return {
        "collectionTime": (
            int(time.time())
            if timestamp is None
            else timestamp
        ),
        "dataList": [
            {"key": "GridVoltageL1", "value": str(l1)},
            {"key": "GridVoltageL2", "value": str(l2)},
            {"key": "GridVoltageL3", "value": str(l3)},
        ],
    }


@pytest.fixture
def monitor(config):
    deye = Mock()
    svitlobot = Mock()

    return GridMonitor(config, deye, svitlobot)


def test_grid_on(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(230, 230, 230)
    )

    monitor.poll()

    assert monitor.state == GridState.GRID_ON
    monitor.svitlobot_client.ping.assert_called_once()
    monitor.svitlobot_client.ping_off.assert_not_called()


@pytest.mark.parametrize(
    "voltages",
    [
        (230, 0, 0),
        (0, 230, 0),
        (0, 0, 230),
        (230, 230, 0),
        (230, 0, 230),
        (0, 230, 230),
    ],
)
def test_grid_partial(monitor, voltages):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(*voltages)
    )

    monitor.poll()

    assert monitor.state == GridState.GRID_PARTIAL
    monitor.svitlobot_client.ping.assert_called_once()
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_outage_requires_two_samples(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(0, 0, 0, now),
    ]

    monitor.poll()

    monitor.svitlobot_client.ping_off.assert_not_called()

    monitor.poll()

    assert monitor.state == GridState.GRID_OFF
    monitor.svitlobot_client.ping_off.assert_called_once()


def test_duplicate_sample_does_not_confirm_outage(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(0, 0, 0)
    )

    monitor.poll()
    monitor.poll()
    monitor.poll()

    assert monitor.state != GridState.GRID_OFF
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_off_signal_sent_only_once(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 132),
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(0, 0, 0, now),
    ]

    monitor.poll()
    monitor.poll()
    monitor.poll()

    assert monitor.state == GridState.GRID_OFF
    monitor.svitlobot_client.ping_off.assert_called_once()


def test_grid_restored(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 132),
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(230, 230, 230, now),
    ]

    monitor.poll()
    monitor.poll()

    assert monitor.state == GridState.GRID_OFF

    monitor.poll()

    assert monitor.state == GridState.GRID_ON
    monitor.svitlobot_client.ping_off.assert_called_once()
    monitor.svitlobot_client.ping.assert_called_once()


def test_stale_telemetry(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(
            0, 0, 0,
            int(time.time()) - monitor.config.max_data_age - 10,
        )
    )

    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_deye_api_unavailable(monitor):
    monitor.deye_client.get_latest_data.side_effect = (
        DeyeAPIError("Connection failed")
    )

    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()


@pytest.mark.parametrize(
    "voltage",
    ["nan", "inf", "-1", "invalid", None],
)
def test_invalid_voltage(monitor, voltage):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(voltage, 230, 230)
    )

    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_missing_phase(monitor):
    data = make_telemetry(230, 230, 230)
    data["dataList"].pop()

    monitor.deye_client.get_latest_data.return_value = data

    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_svitlobot_api_unavailable(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(230, 230, 230)
    )

    monitor.svitlobot_client.ping.side_effect = (
        SvitlobotAPIError("Connection failed")
    )

    monitor.poll()

    assert monitor.state == GridState.GRID_ON


def test_ping_interval(monitor, monkeypatch):
    clock = Mock(return_value=1000.0)

    monkeypatch.setattr(
        "app.monitor.time.monotonic", clock
    )

    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(230, 230, 230)
    )

    monitor.poll()

    clock.return_value = 1060.0
    monitor.poll()

    assert monitor.svitlobot_client.ping.call_count == 1

    clock.return_value = 1120.0
    monitor.poll()

    assert monitor.svitlobot_client.ping.call_count == 2


def test_ping_retry_after_failure(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(230, 230, 230)
    )

    monitor.svitlobot_client.ping.side_effect = [
        SvitlobotAPIError("Connection failed"),
        True,
    ]

    monitor.poll()
    monitor.poll()

    assert monitor.svitlobot_client.ping.call_count == 2
    assert monitor.state == GridState.GRID_ON


def test_temporary_outage(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(230, 230, 230, now - 132),
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(230, 230, 230, now),
    ]

    monitor.poll()
    monitor.poll()
    monitor.poll()

    assert monitor.state == GridState.GRID_ON
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_future_telemetry(monitor):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(
            230, 230, 230,
            int(time.time()) + 60,
        )
    )

    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_out_of_order_telemetry(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(230, 230, 230, now),
        make_telemetry(0, 0, 0, now - 66),
    ]

    monitor.poll()
    monitor.poll()

    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_api_error_resets_off_confirmation(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 66),
        DeyeAPIError("Connection failed"),
        make_telemetry(0, 0, 0, now),
    ]

    monitor.poll()
    monitor.poll()
    monitor.poll()

    monitor.svitlobot_client.ping_off.assert_not_called()


def test_ping_off_retry_after_failure(monitor):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 132),
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(0, 0, 0, now),
    ]

    monitor.svitlobot_client.ping_off.side_effect = [
        SvitlobotAPIError("Connection failed"),
        True,
    ]

    monitor.poll()
    monitor.poll()
    monitor.poll()

    assert monitor.state == GridState.GRID_OFF
    assert monitor.svitlobot_client.ping_off.call_count == 2
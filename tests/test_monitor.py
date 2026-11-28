import time
from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.deye_client import DeyeAPIError
from app.monitor import GridMonitor, GridState
from app.svitlobot_client import SvitlobotAPIError, SvitlobotClient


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
def clock(monkeypatch):
    clock = Mock(return_value=10_000)
    monkeypatch.setattr("app.monitor.time.monotonic", clock)
    monkeypatch.setattr("app.monitor.time.time", clock)
    return clock


@pytest.fixture
def monitor(config, clock):
    deye = Mock()
    svitlobot = Mock()
    svitlobot.get_status.return_value = {"status": {"id": 1}}

    return GridMonitor(replace(config, dry_run=False), deye, svitlobot)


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


def test_grid_restored(monitor, clock):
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
    monitor.svitlobot_client.ping.assert_not_called()

    clock.return_value += 60
    monitor.deye_client.get_latest_data.side_effect = None
    monitor.deye_client.get_latest_data.return_value = make_telemetry(230, 230, 230)
    monitor.poll()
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


def test_ping_retry_after_failure(monitor, clock):
    monitor.deye_client.get_latest_data.return_value = (
        make_telemetry(230, 230, 230)
    )

    monitor.svitlobot_client.ping.side_effect = [
        SvitlobotAPIError("Connection failed"),
        True,
    ]

    monitor.poll()
    monitor.poll()
    assert monitor.svitlobot_client.ping.call_count == 1

    clock.return_value += monitor.config.ping_interval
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


def test_ping_off_retry_after_failure(monitor, clock):
    now = int(time.time())

    monitor.deye_client.get_latest_data.side_effect = [
        make_telemetry(0, 0, 0, now - 66),
        make_telemetry(0, 0, 0, now),
        make_telemetry(0, 0, 0, now + 120),
    ]

    monitor.svitlobot_client.ping_off.side_effect = [
        SvitlobotAPIError("Connection failed"),
        True,
    ]

    monitor.poll()
    monitor.poll()
    assert monitor.svitlobot_client.ping_off.call_count == 1
    clock.return_value += monitor.config.ping_interval
    monitor.poll()

    assert monitor.state == GridState.GRID_OFF
    assert monitor.svitlobot_client.ping_off.call_count == 2
    assert [call[0] for call in monitor.svitlobot_client.method_calls] == [
        "get_status", "ping_off", "get_status", "ping_off",
    ]


def set_grid(monitor, *voltages):
    monitor.deye_client.get_latest_data.return_value = make_telemetry(*voltages)
    monitor.poll()


def confirm_outage(monitor, clock):
    set_grid(monitor, 0, 0, 0)
    clock.return_value += 66
    set_grid(monitor, 0, 0, 0)


def test_restart_when_channel_already_off(monitor, clock):
    monitor.svitlobot_client.get_status.return_value = {"status": {"id": 2}}
    confirm_outage(monitor, clock)
    clock.return_value += 120
    set_grid(monitor, 0, 0, 0)
    assert monitor.state == GridState.GRID_OFF
    monitor.svitlobot_client.get_status.assert_called_once()
    monitor.svitlobot_client.ping_off.assert_not_called()


@pytest.mark.parametrize("status_id", [0, 3, 4, None])
def test_status_unavailable_or_inconclusive(monitor, clock, status_id):
    status = monitor.svitlobot_client.get_status
    status.side_effect = [
        SvitlobotAPIError("timeout") if status_id is None else {"status": {"id": status_id}},
        {"status": {"id": 1}},
    ]
    confirm_outage(monitor, clock)
    clock.return_value += 119
    set_grid(monitor, 0, 0, 0)
    status.assert_called_once()
    monitor.svitlobot_client.ping_off.assert_not_called()
    clock.return_value += 1
    set_grid(monitor, 0, 0, 0)
    monitor.svitlobot_client.ping_off.assert_called_once()


def test_response_lost_after_off_accepted(monitor, clock):
    monitor.svitlobot_client.get_status.side_effect = [
        {"status": {"id": 1}}, {"status": {"id": 2}},
    ]
    monitor.svitlobot_client.ping_off.side_effect = SvitlobotAPIError("timeout")
    confirm_outage(monitor, clock)
    clock.return_value += 120
    set_grid(monitor, 0, 0, 0)
    assert monitor.svitlobot_client.get_status.call_count == 2
    monitor.svitlobot_client.ping_off.assert_called_once()


def test_off_has_bounded_attempts_during_persistent_errors(monitor, clock):
    monitor.svitlobot_client.ping_off.side_effect = SvitlobotAPIError("timeout")
    confirm_outage(monitor, clock)
    for _ in range(5):
        clock.return_value += 120
        set_grid(monitor, 0, 0, 0)
    assert monitor.svitlobot_client.ping_off.call_count == 2
    assert monitor.svitlobot_client.get_status.call_count == 3


def test_on_after_unknown_keeps_ping_cadence_and_requires_new_sample(monitor, clock):
    set_grid(monitor, 230, 230, 230)
    monitor.deye_client.get_latest_data.side_effect = DeyeAPIError("timeout")
    monitor.poll()
    monitor.deye_client.get_latest_data.side_effect = None
    monitor.poll()
    assert monitor.state == GridState.UNKNOWN
    clock.return_value += 119
    set_grid(monitor, 230, 0, 0)
    assert monitor.state == GridState.GRID_PARTIAL
    monitor.svitlobot_client.ping.assert_called_once()
    clock.return_value += 1
    monitor.poll()
    assert monitor.svitlobot_client.ping.call_count == 2


def test_duplicate_timestamp_with_conflicting_voltage_is_quarantined(monitor, clock):
    set_grid(monitor, 0, 0, 0)
    set_grid(monitor, 230, 0, 0)
    assert monitor.state == GridState.UNKNOWN
    set_grid(monitor, 0, 0, 0)
    clock.return_value += 66
    set_grid(monitor, 0, 0, 0)
    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping.assert_not_called()
    monitor.svitlobot_client.ping_off.assert_not_called()
    clock.return_value += 66
    set_grid(monitor, 0, 0, 0)
    assert monitor.state == GridState.GRID_OFF


def test_old_confirmation_cannot_bridge_telemetry_gap(monitor, clock):
    set_grid(monitor, 0, 0, 0)
    clock.return_value += 181
    set_grid(monitor, 0, 0, 0)
    monitor.svitlobot_client.ping_off.assert_not_called()
    clock.return_value += 66
    set_grid(monitor, 0, 0, 0)
    monitor.svitlobot_client.ping_off.assert_called_once()


@pytest.mark.parametrize("rows", [{}, [None], [{"key": []}], [
    {"key": "GridVoltageL1", "value": 230},
    {"key": "GridVoltageL1", "value": 0},
    {"key": "GridVoltageL2", "value": 0},
    {"key": "GridVoltageL3", "value": 0},
]])
def test_malformed_measurements(monitor, rows):
    data = make_telemetry(0, 0, 0)
    data["dataList"] = rows
    monitor.deye_client.get_latest_data.return_value = data
    monitor.poll()
    assert monitor.state == GridState.UNKNOWN
    assert not monitor.svitlobot_client.method_calls


def test_telemetry_ages_out_during_status_read(monitor, clock):
    def delayed_status():
        clock.return_value += 181
        return {"status": {"id": 1}}

    monitor.svitlobot_client.get_status.side_effect = delayed_status
    confirm_outage(monitor, clock)
    assert monitor.state == GridState.UNKNOWN
    monitor.svitlobot_client.ping_off.assert_not_called()


def test_rate_limit_delays_signals_even_after_recovery(monitor, clock):
    monitor.svitlobot_client.get_status.side_effect = SvitlobotAPIError(
        "rate limit", retry_after=300
    )
    confirm_outage(monitor, clock)
    clock.return_value += 120
    set_grid(monitor, 230, 0, 0)
    assert monitor.state == GridState.GRID_PARTIAL
    monitor.svitlobot_client.ping.assert_not_called()
    clock.return_value += 180
    set_grid(monitor, 230, 0, 0)
    monitor.svitlobot_client.ping.assert_called_once()


def test_dry_run_monitor_never_requests_svitlobot(config, clock, caplog):
    caplog.set_level("INFO")
    client = SvitlobotClient(config)
    client.session.close()
    client.session = Mock()
    monitor = GridMonitor(config, Mock(), client)

    confirm_outage(monitor, clock)
    clock.return_value += 120
    set_grid(monitor, 230, 0, 0)

    client.session.get.assert_not_called()
    assert "[DRY RUN] channelPingOff" in caplog.messages
    assert "[DRY RUN] channelPing" in caplog.messages
    assert config.svitlobot_channel_key not in caplog.text

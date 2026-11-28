from dataclasses import replace
from unittest.mock import Mock

import pytest
import requests

from app.svitlobot_client import (
    SvitlobotClient,
    SvitlobotAPIError,
)


@pytest.fixture
def client(config):
    client = SvitlobotClient(config)
    client.session = Mock()

    yield client

    client.close()


@pytest.fixture
def live_client(config):
    live_config = replace(config, dry_run=False)

    client = SvitlobotClient(live_config)
    client.session = Mock()

    yield client

    client.close()


def make_response(data=None, status_code=200):
    response = Mock()
    response.status_code = status_code
    response.json.return_value = data

    return response


def test_get_status(client):
    client.session.get.return_value = make_response({
        "channel_id": 123,
        "status": {
            "id": 1,
            "description": "світло є",
        },
    })

    data = client.get_status()

    assert data["channel_id"] == 123
    assert data["status"]["id"] == 1


def test_status_endpoint(client):
    client.session.get.return_value = make_response({
        "status": {"id": 1},
    })

    client.get_status()

    kwargs = client.session.get.call_args.kwargs

    assert kwargs["url"] == (
        "https://example.com/status"
    )

    assert kwargs["params"] == {
        "channel_key": "test-key",
        "json": "true",
        "short": 1,
    }


@pytest.mark.parametrize("status_id", [0, 1, 2, 3, 4])
def test_valid_status_ids(client, status_id):
    client.session.get.return_value = make_response({
        "status": {"id": status_id},
    })

    assert client.get_status()["status"]["id"] == status_id


def test_dry_run_ping(client):
    result = client.ping()

    assert result is False
    client.session.get.assert_not_called()


def test_dry_run_ping_off(client):
    result = client.ping_off()

    assert result is False
    client.session.get.assert_not_called()


def test_live_ping(live_client):
    live_client.session.get.return_value = make_response()

    result = live_client.ping()

    assert result is True

    kwargs = live_client.session.get.call_args.kwargs

    assert kwargs["url"] == (
        "https://example.com/channelPing"
    )

    assert kwargs["params"] == {
        "channel_key": "test-key",
    }


def test_live_ping_off(live_client):
    live_client.session.get.return_value = make_response()

    result = live_client.ping_off()

    assert result is True

    kwargs = live_client.session.get.call_args.kwargs

    assert kwargs["url"] == (
        "https://example.com/channelPingOff"
    )

    assert kwargs["params"] == {
        "channel_key": "test-key",
    }


def test_request_timeout(client):
    client.session.get.return_value = make_response({
        "status": {"id": 1},
    })

    client.get_status()

    kwargs = client.session.get.call_args.kwargs

    assert kwargs["timeout"] == 15


def test_redirects_disabled(client):
    client.session.get.return_value = make_response({
        "status": {"id": 1},
    })

    client.get_status()

    kwargs = client.session.get.call_args.kwargs

    assert kwargs["allow_redirects"] is False


@pytest.mark.parametrize(
    "status_code",
    [301, 302, 400, 401, 403, 404, 429, 500, 503],
)
def test_http_errors(client, status_code):
    client.session.get.return_value = make_response(
        status_code=status_code,
    )

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


@pytest.mark.parametrize(
    "exception",
    [
        requests.Timeout,
        requests.ConnectionError,
    ],
)
def test_network_errors(client, exception):
    client.session.get.side_effect = exception

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


def test_invalid_json(client):
    response = make_response()
    response.json.side_effect = ValueError("Invalid JSON")

    client.session.get.return_value = response

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


@pytest.mark.parametrize("data", [None, [], "invalid"])
def test_invalid_response_format(client, data):
    client.session.get.return_value = make_response(data)

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


def test_missing_status(client):
    client.session.get.return_value = make_response({})

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


@pytest.mark.parametrize("status_id", [None, -1, 99, True, 1.0, "1"])
def test_invalid_status_id(client, status_id):
    client.session.get.return_value = make_response({
        "status": {"id": status_id},
    })

    with pytest.raises(SvitlobotAPIError):
        client.get_status()


def test_secret_not_exposed_in_error(client):
    client.session.get.side_effect = requests.ConnectionError(
        "Connection failed: channel_key=test-key"
    )

    with pytest.raises(SvitlobotAPIError) as error:
        client.get_status()

    assert "test-key" not in str(error.value)


def test_live_ping_failure(live_client):
    live_client.session.get.return_value = make_response(
        status_code=500,
    )

    with pytest.raises(SvitlobotAPIError):
        live_client.ping()


def test_live_ping_off_failure(live_client):
    live_client.session.get.return_value = make_response(
        status_code=500,
    )

    with pytest.raises(SvitlobotAPIError):
        live_client.ping_off()


def test_close_session(client):
    client.close()

    client.session.close.assert_called_once()


def test_retry_after_header(client):
    response = make_response(status_code=429)
    response.headers = {"Retry-After": "180"}
    client.session.get.return_value = response
    with pytest.raises(SvitlobotAPIError) as error:
        client.get_status()
    assert error.value.retry_after == 180


def test_accepted_off_is_an_unconfirmed_result(live_client):
    live_client.session.get.return_value = make_response(status_code=202)
    with pytest.raises(SvitlobotAPIError, match="later processing"):
        live_client.ping_off()

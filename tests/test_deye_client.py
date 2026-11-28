import hashlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from app.deye_client import DeyeClient, DeyeAPIError


time = SimpleNamespace(time=lambda: 10_000, monotonic=lambda: 10_000)


@pytest.fixture(autouse=True)
def deye_clock(monkeypatch):
    monkeypatch.setattr("app.deye_client.time", time)


@pytest.fixture
def client(config):
    client = DeyeClient(config)
    client.session = Mock()

    yield client

    client.close()


def make_response(data, status_code=200):
    response = Mock()
    response.status_code = status_code
    response.ok = 200 <= status_code < 400
    response.json.return_value = data

    return response


def token_response():
    return make_response({
        "success": True,
        "code": "1000000",
        "accessToken": "test-access-token",
        "refreshToken": "test-refresh-token",
        "tokenType": "bearer",
        "expiresIn": 5183999,
    })


def telemetry_response():
    return make_response({
        "success": True,
        "code": "1000000",
        "deviceDataList": [
            {
                "deviceSn": "1234567890",
                "deviceType": "INVERTER",
                "collectionTime": int(time.time()),
                "dataList": [
                    {
                        "key": "GridVoltageL1",
                        "value": "230.00",
                    },
                ],
            },
        ],
    })


def set_valid_token(client):
    client._access_token = "existing-token"
    client._token_expires_at = time.monotonic() + 3600


def test_authenticate(client):
    client.session.post.return_value = token_response()

    client.authenticate()

    assert client._access_token == "test-access-token"
    assert client._token_expires_at > time.monotonic()


def test_password_is_hashed(client):
    client.session.post.return_value = token_response()

    client.authenticate()

    payload = client.session.post.call_args.kwargs["json"]

    expected_hash = hashlib.sha256(
        b"test-password"
    ).hexdigest()

    assert payload["password"] == expected_hash
    assert payload["password"] != "test-password"


def test_authentication_endpoint(client):
    client.session.post.return_value = token_response()

    client.authenticate()

    kwargs = client.session.post.call_args.kwargs

    assert kwargs["url"] == (
        "https://example.com/v1.0/account/token"
    )
    assert kwargs["params"] == {
        "appId": "test-app-id"
    }


def test_missing_access_token(client):
    client.session.post.return_value = make_response({
        "success": True,
        "expiresIn": 3600,
    })

    with pytest.raises(DeyeAPIError):
        client.authenticate()


@pytest.mark.parametrize(
    "expires_in",
    [None, "invalid", 0, -100],
)
def test_invalid_token_expiration(client, expires_in):
    client.session.post.return_value = make_response({
        "success": True,
        "accessToken": "test-token",
        "expiresIn": expires_in,
    })

    with pytest.raises(DeyeAPIError):
        client.authenticate()


def test_get_latest_data(client):
    client.session.post.side_effect = [
        token_response(),
        telemetry_response(),
    ]

    data = client.get_latest_data()

    assert data["deviceSn"] == "1234567890"
    assert "collectionTime" in data
    assert "dataList" in data
    assert client.session.post.call_count == 2


def test_valid_token_is_reused(client):
    set_valid_token(client)

    client.session.post.return_value = telemetry_response()

    client.get_latest_data()
    client.get_latest_data()

    assert client.session.post.call_count == 2

    for call in client.session.post.call_args_list:
        assert call.kwargs["headers"]["Authorization"] == (
            "Bearer existing-token"
        )


def test_expiring_token_is_renewed(client):
    client._access_token = "old-token"
    client._token_expires_at = time.monotonic() + 100

    client.session.post.side_effect = [
        token_response(),
        telemetry_response(),
    ]

    client.get_latest_data()

    assert client._access_token == "test-access-token"
    assert client.session.post.call_count == 2


def test_http_401_triggers_reauthentication(client):
    set_valid_token(client)

    client.session.post.side_effect = [
        make_response({}, status_code=401),
        token_response(),
        telemetry_response(),
    ]

    data = client.get_latest_data()

    assert data["deviceSn"] == "1234567890"
    assert client._access_token == "test-access-token"
    assert client.session.post.call_count == 3


def test_repeated_http_401_raises_error(client):
    set_valid_token(client)

    client.session.post.side_effect = [
        make_response({}, status_code=401),
        token_response(),
        make_response({}, status_code=401),
    ]

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()

    assert client.session.post.call_count == 3


@pytest.mark.parametrize("status_code", [403, 429, 500, 503])
def test_http_errors(client, status_code):
    set_valid_token(client)

    client.session.post.return_value = make_response(
        {},
        status_code=status_code,
    )

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_api_error(client):
    set_valid_token(client)

    client.session.post.return_value = make_response({
        "success": False,
        "code": "ERROR",
        "msg": "API error",
    })

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


@pytest.mark.parametrize(
    "exception",
    [
        requests.Timeout,
        requests.ConnectionError,
    ],
)
def test_network_error(client, exception):
    set_valid_token(client)

    client.session.post.side_effect = exception

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_invalid_json(client):
    set_valid_token(client)

    response = make_response({})
    response.json.side_effect = ValueError("Invalid JSON")

    client.session.post.return_value = response

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_invalid_response_format(client):
    set_valid_token(client)

    client.session.post.return_value = make_response([])

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_inverter_not_found(client):
    set_valid_token(client)

    client.session.post.return_value = make_response({
        "success": True,
        "deviceDataList": [
            {"deviceSn": "another-inverter"},
        ],
    })

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_invalid_device_list(client):
    set_valid_token(client)

    client.session.post.return_value = make_response({
        "success": True,
        "deviceDataList": None,
    })

    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_close_session(client):
    client.close()

    client.session.close.assert_called_once()


@pytest.mark.parametrize("status", [302, 307, 308])
def test_redirect_is_rejected(client, status):
    client.session.post.return_value = make_response({}, status)
    with pytest.raises(DeyeAPIError):
        client.authenticate()
    kwargs = client.session.post.call_args.kwargs
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"] == 15


@pytest.mark.parametrize("devices", [[None], [{"deviceSn": "1234567890"}] * 2])
def test_unexpected_device_rows(client, devices):
    set_valid_token(client)
    client.session.post.return_value = make_response({
        "success": True, "deviceDataList": devices,
    })
    with pytest.raises(DeyeAPIError):
        client.get_latest_data()


def test_no_secrets_from_network_or_remote_api_error(client, config):
    set_valid_token(client)
    client.session.post.side_effect = [
        requests.ConnectionError(config.deye_app_secret),
        make_response({"success": False, "code": config.deye_app_secret}),
    ]
    for _ in range(2):
        with pytest.raises(DeyeAPIError) as error:
            client.get_latest_data()
        assert config.deye_app_secret not in str(error.value)


def test_retryable_http_errors_back_off(client, monkeypatch):
    clock = Mock(return_value=10_000)
    monkeypatch.setattr(time, "monotonic", clock)
    set_valid_token(client)
    client.session.post.side_effect = [
        make_response({}, 429), make_response({}, 503), telemetry_response(),
    ]
    for delay in (60, 120):
        with pytest.raises(DeyeAPIError):
            client.get_latest_data()
        clock.return_value += delay - 1
        with pytest.raises(DeyeAPIError, match="deferred"):
            client.get_latest_data()
        clock.return_value += 1
    assert client.get_latest_data()["deviceSn"] == "1234567890"
    assert client.session.post.call_count == 3


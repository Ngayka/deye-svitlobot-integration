import hashlib
import time

import requests

from app.config import Config


class DeyeAPIError(Exception):
    """Deye Cloud API error."""


class DeyeClient:

    def __init__(self, config: Config) -> None:
        self.config = config
        self.session = requests.Session()

        self._access_token: str | None = None
        self._token_expires_at: float = 0

    def authenticate(self) -> None:
        """Authenticate and obtain an access token."""

        password_hash = hashlib.sha256(
            self.config.deye_password.encode("utf-8")
        ).hexdigest()

        url = f"{self.config.deye_base_url}/account/token"

        payload = {
            "appSecret": self.config.deye_app_secret,
            "email": self.config.deye_email,
            "password": password_hash,
        }

        data = self._request(
            url=url,
            payload=payload,
            params={"appId": self.config.deye_app_id},
        )

        token = data.get("accessToken")

        if not token:
            raise DeyeAPIError(
                "Access token is missing in API response"
            )

        try:
            expires_in = int(data["expiresIn"])
        except (KeyError, ValueError, TypeError):
            raise DeyeAPIError(
                "Invalid token expiration value"
            ) from None

        if expires_in <= 0:
            raise DeyeAPIError("Token lifetime must be positive")

        self._access_token = token
        self._token_expires_at = (
            time.monotonic() + expires_in
        )

    def _ensure_token(self) -> None:
        """Authenticate if token is missing or expiring."""

        if (
            not self._access_token
            or time.monotonic() >= self._token_expires_at - 300
        ):
            self.authenticate()

    def _request(
        self,
        url: str,
        payload: dict,
        params: dict | None = None,
        authenticated: bool = False,
    ) -> dict:
        """Execute a POST request to Deye Cloud."""

        attempts = 2 if authenticated else 1

        for attempt in range(attempts):

            headers = {"Accept": "application/json"}

            if authenticated:
                self._ensure_token()

                headers["Authorization"] = (
                    f"Bearer {self._access_token}"
                )

            try:
                response = self.session.post(
                    url=url,
                    json=payload,
                    params=params,
                    headers=headers,
                    timeout=self.config.request_timeout,
                )

            except requests.RequestException:
                raise DeyeAPIError(
                    "Deye Cloud connection failed"
                ) from None

            if (
                response.status_code == 401
                and authenticated
                and attempt == 0
            ):
                self._access_token = None
                continue

            if not response.ok:
                raise DeyeAPIError(
                    f"Deye HTTP error: {response.status_code}"
                )

            try:
                data = response.json()
            except ValueError:
                raise DeyeAPIError(
                    "Invalid JSON response from Deye"
                ) from None

            if not isinstance(data, dict):
                raise DeyeAPIError(
                    "Unexpected Deye response format"
                )

            if data.get("success") is not True:
                raise DeyeAPIError(
                    f"Deye API error: code={data.get('code')}"
                )

            return data

        raise DeyeAPIError("Deye authentication failed")

    def get_latest_data(self) -> dict:
        """Retrieve the latest inverter telemetry."""

        url = f"{self.config.deye_base_url}/device/latest"

        payload = {
            "deviceList": [self.config.deye_inverter_sn],
            "deviceType": "INVERTER",
        }

        data = self._request(
            url=url,
            payload=payload,
            authenticated=True,
        )

        devices = data.get("deviceDataList", [])

        if not isinstance(devices, list):
            raise DeyeAPIError("Invalid device list")

        for device in devices:
            if device.get("deviceSn") == self.config.deye_inverter_sn:
                return device

        raise DeyeAPIError(
            "Requested inverter not found in API response"
        )

    def close(self) -> None:
        self.session.close()
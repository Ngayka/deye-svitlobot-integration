import logging

import requests

from app.config import Config


logger = logging.getLogger(__name__)


class SvitlobotAPIError(Exception):
    """Svitlobot API error."""

    def __init__(self, message: str, *, retry_after: int = 0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class SvitlobotClient:

    def __init__(self, config: Config) -> None:
        self.config = config
        self.session = requests.Session()

        self.session.headers.update({
            "User-Agent": "Deye-Svitlobot/1.0"
        })

    def _request(
        self,
        endpoint: str,
        params: dict | None = None,
    ) -> requests.Response:
        """Execute a GET request to Svitlobot API."""

        url = f"{self.config.svitlobot_base_url}/{endpoint}"

        request_params = {
            "channel_key": self.config.svitlobot_channel_key
        }

        if params:
            request_params.update(params)

        try:
            response = self.session.get(
                url=url,
                params=request_params,
                timeout=self.config.request_timeout,
                allow_redirects=False,
            )

        except requests.RequestException:
            raise SvitlobotAPIError(
                "Svitlobot connection failed"
            ) from None

        if response.status_code == 429:
            try:
                retry_after = int(response.headers.get("Retry-After", "60"))
            except (ValueError, TypeError):
                retry_after = 60
            raise SvitlobotAPIError(
                "Svitlobot API rate limit exceeded",
                retry_after=max(60, min(retry_after, 86400)),
            )

        if response.status_code == 202 and endpoint != "status":
            raise SvitlobotAPIError("Svitlobot accepted signal for later processing")

        if response.status_code != 200:
            raise SvitlobotAPIError(
                f"Svitlobot HTTP error: {response.status_code}"
            )

        return response

    def get_status(self) -> dict:
        """Retrieve the current channel status."""

        response = self._request(
            endpoint="status",
            params={
                "json": "true",
                "short": 1,
            },
        )

        try:
            data = response.json()

        except ValueError:
            raise SvitlobotAPIError(
                "Invalid JSON response from Svitlobot"
            ) from None

        if not isinstance(data, dict):
            raise SvitlobotAPIError(
                "Unexpected Svitlobot response format"
            )

        status = data.get("status")

        if not isinstance(status, dict):
            raise SvitlobotAPIError(
                "Channel status is missing"
            )

        status_id = status.get("id")
        if type(status_id) is not int or status_id not in (0, 1, 2, 3, 4):
            raise SvitlobotAPIError(
                "Unknown channel status"
            )
        logger.info(
            "Svitlobot channel status received | id=%s",
            status_id,
        )
        return data

    def ping(self) -> bool:
        """Notify Svitlobot that grid power is available."""

        if self.config.dry_run:
            logger.info("[DRY RUN] channelPing")
            return False

        self._request(endpoint="channelPing")

        logger.info("Svitlobot ping sent: GRID ON")

        return True

    def ping_off(self) -> bool:
        """Notify Svitlobot about a confirmed grid outage."""

        if self.config.dry_run:
            logger.info("[DRY RUN] channelPingOff")
            return False

        self._request(endpoint="channelPingOff")

        logger.info("Svitlobot ping sent: GRID OFF")

        return True

    def close(self) -> None:
        """Close HTTP session."""

        self.session.close()

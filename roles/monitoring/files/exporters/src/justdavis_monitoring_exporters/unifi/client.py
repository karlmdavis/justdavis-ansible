"""HTTP client for the UniFi Network application on a UniFi OS console (unofficial classic API,
verified 2026-12-07 against UniFi OS 6.0.19 / Network 11.1.61).

Flow: `POST /api/auth/login` with a JSON body of `username` and `password` sets the `TOKEN` session
cookie; the lists are then plain GETs under `/proxy/network/api/s/<site>/`. A request without a valid
session answers 401, which triggers one fresh login and one retry. Reads need no CSRF token.

The console throttles logins: about five in quick succession were answered with 429 for several minutes
(seen 2026-12-06). So the session cookie is kept for as long as it works, a login is only ever a
reaction to a 401, and a failed login raises instead of being retried, which leaves the pacing to the
scrape loop's backoff. The account should be a local, view-only one: this module only reads.
"""

import logging

from justdavis_monitoring_exporters.common.errors import ExporterError, HttpStatusError, LoginError
from justdavis_monitoring_exporters.common.http import HttpClient

log = logging.getLogger(__name__)

_LOGIN_PATH = "/api/auth/login"
_API_PREFIX = "/proxy/network/api/s"


class LoginThrottled(LoginError):
    """The console refused the login attempt for having seen too many (HTTP 429)."""


class FetchError(ExporterError):
    """A list could not be fetched for a reason other than authentication."""


class UnifiClient:
    def __init__(self, http: HttpClient, *, username: str, password: str, site: str = "default") -> None:
        self._http = http
        self._username = username
        self._password = password
        self._site = site

    def __repr__(self) -> str:
        return f"{type(self).__name__}(http={self._http!r}, site={self._site!r})"

    def fetch_devices(self) -> bytes:
        return self._get("stat/device")

    def fetch_clients(self) -> bytes:
        return self._get("stat/sta")

    def _get(self, resource: str) -> bytes:
        path = f"{_API_PREFIX}/{self._site}/{resource}"
        try:
            return self._http.get(path).body
        except HttpStatusError as exc:
            if exc.status != 401:
                raise FetchError(f"HTTP {exc.status} from {resource}") from None
        self._login()
        try:
            return self._http.get(path).body
        except HttpStatusError as exc:
            if exc.status in (401, 403):
                raise LoginError(f"{resource} still refused after a successful-looking login") from None
            raise FetchError(f"HTTP {exc.status} from {resource}") from None

    def _login(self) -> None:
        try:
            self._http.post_json(
                _LOGIN_PATH, payload={"username": self._username, "password": self._password}
            )
        except HttpStatusError as exc:
            if exc.status == 429:
                raise LoginThrottled("the console is throttling logins") from None
            if exc.status in (400, 401, 403):
                raise LoginError("the console rejected the credentials") from None
            raise LoginError(f"HTTP {exc.status} from the login request") from None
        log.info("logged in to the UniFi console")

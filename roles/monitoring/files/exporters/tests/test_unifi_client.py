"""Tests for the UniFi client: the session is reused, a 401 costs one login, and failures are typed."""

import pytest

from justdavis_monitoring_exporters.common.errors import HttpStatusError, LoginError
from justdavis_monitoring_exporters.common.http import HttpResponse
from justdavis_monitoring_exporters.unifi.client import FetchError, LoginThrottled, UnifiClient
from tests.fakes import FailingHttpClient, FakeHttpClient, response

DEVICES = "/proxy/network/api/s/default/stat/device"
CLIENTS = "/proxy/network/api/s/default/stat/sta"
LOGIN = "/api/auth/login"
PASSWORD = "pw-0123456789"


class StatusHttpClient(FakeHttpClient):
    """A scripted client that, like the real one, raises `HttpStatusError` for a 4xx/5xx response."""

    def _next(self, method: str, path: str) -> HttpResponse:
        result = super()._next(method, path)
        if result.status >= 400:
            raise HttpStatusError(result.status, path)
        return result


def client_with(http: FakeHttpClient) -> UnifiClient:
    return UnifiClient(http, username="monitor", password=PASSWORD)


def test_a_valid_session_needs_no_login() -> None:
    http = StatusHttpClient(
        {("GET", DEVICES): [response(200, b"d")], ("GET", CLIENTS): [response(200, b"c")]}
    )
    client = client_with(http)
    assert (client.fetch_devices(), client.fetch_clients()) == (b"d", b"c")
    assert [(c.method, c.path) for c in http.calls] == [("GET", DEVICES), ("GET", CLIENTS)]


def test_a_401_logs_in_once_with_a_json_body_and_retries() -> None:
    http = StatusHttpClient(
        {("GET", DEVICES): [response(401), response(200, b"d")], ("POST", LOGIN): [response(200, b"{}")]}
    )
    assert client_with(http).fetch_devices() == b"d"
    assert [(c.method, c.path) for c in http.calls] == [("GET", DEVICES), ("POST", LOGIN), ("GET", DEVICES)]
    assert http.calls[1].payload == {"username": "monitor", "password": PASSWORD}
    assert http.calls[1].data is None


@pytest.mark.parametrize(
    ("status", "expected"), [(429, LoginThrottled), (401, LoginError), (403, LoginError), (500, LoginError)]
)
def test_a_refused_login_is_not_retried(status: int, expected: type[Exception]) -> None:
    http = StatusHttpClient({("GET", DEVICES): [response(401)], ("POST", LOGIN): [response(status)]})
    with pytest.raises(expected) as raised:
        client_with(http).fetch_devices()
    assert [c.path for c in http.calls] == [DEVICES, LOGIN]
    assert PASSWORD not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_still_unauthorised_after_login_is_a_login_error() -> None:
    http = StatusHttpClient({("GET", CLIENTS): [response(401)], ("POST", LOGIN): [response(200, b"{}")]})
    with pytest.raises(LoginError):
        client_with(http).fetch_clients()


@pytest.mark.parametrize("statuses", [[500], [401, 502]])
def test_other_statuses_are_fetch_errors(statuses: list[int]) -> None:
    http = StatusHttpClient(
        {("GET", DEVICES): [response(s) for s in statuses], ("POST", LOGIN): [response(200, b"{}")]}
    )
    with pytest.raises(FetchError):
        client_with(http).fetch_devices()


def test_a_connection_failure_propagates_as_it_is() -> None:
    http = FailingHttpClient({}, error=ConnectionError("unreachable"))
    http.arm()
    with pytest.raises(ConnectionError):
        client_with(http).fetch_devices()


def test_repr_omits_the_credentials() -> None:
    assert PASSWORD not in repr(client_with(FakeHttpClient({})))

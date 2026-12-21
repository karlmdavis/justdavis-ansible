"""A small, hardened HTTP client used to talk to the router, the gateway and the Hue bridge.

All requests carry a timeout and never follow redirects (a device client that meets one treats it as a
"session expired" signal and never fetches its `Location`). Bodies are streamed with a size cap so a
hung or misbehaving device cannot block the scrape thread forever or exhaust memory, and 4xx/5xx
statuses raise `HttpStatusError` so an outage is reported as such rather than as a parse failure. The
`HttpClient` protocol lets tests drive the device clients with scripted responses.
"""

import ssl
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Protocol, cast
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter

from justdavis_monitoring_exporters.common.errors import HttpStatusError, ResponseTooLarge

_CHUNK = 65536
DEFAULT_TIMEOUT: tuple[float, float] = (5.0, 15.0)
DEFAULT_MAX_BODY_BYTES = 2 * 1024 * 1024


class CaseInsensitiveHeaders(Mapping[str, str]):
    def __init__(self, headers: Mapping[str, str]) -> None:
        self._items = {key.lower(): value for key, value in headers.items()}

    def __getitem__(self, key: str) -> str:
        return self._items[key.lower()]

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __repr__(self) -> str:
        return f"CaseInsensitiveHeaders({self._items!r})"


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: CaseInsensitiveHeaders
    body: bytes


class HttpClient(Protocol):
    """The contract the device clients rely on: a returned response always has a status below 400
    (4xx/5xx raise `HttpStatusError`), redirects are never followed (3xx responses are returned as
    they are), and bodies are complete but capped (`ResponseTooLarge` otherwise)."""

    def get(self, path: str) -> HttpResponse: ...

    def post(self, path: str, *, data: Mapping[str, str]) -> HttpResponse: ...

    def post_json(self, path: str, *, payload: Mapping[str, object]) -> HttpResponse: ...

    def close_connections(self) -> None:
        """Drop any kept-alive connections; the next request opens a fresh one. Cookies survive."""
        ...


class _RawResponse(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    def iter_content(self, chunk_size: int) -> Iterator[bytes]: ...

    def close(self) -> None: ...


class _Session(Protocol):
    def request(self, method: str, url: str, **kwargs: object) -> _RawResponse: ...

    def close(self) -> None: ...


class RequestsHttpClient:
    def __init__(
        self,
        base_url: str,
        *,
        session: _Session | requests.Session | None = None,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        verify: bool | str = True,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._session = cast(_Session, session if session is not None else requests.Session())
        self._timeout = timeout
        self._max_body_bytes = max_body_bytes
        self._verify = verify

    def get(self, path: str) -> HttpResponse:
        return self._request("GET", path)

    def post(self, path: str, *, data: Mapping[str, str]) -> HttpResponse:
        return self._request("POST", path, data=data)

    def post_json(self, path: str, *, payload: Mapping[str, object]) -> HttpResponse:
        return self._request("POST", path, json=dict(payload))

    def close_connections(self) -> None:
        # requests' Session.close() empties the adapters' connection pools and nothing else: the
        # session, its cookie jar, and the mounted adapters stay usable.
        self._session.close()

    def _request(self, method: str, path: str, **kwargs: object) -> HttpResponse:
        url = urljoin(self._base_url + "/", path.lstrip("/"))
        raw = self._session.request(
            method,
            url,
            timeout=self._timeout,
            allow_redirects=False,
            stream=True,
            verify=self._verify,
            **kwargs,
        )
        try:
            body = self._read_capped(raw)
        finally:
            raw.close()
        if raw.status_code >= 400:
            raise HttpStatusError(raw.status_code, path)
        return HttpResponse(status=raw.status_code, headers=CaseInsensitiveHeaders(raw.headers), body=body)

    def _read_capped(self, raw: _RawResponse) -> bytes:
        chunks: list[bytes] = []
        size = 0
        for chunk in raw.iter_content(_CHUNK):
            size += len(chunk)
            if size > self._max_body_bytes:
                raise ResponseTooLarge(f"response exceeded {self._max_body_bytes} bytes")
            chunks.append(chunk)
        return b"".join(chunks)


class FingerprintAdapter(HTTPAdapter):
    """HTTPS adapter that pins the server certificate by SHA-256 fingerprint.

    Used for the gateway, whose certificate (Comcast's, for `myrouter.io`) does not name its address:
    hostname verification cannot pass, and the same certificate and key ship on every gateway of the
    model, so pinning the exact certificate is as good as it gets.
    """

    def __init__(self, fingerprint: str) -> None:
        # Must be set before super().__init__(), which calls init_poolmanager().
        self.fingerprint = fingerprint
        super().__init__()

    def init_poolmanager(self, *args: object, **kwargs: object) -> None:
        kwargs["assert_fingerprint"] = self.fingerprint
        super().init_poolmanager(*args, **kwargs)  # type: ignore[arg-type]


class PrivateCaAdapter(HTTPAdapter):
    """HTTPS adapter for a device whose certificate chains to a private CA and names the device in its
    common name only, with no subjectAltName (the Hue bridge: Signify's `root-bridge` CA, CN = bridge
    id, verified 2026-10-31). The chain is verified against `ca_file` and the name against
    `server_name`. Both Python's `check_hostname` and urllib3's default matching refuse a certificate
    without SAN entries, so the context is told to fall back to the common name, which urllib3 honours
    (`hostname_checks_common_name`).
    """

    def __init__(self, ca_file: str, server_name: str) -> None:
        # Must be set before super().__init__(), which calls init_poolmanager().
        self.ca_file = ca_file
        self.server_name = server_name
        super().__init__()

    def init_poolmanager(self, *args: object, **kwargs: object) -> None:
        context = ssl.create_default_context(cafile=self.ca_file)
        # urllib3 does the name check itself (against `assert_hostname`), and only it can be told to
        # accept the common name; Python's own check must be off for that to run.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_REQUIRED
        context.hostname_checks_common_name = True
        kwargs["ssl_context"] = context
        kwargs["assert_hostname"] = self.server_name
        super().init_poolmanager(*args, **kwargs)  # type: ignore[arg-type]


def lan_session() -> requests.Session:
    """A `requests.Session` for a device on the LAN: never consults HTTP_PROXY, HTTPS_PROXY, and friends,
    which would send the device's traffic (and credentials) off the LAN through a proxy's own pool."""
    session = requests.Session()
    session.trust_env = False
    return session


def pinned_session(fingerprint_sha256: str) -> requests.Session:
    """A LAN session whose HTTPS connections must present the pinned certificate."""
    session = lan_session()
    session.mount("https://", FingerprintAdapter(fingerprint_sha256))
    return session


def private_ca_session(ca_file: str, server_name: str) -> requests.Session:
    """A LAN session whose HTTPS peer must present a certificate that chains to `ca_file` and is named
    `server_name` (pass the same `ca_file` as the client's `verify`, so requests does not load the
    public roots into the context as well)."""
    session = lan_session()
    session.mount("https://", PrivateCaAdapter(ca_file, server_name))
    return session

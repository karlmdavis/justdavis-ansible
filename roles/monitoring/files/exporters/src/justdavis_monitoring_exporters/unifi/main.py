"""Entry point: `unifi-exporter`."""

import logging
import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import requests
from prometheus_client import CollectorRegistry, Counter

from justdavis_monitoring_exporters.common.device_addresses import DEVICE_ADDRESSES_DIR, SourceStore
from justdavis_monitoring_exporters.common.errors import LoginError
from justdavis_monitoring_exporters.common.http import RequestsHttpClient, pinned_session
from justdavis_monitoring_exporters.common.loop import start_scrape_thread
from justdavis_monitoring_exporters.common.metrics import ErrorStage, count_error, error_counter
from justdavis_monitoring_exporters.common.server import (
    configure_logging,
    load_settings,
    run_until_stopped,
    serve,
)
from justdavis_monitoring_exporters.common.settings import (
    SettingsError,
    TrackedClient,
    env_host,
    env_int,
    env_port,
    env_str,
    parse_fingerprint,
    parse_tracked_clients,
)
from justdavis_monitoring_exporters.common.snapshot import ScrapeStatus, SnapshotHolder
from justdavis_monitoring_exporters.unifi.client import UnifiClient
from justdavis_monitoring_exporters.unifi.collector import UnifiCollector
from justdavis_monitoring_exporters.unifi.models import UnifiSnapshot
from justdavis_monitoring_exporters.unifi.parser import parse_clients, parse_devices
from justdavis_monitoring_exporters.unifi.sightings import router_sightings

log = logging.getLogger(__name__)

# A refused or throttled login is retried no sooner than this; the console's own login throttle lasts
# several minutes (see unifi/client.py).
_BACKOFF_CAP_SECONDS = 600
# The start of urllib3's message when the pinned certificate is not the one presented.
_FINGERPRINT_MISMATCH = "Fingerprints did not match"


@dataclass(frozen=True, slots=True)
class UnifiDevice:
    """A console that can be polled: address, credentials, and the certificate fingerprint to pin. The
    console's certificate is self-signed, so it is only ever spoken to with that certificate pinned; a
    console without a fingerprint cannot exist as this type (see `UnpinnedUnifi`)."""

    host: str
    username: str
    password: str = field(repr=False)
    tls_fingerprint_sha256: str

    @property
    def base_url(self) -> str:
        return f"https://{self.host}"


@dataclass(frozen=True, slots=True)
class UnpinnedUnifi:
    """A console address without a certificate fingerprint: known, but not to be spoken to (that would
    mean handing the password to an unauthenticated TLS peer), so the exporter idles with unifi_up 0
    until a redeploy records one."""

    host: str


@dataclass(frozen=True, slots=True)
class UnifiSettings:
    # None is the "not configured" state: serve unifi_up 0 and idle.
    device: UnifiDevice | UnpinnedUnifi | None
    port: int
    listen_addr: str
    interval_seconds: int
    tracked_clients: tuple[TrackedClient, ...]
    # Where the exporter writes its device address observations (device-addresses/router.json).
    shared_dir: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "UnifiSettings":
        host = env_host(env, "MONITORING_UNIFI_HOST")
        device: UnifiDevice | UnpinnedUnifi | None = None
        if host is not None:
            username = env.get("UNIFI_USERNAME", "")
            password = env.get("UNIFI_PASSWORD", "")
            if not (username and password):
                raise SettingsError(
                    "UNIFI_USERNAME/UNIFI_PASSWORD: required when MONITORING_UNIFI_HOST is set"
                )
            fingerprint = parse_fingerprint(
                env.get("MONITORING_UNIFI_TLS_FINGERPRINT_SHA256", ""),
                "MONITORING_UNIFI_TLS_FINGERPRINT_SHA256",
            )
            if fingerprint is None:
                device = UnpinnedUnifi(host=host)
            else:
                device = UnifiDevice(
                    host=host, username=username, password=password, tls_fingerprint_sha256=fingerprint
                )
        return cls(
            device=device,
            port=env_port(env, "MONITORING_UNIFI_PORT", 9801),
            listen_addr=env_str(env, "MONITORING_LISTEN_ADDR", "0.0.0.0"),
            interval_seconds=env_int(env, "MONITORING_UNIFI_INTERVAL", 30, minimum=1),
            tracked_clients=parse_tracked_clients(env.get("MONITORING_TRACKED_CLIENTS", "")),
            shared_dir=Path(env_str(env, "MONITORING_SHARED_DIR", "/shared")),
        )


def build_registry(tracked: tuple[TrackedClient, ...]) -> tuple[CollectorRegistry, UnifiCollector, Counter]:
    """The registry served over HTTP, with the collector and the per-stage error counter on it."""
    registry = CollectorRegistry()
    statuses: SnapshotHolder[ScrapeStatus] = SnapshotHolder()
    statuses.set(ScrapeStatus.initial())
    collector = UnifiCollector(statuses, tracked)
    registry.register(collector)
    errors = error_counter("unifi", ("login", "fetch", "tls", "parse", "write"), registry)
    return registry, collector, errors


class UnifiScraper:
    """One poll: fetch both lists, parse, publish the snapshot, and record the application's device
    sightings in the address inventory (the probe target files are rendered from that inventory by the
    LAN discovery exporter)."""

    def __init__(
        self,
        settings: UnifiSettings,
        device: UnifiDevice,
        client: UnifiClient,
        collector: UnifiCollector,
        errors: Counter,
    ) -> None:
        self._gateway_lan_address = device.host
        self._client = client
        self._collector = collector
        self._errors = errors
        self._router_store = SourceStore(settings.shared_dir / DEVICE_ADDRESSES_DIR, "router")

    def __call__(self) -> None:
        try:
            devices_body = self._client.fetch_devices()
            clients_body = self._client.fetch_clients()
        except LoginError:
            self._fail("login")
            raise
        except requests.exceptions.SSLError as exc:
            self._fail("tls" if _FINGERPRINT_MISMATCH in str(exc) else "fetch")
            raise
        except Exception:
            self._fail("fetch")
            raise
        try:
            snapshot = UnifiSnapshot(devices=parse_devices(devices_body), clients=parse_clients(clients_body))
            self._collector.publish(snapshot)
        except Exception:
            self._fail("parse")
            raise
        log.debug("parsed %d devices, %d clients", len(snapshot.devices), len(snapshot.clients))
        self._record_sightings(snapshot)

    def _record_sightings(self, snapshot: UnifiSnapshot) -> None:
        """A write failure is reported through `unifi_address_source_ok` and the `write` stage, and does
        not fail the poll."""
        now = time.time()
        try:
            self._router_store.record(
                router_sightings(snapshot, gateway_lan_address=self._gateway_lan_address, now=now), now=now
            )
        except OSError:
            count_error(self._errors, "write")
            self._collector.set_address_source_ok(False)
            log.error("could not write %s", self._router_store.path, exc_info=True)
            return
        self._collector.set_address_source_ok(True)

    def _fail(self, stage: ErrorStage) -> None:
        count_error(self._errors, stage)
        self._collector.clear()


def main() -> None:
    env = os.environ
    configure_logging(env)
    settings = load_settings(UnifiSettings.from_env, env)
    registry, collector, errors = build_registry(settings.tracked_clients)
    stop = threading.Event()
    shutdown = serve(registry, addr=settings.listen_addr, port=settings.port)
    thread: threading.Thread | None = None
    device = settings.device
    if device is None:
        log.warning("MONITORING_UNIFI_HOST is not set; serving unifi_up 0 and idling")
    elif isinstance(device, UnpinnedUnifi):
        log.error(
            "no TLS fingerprint is recorded for the UniFi console at %s; serving unifi_up 0 and idling "
            "(re-run the monitoring role once the console is reachable)",
            device.host,
        )
    else:
        client = UnifiClient(
            RequestsHttpClient(
                device.base_url, session=pinned_session(device.tls_fingerprint_sha256), verify=False
            ),
            username=device.username,
            password=device.password,
        )
        scraper = UnifiScraper(settings, device, client, collector, errors)
        thread = start_scrape_thread(
            "unifi-scrape",
            scraper,
            interval_seconds=settings.interval_seconds,
            backoff_cap_seconds=_BACKOFF_CAP_SECONDS,
            stop=stop,
            status=collector.statuses,
        )
    run_until_stopped(scrape_thread=thread, stop=stop, shutdown_server=shutdown)

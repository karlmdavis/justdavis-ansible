"""Tests for the UniFi scraper glue: snapshot publication, error attribution, and the inventory feed."""

import time
from pathlib import Path

import pytest
import requests
from prometheus_client import CollectorRegistry

from justdavis_monitoring_exporters.common.device_addresses import DEVICE_ADDRESSES_DIR, AddressInventory
from justdavis_monitoring_exporters.common.errors import HttpStatusError, LoginError, ParseError
from justdavis_monitoring_exporters.common.http import HttpResponse
from justdavis_monitoring_exporters.common.settings import Mac
from justdavis_monitoring_exporters.unifi.client import UnifiClient
from justdavis_monitoring_exporters.unifi.main import UnifiDevice, UnifiScraper, UnifiSettings, build_registry
from tests.fakes import FailingHttpClient, FakeHttpClient, response
from tests.helpers import FIXTURES, tracked

DEVICES_PATH = "/proxy/network/api/s/default/stat/device"
CLIENTS_PATH = "/proxy/network/api/s/default/stat/sta"
DEVICES = (FIXTURES / "unifi_stat_device.json").read_bytes()
CLIENTS = (FIXTURES / "unifi_stat_sta.json").read_bytes()
TRACKED = (tracked("02:00:00:00:00:10", "Speaker A", "homepod"),)
DEVICE = UnifiDevice(host="192.0.2.1", username="monitor", password="pw", tls_fingerprint_sha256="ab" * 32)
AP = {"mac": "02:00:00:00:00:02", "name": "Living Room"}


class StatusHttpClient(FakeHttpClient):
    def _next(self, method: str, path: str) -> HttpResponse:
        result = super()._next(method, path)
        if result.status >= 400:
            raise HttpStatusError(result.status, path)
        return result


def script(devices: bytes = DEVICES, clients: bytes = CLIENTS) -> dict[tuple[str, str], list[HttpResponse]]:
    return {("GET", DEVICES_PATH): [response(200, devices)], ("GET", CLIENTS_PATH): [response(200, clients)]}


def make(tmp_path: Path, http: FakeHttpClient) -> tuple[UnifiScraper, CollectorRegistry]:
    settings = UnifiSettings(
        device=DEVICE,
        port=9801,
        listen_addr="127.0.0.1",
        interval_seconds=30,
        tracked_clients=TRACKED,
        shared_dir=tmp_path,
    )
    registry, collector, errors = build_registry(TRACKED)
    client = UnifiClient(http, username=DEVICE.username, password=DEVICE.password)
    return UnifiScraper(settings, DEVICE, client, collector, errors), registry


def test_successful_poll_publishes_snapshot_and_records_sightings(tmp_path: Path) -> None:
    scraper, registry = make(tmp_path, FakeHttpClient(script()))
    scraper()
    assert registry.get_sample_value("unifi_device_uplink_signal_dbm", AP) == -62.0
    inventory = AddressInventory.load(tmp_path / DEVICE_ADDRESSES_DIR)
    seen = inventory.latest(Mac("02:00:00:00:00:10"), now=time.time(), max_age=60)
    assert seen is not None and (seen.source, seen.address) == ("router", "192.0.2.110")
    assert inventory.role(Mac("02:00:00:00:00:01")) == "router"
    assert inventory.role(Mac("02:00:00:00:00:02")) == "access_point"
    router = inventory.latest(Mac("02:00:00:00:00:01"), now=time.time(), max_age=60)
    assert router is not None and router.address == "192.0.2.1"
    assert registry.get_sample_value("unifi_address_source_ok") == 1.0


def test_login_failure_clears_snapshot_and_counts_login_stage(tmp_path: Path) -> None:
    http = StatusHttpClient(script())
    scraper, registry = make(tmp_path, http)
    scraper()
    http.script[("GET", DEVICES_PATH)] = [response(401)]
    http.script[("POST", "/api/auth/login")] = [response(429)]
    with pytest.raises(LoginError):
        scraper()
    assert registry.get_sample_value("unifi_device_online", AP) is None
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": "login"}) == 1.0


def test_parse_failure_clears_snapshot_and_counts_parse_stage(tmp_path: Path) -> None:
    scraper, registry = make(tmp_path, FakeHttpClient(script(devices=b"<html>not json</html>")))
    with pytest.raises(ParseError):
        scraper()
    assert registry.get_sample_value("unifi_device_online", AP) is None
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": "parse"}) == 1.0


def test_unreachable_console_clears_snapshot_and_counts_fetch_stage(tmp_path: Path) -> None:
    http = FailingHttpClient(script(), error=ConnectionError("console unreachable"))
    scraper, registry = make(tmp_path, http)
    scraper()
    http.arm()
    with pytest.raises(ConnectionError):
        scraper()
    assert registry.get_sample_value("unifi_device_online", AP) is None
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": "fetch"}) == 1.0
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": "login"}) == 0.0


@pytest.mark.parametrize(
    ("message", "stage"),
    [("Fingerprints did not match. Expected ...", "tls"), ("EOF occurred in violation", "fetch")],
)
def test_only_a_changed_certificate_counts_as_the_tls_stage(tmp_path: Path, message: str, stage: str) -> None:
    http = FailingHttpClient(script(), error=requests.exceptions.SSLError(message))
    scraper, registry = make(tmp_path, http)
    http.arm()
    with pytest.raises(requests.exceptions.SSLError):
        scraper()
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": stage}) == 1.0


def test_inventory_write_failure_is_reported_without_failing_the_poll(tmp_path: Path) -> None:
    scraper, registry = make(tmp_path / "missing", FakeHttpClient(script()))
    scraper()
    assert registry.get_sample_value("unifi_device_online", AP) == 1.0
    assert registry.get_sample_value("unifi_address_source_ok") == 0.0
    assert registry.get_sample_value("unifi_scrape_errors_total", {"stage": "write"}) == 1.0
    (tmp_path / "missing").mkdir()
    scraper()
    assert registry.get_sample_value("unifi_address_source_ok") == 1.0

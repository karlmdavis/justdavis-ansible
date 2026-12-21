"""Tests for the UniFi collector: device uplinks, and tracked clients under the role's own names."""

from dataclasses import replace

from prometheus_client import CollectorRegistry

from justdavis_monitoring_exporters.common.snapshot import ScrapeStatus, SnapshotHolder
from justdavis_monitoring_exporters.unifi.collector import UnifiCollector
from justdavis_monitoring_exporters.unifi.models import UnifiSnapshot
from justdavis_monitoring_exporters.unifi.parser import parse_clients, parse_devices
from tests.helpers import FIXTURES, tracked

SNAPSHOT = UnifiSnapshot(
    devices=parse_devices((FIXTURES / "unifi_stat_device.json").read_bytes()),
    clients=parse_clients((FIXTURES / "unifi_stat_sta.json").read_bytes()),
)
TRACKED = (
    tracked("02:00:00:00:00:10", "Speaker A", "homepod", airplay_name="Speaker A’s Room"),  # noqa: RUF001
    tracked("02:00:00:00:00:11", "Speaker B", "homepod"),
    tracked("02:00:00:00:00:31", "Light Bridge", "other_infra"),
    tracked("02:00:00:00:00:99", "Speaker Gone", "homepod"),
)
ROUTER = {"mac": "02:00:00:00:00:01", "name": "Test Router"}
AP = {"mac": "02:00:00:00:00:02", "name": "Living Room"}


def registry_with(snapshot: UnifiSnapshot | None) -> tuple[CollectorRegistry, UnifiCollector]:
    statuses: SnapshotHolder[ScrapeStatus] = SnapshotHolder()
    statuses.set(ScrapeStatus.initial())
    collector = UnifiCollector(statuses, TRACKED)
    registry = CollectorRegistry()
    registry.register(collector)
    if snapshot is not None:
        collector.publish(snapshot)
    return registry, collector


def test_status_metrics_are_served_before_any_poll() -> None:
    registry, _ = registry_with(None)
    assert registry.get_sample_value("unifi_up") == 0.0
    assert registry.get_sample_value("unifi_device_online", ROUTER) is None
    assert registry.get_sample_value("unifi_address_source_ok") is None


def test_a_wireless_uplink_is_exported_with_its_band_and_peer() -> None:
    registry, _ = registry_with(SNAPSHOT)
    info = {
        **AP,
        "role": "access_point",
        "model": "UDMA69B",
        "uplink_type": "wireless",
        "uplink_band": "5 GHz",
        "uplink_name": "Test Router",
    }
    assert registry.get_sample_value("unifi_device_info", info) == 1.0
    assert registry.get_sample_value("unifi_device_online", AP) == 1.0
    assert registry.get_sample_value("unifi_device_uptime_seconds", AP) == 99654.0
    assert registry.get_sample_value("unifi_device_uplink_up", AP) == 1.0
    assert registry.get_sample_value("unifi_device_uplink_signal_dbm", AP) == -62.0
    assert registry.get_sample_value("unifi_device_uplink_channel", AP) == 48.0
    assert registry.get_sample_value("unifi_device_uplink_rx_link_bits_per_second", AP) == 576_400_000.0
    assert registry.get_sample_value("unifi_device_uplink_tx_link_bits_per_second", AP) == 432_400_000.0


def test_a_wired_uplink_has_no_radio_series() -> None:
    registry, _ = registry_with(SNAPSHOT)
    info = {
        **ROUTER,
        "role": "gateway",
        "model": "UDMA67A",
        "uplink_type": "wire",
        "uplink_band": "",
        "uplink_name": "",
    }
    assert registry.get_sample_value("unifi_device_info", info) == 1.0
    assert registry.get_sample_value("unifi_device_uplink_up", ROUTER) == 1.0
    assert registry.get_sample_value("unifi_device_uplink_signal_dbm", ROUTER) is None
    assert registry.get_sample_value("unifi_device_uplink_rx_link_bits_per_second", ROUTER) is None


def test_an_offline_device_stays_listed_with_no_uplink_or_uptime() -> None:
    gateway, access_point = SNAPSHOT.devices
    registry, _ = registry_with(replace(SNAPSHOT, devices=(gateway, replace(access_point, online=False))))
    assert registry.get_sample_value("unifi_device_online", AP) == 0.0
    info = {
        **AP,
        "role": "access_point",
        "model": "UDMA69B",
        "uplink_type": "",
        "uplink_band": "",
        "uplink_name": "",
    }
    assert registry.get_sample_value("unifi_device_info", info) == 1.0
    assert registry.get_sample_value("unifi_device_uptime_seconds", AP) is None
    assert registry.get_sample_value("unifi_device_uplink_up", AP) is None
    assert registry.get_sample_value("unifi_device_uplink_signal_dbm", AP) is None


def test_every_tracked_client_has_a_connected_series() -> None:
    registry, _ = registry_with(SNAPSHOT)

    def connected(mac: str, name: str, kind: str) -> float | None:
        return registry.get_sample_value(
            "unifi_tracked_client_connected", {"mac": mac, "name": name, "kind": kind}
        )

    assert connected("02:00:00:00:00:10", "Speaker A", "homepod") == 1.0
    assert connected("02:00:00:00:00:31", "Light Bridge", "other_infra") == 1.0
    assert connected("02:00:00:00:00:99", "Speaker Gone", "homepod") == 0.0


def test_tracked_client_info_names_the_access_point_and_band() -> None:
    registry, _ = registry_with(SNAPSHOT)
    labels = {"mac": "02:00:00:00:00:10", "name": "Speaker A", "kind": "homepod"}
    wireless = {**labels, "connection": "wireless", "ap_name": "Test Router", "band": "5 GHz"}
    assert (
        registry.get_sample_value(
            "unifi_tracked_client_info", {**wireless, "airplay_name": "Speaker A's Room"}
        )
        == 1.0
    )
    on_ap = {"mac": "02:00:00:00:00:11", "name": "Speaker B", "kind": "homepod", "connection": "wireless"}
    assert (
        registry.get_sample_value(
            "unifi_tracked_client_info",
            {**on_ap, "ap_name": "Living Room", "band": "2.4 GHz", "airplay_name": "Speaker B"},
        )
        == 1.0
    )
    wired = {
        "mac": "02:00:00:00:00:31",
        "name": "Light Bridge",
        "kind": "other_infra",
        "connection": "ethernet",
    }
    assert (
        registry.get_sample_value(
            "unifi_tracked_client_info", {**wired, "ap_name": "", "band": "", "airplay_name": "Light Bridge"}
        )
        == 1.0
    )
    families = {m.name: m for m in registry.collect()}
    assert len(families["unifi_tracked_client"].samples) == 3


def test_clear_drops_the_device_series_but_keeps_the_status() -> None:
    registry, collector = registry_with(SNAPSHOT)
    collector.set_address_source_ok(True)
    collector.clear()
    assert registry.get_sample_value("unifi_device_online", AP) is None
    assert (
        registry.get_sample_value(
            "unifi_tracked_client_connected",
            {"mac": "02:00:00:00:00:99", "name": "Speaker Gone", "kind": "homepod"},
        )
        is None
    )
    assert registry.get_sample_value("unifi_up") == 0.0
    assert registry.get_sample_value("unifi_address_source_ok") == 1.0

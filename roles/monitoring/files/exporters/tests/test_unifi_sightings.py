"""Tests for the UniFi application as a producer of device address sightings."""

from dataclasses import replace

from justdavis_monitoring_exporters.common.settings import Mac
from justdavis_monitoring_exporters.unifi.models import UnifiSnapshot
from justdavis_monitoring_exporters.unifi.parser import parse_clients, parse_devices
from justdavis_monitoring_exporters.unifi.sightings import router_sightings
from tests.helpers import FIXTURES

SNAPSHOT = UnifiSnapshot(
    devices=parse_devices((FIXTURES / "unifi_stat_device.json").read_bytes()),
    clients=parse_clients((FIXTURES / "unifi_stat_sta.json").read_bytes()),
)
NOW = 1_000_000.0
LAN = "192.0.2.1"


def test_the_gateway_is_sighted_at_its_lan_address_not_its_wan_one() -> None:
    by_mac = {s.mac: s for s in router_sightings(SNAPSHOT, gateway_lan_address=LAN, now=NOW)}
    router = by_mac[Mac("02:00:00:00:00:01")]
    assert (router.address, router.role, router.name) == (LAN, "router", "Test Router")
    access_point = by_mac[Mac("02:00:00:00:00:02")]
    assert (access_point.address, access_point.role, access_point.name) == (
        "192.0.2.209",
        "access_point",
        "Living Room",
    )


def test_clients_by_wifi_and_by_cable_are_sighted_with_their_hostnames() -> None:
    by_mac = {s.mac: s for s in router_sightings(SNAPSHOT, gateway_lan_address=LAN, now=NOW)}
    speaker = by_mac[Mac("02:00:00:00:00:10")]
    assert (speaker.address, speaker.role, speaker.hostname, speaker.name) == (
        "192.0.2.110",
        "client",
        "Speaker-A",
        "Speaker-A",
    )
    assert speaker.extra == {"connection": "wireless", "ap": "02:00:00:00:00:01", "band": "5 GHz"}
    # The name given in the application wins over the hostname as the name; the hostname is kept.
    tablet = by_mac[Mac("02:00:00:00:00:20")]
    assert (tablet.name, tablet.hostname) == ("Kid's Tablet", "tablet")
    server = by_mac[Mac("02:00:00:00:00:30")]
    assert (server.address, server.extra) == ("192.0.2.2", {"connection": "ethernet"})
    assert all(s.observed_at == NOW for s in by_mac.values())


def test_a_client_without_a_live_address_is_not_sighted() -> None:
    macs = {s.mac for s in router_sightings(SNAPSHOT, gateway_lan_address=LAN, now=NOW)}
    assert Mac("02:00:00:00:00:11") not in macs


def test_an_offline_device_is_not_sighted() -> None:
    gateway, access_point = SNAPSHOT.devices
    offline = replace(SNAPSHOT, devices=(gateway, replace(access_point, online=False)))
    macs = {s.mac for s in router_sightings(offline, gateway_lan_address=LAN, now=NOW)}
    assert Mac("02:00:00:00:00:02") not in macs
    assert Mac("02:00:00:00:00:01") in macs

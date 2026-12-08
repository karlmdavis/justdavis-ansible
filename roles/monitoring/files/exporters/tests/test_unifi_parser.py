"""Tests for the UniFi list parser: the fields the exporter exports, and tolerance of odd entries."""

import json

import pytest

from justdavis_monitoring_exporters.common.errors import ParseError
from justdavis_monitoring_exporters.common.settings import Mac
from justdavis_monitoring_exporters.unifi.parser import parse_clients, parse_devices
from tests.helpers import FIXTURES

DEVICES = (FIXTURES / "unifi_stat_device.json").read_bytes()
CLIENTS = (FIXTURES / "unifi_stat_sta.json").read_bytes()
GATEWAY = Mac("02:00:00:00:00:01")
ACCESS_POINT = Mac("02:00:00:00:00:02")


def _edited(body: bytes, index: int, **changes: object) -> bytes:
    document = json.loads(body)
    for key, value in changes.items():
        if value is None:
            document["data"][index].pop(key, None)
        else:
            document["data"][index][key] = value
    return json.dumps(document).encode()


def test_the_gateway_is_the_device_with_wan_ports_and_has_a_wired_uplink() -> None:
    gateway, access_point = parse_devices(DEVICES)
    assert (gateway.mac, gateway.name, gateway.model) == (GATEWAY, "Test Router", "UDMA67A")
    assert gateway.is_gateway and gateway.online and gateway.uptime_seconds == 338828
    assert gateway.uplink is not None
    assert (gateway.uplink.kind, gateway.uplink.wireless, gateway.uplink.band) == ("wire", False, "")
    # A cable's `rx_rate` is traffic, not a link rate, so it is not read as one.
    assert gateway.uplink.rx_rate_kbps is None and gateway.uplink.signal_dbm is None
    assert not access_point.is_gateway


def test_a_wireless_uplink_carries_its_peer_band_channel_signal_and_link_rates() -> None:
    uplink = parse_devices(DEVICES)[1].uplink
    assert uplink is not None and uplink.wireless and uplink.up
    assert (uplink.peer_mac, uplink.radio, uplink.band, uplink.channel) == (GATEWAY, "na", "5 GHz", 48)
    assert (uplink.signal_dbm, uplink.rx_rate_kbps, uplink.tx_rate_kbps) == (-62, 576400, 432400)


def test_a_device_in_any_state_but_connected_is_offline_and_may_lack_an_uplink() -> None:
    offline = parse_devices(_edited(DEVICES, 1, state=0, uplink=None, uptime=None))[1]
    assert not offline.online and offline.uplink is None and offline.uptime_seconds is None


def test_an_unnamed_device_is_named_after_its_model() -> None:
    assert parse_devices(_edited(DEVICES, 1, name=None))[1].name == "UDMA69B"


def test_an_unusable_device_is_skipped_and_none_at_all_is_an_error() -> None:
    assert [d.mac for d in parse_devices(_edited(DEVICES, 1, mac="not-a-mac"))] == [GATEWAY]
    with pytest.raises(ParseError):
        parse_devices(b'{"meta": {"rc": "ok"}, "data": []}')


@pytest.mark.parametrize(
    "body",
    [
        b"<html>login</html>",
        b"[]",
        b'{"data": []}',
        b'{"meta": {"rc": "error"}, "data": []}',
        b'{"meta": {"rc": "ok"}}',
    ],
)
def test_a_broken_envelope_is_a_parse_error(body: bytes) -> None:
    with pytest.raises(ParseError):
        parse_devices(body)
    with pytest.raises(ParseError):
        parse_clients(body)


def test_clients_by_wifi_and_by_cable() -> None:
    by_mac = {client.mac: client for client in parse_clients(CLIENTS)}
    assert len(by_mac) == 5
    speaker = by_mac[Mac("02:00:00:00:00:10")]
    assert (speaker.wired, speaker.ip, speaker.hostname, speaker.name) == (
        False,
        "192.0.2.110",
        "Speaker-A",
        "",
    )
    assert (speaker.ap_mac, speaker.radio, speaker.band) == (GATEWAY, "na", "5 GHz")
    assert by_mac[Mac("02:00:00:00:00:20")].name == "Kid's Tablet"
    assert by_mac[Mac("02:00:00:00:00:20")].band == "6 GHz"
    server = by_mac[Mac("02:00:00:00:00:30")]
    assert (server.wired, server.ip, server.ap_mac, server.band) == (True, "192.0.2.2", None, "")


def test_a_remembered_address_is_not_read_as_a_live_one() -> None:
    by_mac = {client.mac: client for client in parse_clients(CLIENTS)}
    assert by_mac[Mac("02:00:00:00:00:11")].ip is None


def test_no_clients_is_a_quiet_network() -> None:
    assert parse_clients(b'{"meta": {"rc": "ok"}, "data": []}') == ()

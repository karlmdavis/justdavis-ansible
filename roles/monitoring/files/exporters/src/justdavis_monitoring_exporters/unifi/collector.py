"""Prometheus collector for the part of the UniFi application that UnPoller does not cover.

UnPoller (its own container, the `unpoller` scrape job) exports the application's breadth: every
client's signal, rates and traffic, every radio, the WAN. This collector adds three things it lacks:

* each UniFi device's uplink (UnPoller reports nothing for a wireless uplink; seen 2026-12-07 with
  v5.12.0), plus whether the device is online and for how long it has been up, under labels that do not
  change when the uplink does;
* `unifi_tracked_client_connected`, present for every tracked client whether or not it is connected, so
  a rule can say "this HomePod is not on the network" (UnPoller's client series simply end);
* `unifi_tracked_client_info`, which gives a tracked client's current access point and band under the
  role's own names, and joins UnPoller's per-client series (by `mac`) to those names.

Every `publish()` replaces the whole snapshot; when the console cannot be reached the scraper calls
`clear()`, so per-device series disappear instead of going stale. Every label value that comes from the
network goes through `sanitise_label`.
"""

from collections.abc import Iterator, Sequence

from prometheus_client.core import GaugeMetricFamily, InfoMetricFamily, Metric
from prometheus_client.registry import Collector

from justdavis_monitoring_exporters.common.labels import sanitise_label
from justdavis_monitoring_exporters.common.metrics import status_families
from justdavis_monitoring_exporters.common.settings import TrackedClient
from justdavis_monitoring_exporters.common.snapshot import ScrapeStatus, SnapshotHolder
from justdavis_monitoring_exporters.unifi.models import UnifiSnapshot

_DEVICE_LABELS = ["mac", "name"]
_TRACKED_LABELS = ["mac", "name", "kind"]
_KBPS = 1000.0


class UnifiCollector(Collector):
    def __init__(self, statuses: SnapshotHolder[ScrapeStatus], tracked: Sequence[TrackedClient]) -> None:
        self.statuses = statuses
        self._published: SnapshotHolder[UnifiSnapshot] = SnapshotHolder()
        self._tracked = tuple(tracked)
        self._address_source_ok: bool | None = None

    def publish(self, snapshot: UnifiSnapshot) -> None:
        self._published.set(snapshot)

    def clear(self) -> None:
        self._published.clear()

    def set_address_source_ok(self, ok: bool) -> None:
        self._address_source_ok = ok

    def collect(self) -> Iterator[Metric]:
        yield from status_families("unifi", self.statuses.get())
        if self._address_source_ok is not None:
            yield GaugeMetricFamily(
                "unifi_address_source_ok",
                "1 when the application's device address observations were last written to the inventory "
                "(/shared/device-addresses/router.json) successfully.",
                value=float(self._address_source_ok),
            )
        snapshot = self._published.get()
        if snapshot is None:
            return
        yield from _device_families(snapshot)
        yield from self._tracked_families(snapshot)

    def _tracked_families(self, snapshot: UnifiSnapshot) -> Iterator[Metric]:
        connected = GaugeMetricFamily(
            "unifi_tracked_client_connected",
            "1 when the application currently lists this tracked client as connected, by Wi-Fi or cable.",
            labels=_TRACKED_LABELS,
        )
        info = InfoMetricFamily(
            "unifi_tracked_client",
            "Where a connected tracked client is: its access point and band (both empty for a cabled "
            "client). Absent while the client is not connected.",
            labels=_TRACKED_LABELS,
        )
        device_names = {device.mac: device.name for device in snapshot.devices}
        clients = {client.mac: client for client in snapshot.clients}
        for tracked in self._tracked:
            labels = [tracked.mac, sanitise_label(tracked.name), tracked.kind]
            client = clients.get(tracked.mac)
            connected.add_metric(labels, float(client is not None))
            if client is None:
                continue
            ap_name = device_names.get(client.ap_mac, "") if client.ap_mac is not None else ""
            info.add_metric(
                labels,
                {
                    "connection": "ethernet" if client.wired else "wireless",
                    "ap_name": sanitise_label(ap_name),
                    "band": client.band,
                    # The name the AirPlay series use, so a dashboard can label a HomePod's association
                    # the way its picker and the airplay_* series do.
                    "airplay_name": sanitise_label(tracked.airplay_name),
                },
            )
        yield connected
        yield info


def _device_families(snapshot: UnifiSnapshot) -> Iterator[Metric]:
    names = {device.mac: device.name for device in snapshot.devices}
    info = InfoMetricFamily(
        "unifi_device",
        "A UniFi device's role (gateway or access_point), model, and uplink: its type (wire or "
        "wireless), and for a wireless uplink the band and the device it goes to. The uplink labels are "
        "empty while the device is offline.",
        labels=_DEVICE_LABELS,
    )
    online = GaugeMetricFamily(
        "unifi_device_online",
        "1 while the application reports the device as connected, 0 in any other state.",
        labels=_DEVICE_LABELS,
    )
    uptime = GaugeMetricFamily("unifi_device_uptime_seconds", "Uptime of the device.", labels=_DEVICE_LABELS)
    uplink_up = GaugeMetricFamily(
        "unifi_device_uplink_up", "1 while the device reports its uplink as up.", labels=_DEVICE_LABELS
    )
    signal = GaugeMetricFamily(
        "unifi_device_uplink_signal_dbm",
        "Signal strength of the device's wireless uplink; absent for a cabled device.",
        labels=_DEVICE_LABELS,
    )
    channel = GaugeMetricFamily(
        "unifi_device_uplink_channel",
        "Channel of the device's wireless uplink; absent for a cabled device.",
        labels=_DEVICE_LABELS,
    )
    rx_rate = GaugeMetricFamily(
        "unifi_device_uplink_rx_link_bits_per_second",
        "Negotiated PHY receive rate of the device's wireless uplink; not throughput.",
        labels=_DEVICE_LABELS,
    )
    tx_rate = GaugeMetricFamily(
        "unifi_device_uplink_tx_link_bits_per_second",
        "Negotiated PHY transmit rate of the device's wireless uplink; not throughput.",
        labels=_DEVICE_LABELS,
    )
    for device in sorted(snapshot.devices, key=lambda d: d.mac):
        labels = [device.mac, sanitise_label(device.name)]
        uplink = device.uplink if device.online else None
        peer = uplink.peer_mac if uplink is not None else None
        info.add_metric(
            labels,
            {
                "role": "gateway" if device.is_gateway else "access_point",
                "model": sanitise_label(device.model),
                "uplink_type": sanitise_label(uplink.kind) if uplink is not None else "",
                "uplink_band": uplink.band if uplink is not None else "",
                "uplink_name": sanitise_label(names.get(peer, "")) if peer is not None else "",
            },
        )
        online.add_metric(labels, float(device.online))
        if device.uptime_seconds is not None and device.online:
            uptime.add_metric(labels, float(device.uptime_seconds))
        if uplink is None:
            continue
        uplink_up.add_metric(labels, float(uplink.up))
        if not uplink.wireless:
            continue
        if uplink.signal_dbm is not None:
            signal.add_metric(labels, float(uplink.signal_dbm))
        if uplink.channel is not None:
            channel.add_metric(labels, float(uplink.channel))
        if uplink.rx_rate_kbps is not None:
            rx_rate.add_metric(labels, uplink.rx_rate_kbps * _KBPS)
        if uplink.tx_rate_kbps is not None:
            tx_rate.add_metric(labels, uplink.tx_rate_kbps * _KBPS)
    yield info
    yield online
    yield uptime
    yield uplink_up
    yield signal
    yield channel
    yield rx_rate
    yield tx_rate

"""Parsed records for the UniFi Network application's `stat/device` and `stat/sta` lists."""

from dataclasses import dataclass
from typing import Literal

from justdavis_monitoring_exporters.common.settings import Mac

# The application's own radio codes, and the band each one is.
type Radio = Literal["ng", "na", "6e"]
RADIO_BANDS: dict[str, str] = {"ng": "2.4 GHz", "na": "5 GHz", "6e": "6 GHz"}


@dataclass(frozen=True, slots=True)
class Uplink:
    """How a UniFi device reaches the rest of the network.

    `kind` is the application's own word: `wire` for a cable (the gateway's WAN port, or a cabled access
    point) and `wireless` for a mesh link to another UniFi device. Only a wireless uplink has a radio,
    channel, signal and negotiated link rates; the peer is the device the link goes to.
    """

    kind: str
    up: bool
    peer_mac: Mac | None
    radio: str | None
    channel: int | None
    signal_dbm: int | None
    # Negotiated PHY link rates in kbit/s, not throughput.
    rx_rate_kbps: int | None
    tx_rate_kbps: int | None

    @property
    def wireless(self) -> bool:
        return self.kind == "wireless"

    @property
    def band(self) -> str:
        """The band of a wireless uplink ("5 GHz"); empty for a cable or an unknown radio code."""
        return RADIO_BANDS.get(self.radio or "", "")


@dataclass(frozen=True, slots=True)
class Device:
    """One adopted UniFi device: the gateway (the Dream Router) or an access point."""

    mac: Mac
    name: str
    model: str
    ip: str | None
    # The device that routes for the site: the one entry with WAN ports.
    is_gateway: bool
    # The application's state 1 ("connected"); anything else (offline, adopting, upgrading) is not.
    online: bool
    uptime_seconds: int | None
    # Absent while the device is offline.
    uplink: Uplink | None


@dataclass(frozen=True, slots=True)
class Client:
    """One device the application currently lists as connected, by Wi-Fi or by cable."""

    mac: Mac
    wired: bool
    # The address the application has for the client right now. It has none for a good share of
    # connected Wi-Fi clients (2026-12-07: 17 of 33), and its `last_ip` is a remembered lease, so only
    # the live field is read.
    ip: str | None
    hostname: str
    # The name given to the client in the application, when it has one.
    name: str
    ap_mac: Mac | None
    radio: str | None

    @property
    def band(self) -> str:
        return RADIO_BANDS.get(self.radio or "", "")


@dataclass(frozen=True, slots=True)
class UnifiSnapshot:
    devices: tuple[Device, ...]
    clients: tuple[Client, ...]

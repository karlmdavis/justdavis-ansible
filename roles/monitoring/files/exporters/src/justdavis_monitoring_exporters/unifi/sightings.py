"""The UniFi application as the `router` producer of the device address inventory
(`common/device_addresses.py`).

What counts as a sighting: every online UniFi device that reports an address (the gateway as `router`,
any other as `access_point`), and every connected client the application has a live address for, by
Wi-Fi or by cable. A client it lists without an address is not sighted; the ARP and mDNS sources cover
it. Each client sighting carries the DHCP hostname, which is what lets the inventory attribute mDNS
sightings (hostname only) to a MAC. The gateway reports its WAN address as its own, so its LAN address
(the configured host) is passed in instead.
"""

from justdavis_monitoring_exporters.common.device_addresses import Sighting
from justdavis_monitoring_exporters.unifi.models import UnifiSnapshot


def router_sightings(
    snapshot: UnifiSnapshot, *, gateway_lan_address: str, now: float
) -> tuple[Sighting, ...]:
    sightings: list[Sighting] = []
    for device in sorted(snapshot.devices, key=lambda d: d.mac):
        address = gateway_lan_address if device.is_gateway else device.ip
        if not device.online or address is None:
            continue
        sightings.append(
            Sighting(
                address=address,
                observed_at=now,
                mac=device.mac,
                name=device.name,
                role="router" if device.is_gateway else "access_point",
                extra={"model": device.model},
            )
        )
    for client in sorted(snapshot.clients, key=lambda c: c.mac):
        if client.ip is None:
            continue
        extra = {"connection": "ethernet"} if client.wired else {"connection": "wireless"}
        if client.ap_mac is not None:
            extra["ap"] = client.ap_mac
        if client.band:
            extra["band"] = client.band
        sightings.append(
            Sighting(
                address=client.ip,
                observed_at=now,
                mac=client.mac,
                hostname=client.hostname,
                name=client.name or client.hostname,
                extra=extra,
            )
        )
    return tuple(sightings)

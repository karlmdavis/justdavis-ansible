"""Parser for the UniFi Network application's classic API (unofficial; verified 2026-12-07 against
Network 11.1.61 on a Dream Router 7 with UniFi OS 6.0.19).

Both lists arrive as `{"meta": {"rc": "ok"}, "data": [...]}`. Only the fields this exporter exports are
read; UnPoller exports the rest. One unusable entry must not cost the poll its other entries, so a
device or client that cannot be parsed is skipped and counted, and only a broken envelope raises.
"""

import json
import logging
from collections.abc import Mapping, Sequence

from justdavis_monitoring_exporters.common.errors import ParseError
from justdavis_monitoring_exporters.common.jsonutil import as_dict, as_list, as_str, get
from justdavis_monitoring_exporters.common.settings import Mac, normalise_mac
from justdavis_monitoring_exporters.unifi.models import Client, Device, Uplink

log = logging.getLogger(__name__)

_STATE_CONNECTED = 1


def _entries(body: bytes, what: str) -> Sequence[object]:
    try:
        decoded: object = json.loads(body)
    except ValueError as exc:
        raise ParseError(f"{what}: not JSON") from exc
    document = as_dict(decoded, what)
    rc = as_dict(get(document, "meta", what), f"{what}.meta").get("rc")
    if rc != "ok":
        raise ParseError(f"{what}.meta.rc: expected ok")
    return as_list(get(document, "data", what), f"{what}.data")


def _opt_str(entry: Mapping[str, object], key: str) -> str | None:
    value = entry.get(key)
    return value if isinstance(value, str) and value else None


def _opt_int(entry: Mapping[str, object], key: str) -> int | None:
    """An integer the application sends as a number or, for some fields (an uplink's channel in
    `uplink_table`), as a string of digits."""
    value = entry.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _opt_mac(entry: Mapping[str, object], key: str, ctx: str) -> Mac | None:
    value = _opt_str(entry, key)
    return normalise_mac(value, f"{ctx}.{key}") if value is not None else None


def _uplink(value: object, ctx: str) -> Uplink | None:
    if not isinstance(value, Mapping) or not value:
        return None
    kind = _opt_str(value, "type")
    if kind is None:
        return None
    return Uplink(
        kind=kind,
        up=value.get("up") is True,
        peer_mac=_opt_mac(value, "uplink_mac", ctx),
        radio=_opt_str(value, "radio"),
        channel=_opt_int(value, "channel"),
        signal_dbm=_opt_int(value, "signal"),
        rx_rate_kbps=_opt_int(value, "rx_rate") if kind == "wireless" else None,
        tx_rate_kbps=_opt_int(value, "tx_rate") if kind == "wireless" else None,
    )


def _device(value: object, ctx: str) -> Device:
    entry = as_dict(value, ctx)
    mac = normalise_mac(as_str(get(entry, "mac", ctx), f"{ctx}.mac"), ctx)
    return Device(
        mac=mac,
        name=_opt_str(entry, "name") or _opt_str(entry, "model") or mac,
        model=_opt_str(entry, "model") or "",
        ip=_opt_str(entry, "ip"),
        is_gateway=isinstance(entry.get("wan1"), Mapping),
        online=entry.get("state") == _STATE_CONNECTED,
        uptime_seconds=_opt_int(entry, "uptime"),
        uplink=_uplink(entry.get("uplink"), f"{ctx}.uplink"),
    )


def _client(value: object, ctx: str) -> Client:
    entry = as_dict(value, ctx)
    return Client(
        mac=normalise_mac(as_str(get(entry, "mac", ctx), f"{ctx}.mac"), ctx),
        wired=entry.get("is_wired") is True,
        ip=_opt_str(entry, "ip"),
        hostname=_opt_str(entry, "hostname") or "",
        name=_opt_str(entry, "name") or "",
        ap_mac=_opt_mac(entry, "ap_mac", ctx),
        radio=_opt_str(entry, "radio"),
    )


def parse_devices(body: bytes) -> tuple[Device, ...]:
    """The adopted devices from `stat/device`. No devices at all is a broken response, since the
    gateway answering is itself one of them."""
    devices: list[Device] = []
    for index, value in enumerate(_entries(body, "stat/device")):
        try:
            devices.append(_device(value, f"stat/device.data[{index}]"))
        except Exception as exc:
            log.warning("unusable device entry skipped: %s", exc)
    if not devices:
        raise ParseError("stat/device.data: no usable device")
    return tuple(devices)


def parse_clients(body: bytes) -> tuple[Client, ...]:
    """The connected clients from `stat/sta`; an empty list is a quiet network, not an error."""
    clients: list[Client] = []
    for index, value in enumerate(_entries(body, "stat/sta")):
        try:
            clients.append(_client(value, f"stat/sta.data[{index}]"))
        except Exception as exc:
            log.debug("unusable client entry skipped: %s", exc)
    return tuple(clients)

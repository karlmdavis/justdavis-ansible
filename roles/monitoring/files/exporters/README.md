# Monitoring Exporters

The five custom Prometheus exporters used by the `monitoring` role, packaged as one small Python
project that builds into one Docker image.

## What is here

- `unifi-exporter` reads the UniFi Network application on the Dream Router for the three things
  UnPoller (a separate container the role runs, which exports the application's breadth) does not give:
  each UniFi device's uplink (for a wireless one its band, signal and link rates), whether each tracked
  client is connected and to which access point and band, and the application's view of every device's
  address (WiFi and wired), which it records in the device address inventory.
- `gateway-exporter` reads the Comcast Business gateway's status page: uptime, whether the Internet
  connection is active, and the downstream DOCSIS channels' SNR, power, and codeword error counters.
- `airplay-exporter` actively resolves each HomePod's AirPlay mDNS services from the LAN side, both by
  multicast and by a unicast query to the HomePod's address (the freshest one in the device address
  inventory), and passively records their announcements. From the unicast answer it also reads what
  each HomePod says it is doing: whether audio is playing, and which group it is in.
- `lan-discovery-exporter` watches the LAN passively (mDNS announcements and the host's neighbour table
  over netlink), records both into the device address inventory (`common/device_addresses.py`), and
  renders the ping and AirPlay probe target files from whatever addresses are fresh across every
  source, dropping a device none has seen lately. It also records every HomeKit accessory's presence
  and pairing state from the `_hap._tcp` announcements the same browser hears.
- `hue-exporter` reads the Philips Hue bridge over HTTPS (chain verified against Signify's root CA,
  shipped in `src/.../hue/`, and the certificate's common name checked against the bridge id): every
  device's Zigbee link status, battery and room, every light's state, the motion sensors' readings, and
  the bridge's Zigbee channel, cloud links and last software install. The bridge's address comes from
  the device address inventory each poll.

Each exporter is a `[project.scripts]` entry point in `pyproject.toml`; the shared runtime (settings,
HTTP client, scrape loop, metrics server, snapshot handling) lives in `src/.../common/`. Parsers are
pure functions with fixture-based tests under `tests/`; the fixtures are sanitised copies of real device
responses (fake MAC addresses, and documentation IP ranges apart from Comcast's public resolvers).

## Why this exists

No open-source Prometheus exporter covers these devices, or not all of what the role needs from them.
UnPoller covers most of the UniFi application and the role runs it as it comes; it reports nothing
about a wireless uplink (v5.12.0, 2026-12-07), knows nothing of the role's tracked-client names, and
cannot feed the device address inventory, which is all `unifi-exporter` does. The one Comcast gateway
exporter that exists targets a different firmware's page, logs in
again on every failure (this gateway allows a single admin session and logs each login), and cannot pin
the gateway's self-signed certificate; and the existing mDNS tools discover scrape targets rather than
check whether a named AirPlay service still resolves; the Hue exporters that exist speak only the
deprecated v1 API, verify nothing about the bridge's certificate, or need Home Assistant in between.
The UniFi and gateway modules are therefore built around the specific requests and login flows those
devices expose, documented in each module's header.

## How it is used

The role copies `Dockerfile`, `pyproject.toml`, `uv.lock`, `.dockerignore`, and `src/` to
`/opt/monitoring/exporters` on the server (never `tests/` or local tool caches). The `Build Monitoring
Exporters` handler builds the image `justdavis-monitoring-exporters:local` from that directory, and the
stack's `docker-compose.yml` runs one container per exporter from that image, selecting the entry point
with the service's `command`. Configuration arrives through environment variables: the listen address
and port from the Compose service's `environment`, each device's credentials from that scraper's own
`*-credentials.env` file, and everything else from the stack's `.env` file. Each exporter's `main.py`
(`*Settings.from_env`) declares the variables it reads.

## Development

The package manages its own virtual environment and lock file with `uv`, separately from the
repository's root environment:

```bash
cd roles/monitoring/files/exporters
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

Runtime dependencies are pinned in `pyproject.toml`: edit the pin and run `uv lock`. The dev tools are
unpinned: `uv lock --upgrade-package <name>`. Commit `uv.lock` alongside either. The Dockerfile pins the
Python base image and the `uv` binary; bump those there.

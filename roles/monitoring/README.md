# Monitoring Ansible Role

This role deploys a small home-network monitoring stack on eddings so that the recurring "AirPlay to the
HomePods is broken" and "the internet feels wrong" problems can be diagnosed from recorded data instead
of being papered over by power cycling. It records WiFi association and signal history for every
device, layered latency/loss from the LAN out to the internet, the cable modem's DOCSIS line health, and
AirPlay reachability, and it alerts to Slack and Discord on objective failures.

## Overview

Everything runs under `/opt/monitoring` as one Docker Compose stack managed by the `monitoring` systemd
unit:

- **Prometheus** stores the metrics (as much history as fits in the configured disk budget).
- **Grafana** serves the dashboards at `https://grafana.intranet.justdavis.com/` (through the Apache
  proxy; Grafana itself only listens on localhost).
- **Alertmanager** delivers alerts to Slack (as the "Home Monitoring" bot, via the Web API) and to a
  Discord channel webhook.
- **ping_exporter** pings every target continuously (one packet per second) and reports latency,
  jitter, and loss over a rolling window.
- **blackbox_exporter** connects to each HomePod's AirPlay port to tell "wedged AirPlay service" from
  "bad WiFi".
- **node_exporter** records eddings' own CPU, memory, and WAN/LAN interface counters.
- **unpoller** ([UnPoller](https://unpoller.com/), as it comes) reads the UniFi Network application on
  the Dream Router: every client's access point, band, signal and traffic, every radio's channel and
  how busy it is, and the WAN port.
- **unifi_exporter** (custom) reads the same application for the three things UnPoller does not give:
  each UniFi device's uplink (for the Express 7's wireless one, its band, signal and link rates), each
  tracked client's presence, access point and band under the names this role gives it, and the
  application's view of every device's address for the device address inventory.
- **gateway_exporter** (custom) reads the Comcast Business gateway's status page: uptime, whether the
  Internet connection is active, and the downstream DOCSIS channels' SNR, power, and codeword error
  counters.
- **airplay_exporter** (custom) actively resolves each HomePod's AirPlay mDNS services from the LAN
  side every poll, and passively browses announcements; its unicast queries go to the addresses the
  device address inventory calls fresh.
- **lan_discovery_exporter** (custom) watches the LAN passively (mDNS announcements and the host's
  neighbour table), keeps the device address inventory with them, renders the ping and AirPlay probe
  target files from whatever addresses are fresh, so the probes follow DHCP without depending on any
  one source, and records every HomeKit accessory's presence and pairing state from its announcements.
- **hue_exporter** (custom) reads the Philips Hue bridge: each device's Zigbee link status, battery and
  room, each light's on/off and brightness, the motion sensors' temperature, light level and motion,
  and the bridge's Zigbee channel, cloud links and last software install.

The custom exporters are a small typed Python package in `files/exporters/` (see below).

## Architecture Decisions

### Why this data

- A HomePod stuck on a distant access point, or on 2.4 GHz, was the opening hypothesis for stuttering
  multi-room AirPlay. The router is the only source for that, so it is polled every 30 seconds.
  What the data then showed was more specific, and partly the opposite; see the next section.
- AirPlay "cannot find / cannot connect" failures are often mDNS discovery problems rather than radio
  problems. The active mDNS resolve, the TCP port probe, and the ping data separate those cases.
- Video-call trouble is localised by pinging each hop separately: the Dream Router, the Comcast
  gateway (both sides), Comcast's resolver inside the ISP network, and public anchors. Whichever hop
  first shows loss or latency is where the problem is.
- DOCSIS SNR, power, and uncorrectable codewords distinguish a line problem (which a reboot only masks)
  from a router problem.

### What the data has shown about AirPlay and the mesh

Findings from the first weeks of data (2026-09-23 to 2026-10-03, with one from November), kept here
because each one changed what the role measures or how the network is set up. The network then was an
AmpliFi HD router and two AmpliFi mesh points on wireless backhaul, nine HomePods, and the usual phones,
tablets and laptops. A Dream Router 7 and one Express 7 on a wireless uplink replaced the AmpliFi gear
on 2026-12-07; the findings are about that earlier network, the `amplifi_*` series they cite end that
day, and which of them still hold on the new one is an open question the new series are there to answer.
Device names are left out; the dashboards have them.

- **HomePods on 5 GHz drop out of multicast mDNS; HomePods on 2.4 GHz never did.** A HomePod on any
  access point's 5 GHz radio, the router's included, periodically stops answering multicast mDNS queries
  while still answering unicast ones, with good signal, open ports and audio playing. It recovers on its
  own at its next announcement, after minutes to hours. Over 24 hours (2026-10-01/02) the four 5 GHz
  HomePods answered 35-60 % of the wired probe's multicast queries; the five 2.4 GHz HomePods answered
  100 %. A tablet on the same 5 GHz radio as a failing HomePod lost it from its AirPlay picker; a phone
  two mesh hops away still listed it. So the fault is not the hop between access points, and roaming has
  nothing to do with it: HomePods roam only when signal drops, and the only way to move one is a restart.
  Why the 5 GHz path loses multicast is not established; the router offers no setting that bears on it.
- **The fix in place: a 2.4 GHz-only SSID for the HomePods** (2026-10-03). An additional SSID on the
  router and both mesh points, bridged into the same subnet; the router reports its clients as
  `network="Device specific network"`. Multicast discovery has been 9/9 since. The cost is latency:
  about 30 ms round trip to a HomePod on the router's 2.4 GHz radio and 80-150 ms to one behind a mesh
  point, against 5 ms on 5 GHz. AirPlay's buffer absorbs that.
- **One 2.4 GHz radio cannot carry all nine HomePods, and the reason is airtime, not client count.**
  With the new SSID on the router only, all nine landed on the router's 2.4 GHz radio (19 clients) and
  round trips to every HomePod on it tripled, with 1-4 % loss, whether or not anything was playing;
  seven had been fine, the last four (the weakest clients among them) tipped it. Spread 3/4/2 across the
  three radios, the router's radio was back to 30 ms while streaming to all nine, and the HomePods
  behind a mesh point paid about 100 ms for the hop. An 802.11n 20 MHz radio shares time, not
  bandwidth, and HomePods' constant small frames and multicast are expensive out of proportion to their
  byte counts. The AmpliFi exposes no airtime figure, so this is inferred from round trips, link rates
  and timing. Practical rule: a few HomePods per 2.4 GHz radio, and the HomePod that matters most on
  the router's radio rather than behind a mesh point.
- **A mesh point can quietly drop to a 2.4 GHz backhaul, and then the whole 2.4 GHz band suffers**
  (2026-10-16 to 11-01). The Kitchen mesh point's backhaul fell from 5 GHz to 2.4 GHz on 10-16 and
  stayed there: its mean round trip went from 2 ms to 40-85 ms a day with the worst sample at the 2 s
  ping timeout in every hour, about 1 % loss, and 15-37 re-joins a day by the end of October. The
  Living Room mesh point was daisy-chained through it from 10-16 to 10-23 and suffered the same until
  it rejoined the router. Every client on the router's 2.4 GHz radio suffered too (a HomePod at signal
  quality 100 at 50-490 ms), because that radio carried the backhaul as well as the HomePods at
  1-11 Mbit/s legacy rates; multi-room AirPlay from a tablet behind the mesh point was unlistenable.
  Nothing alerted, and it was found by hand 16 days later. A restart of the mesh point from the
  AmpliFi app made it rejoin on 5 GHz (link quality 89, better than its 5 GHz link had shown) and its
  round trip returned to 2 ms within minutes. Replaying candidate rules over the 40 days of data gave
  the three mesh point backhaul rules below their thresholds, and ruled out the alternatives: per-HomePod
  round trip (50-150 ms is the normal cost of 2.4 GHz with power saving, every day since the SSID move),
  the worst ping sample (at the 2 s timeout in every hour of every day, even when the mean was 2 ms),
  daisy-chaining by itself (fine on 5 GHz, 2026-09-29 to 10-02), and the router's link-rate figure for
  the backhaul (below 300 Mbit/s most hours regardless).
- **The HomePod's AirPlay TXT record reports playback and grouping reliably**; see
  `docs/airplay-playback-state.md`. The router's per-client byte counters do not (they stick at 2^32-1
  for most HomePods for hours), so the audio rules read the record, not traffic.
- **Phones and tablets list HomePods from their mDNS cache** for up to the record TTL, so a picker can
  show a HomePod the multicast probe cannot reach, and two devices in the same room can disagree.

### What each signal tells you

The signals are layered so that each failure is told apart from its neighbours by one metric. Reading
down a column is the diagnosis; the last column is the rule that says so.

| Failure | What isolates it | Alert |
|---|---|---|
| HomePod has left the WiFi | `unifi_tracked_client_connected` is 0 (the ping and AirPlay probes drop it at the same moment, so only this gauge can see it). | `HomePodNotOnWifi` |
| HomePod is on the WiFi but not reachable | Connected, but `ping_loss_ratio` for its address is 1 (and that address is fresh, see below). `unpoller_client_radio_signal_db`, and the band and access point in `unifi_tracked_client_info`, say whether the radio link is the reason. | `HomePodUnreachable` |
| HomePod is reachable but AirPlay is wedged | Ping is fine, but the TCP probe of port 7000 (`probe_success`) fails, at a fresh address. Restarting the HomePod fixes this one. | `HomePodAirPlayPortDown` |
| How the probes know each device's address | The device address inventory: three sources each record what they see (the router's client table and wired directory, mDNS announcements, the host's neighbour table), and the probes use the freshest observation under three minutes old, preferring the neighbour table (the device itself answering for the address), then mDNS, then the router. `device_address_fresh` is 1 for a tracked device being probed, `device_address_age_seconds{source}` says how long since any source saw it. A device no source has seen for three minutes is not probed at all: its ping, port and unicast series end rather than following an address it may no longer have. | `TrackedDeviceAddressUnknown`, for the kinds expected online at all times. |
| HomePod answers on port 7000 but the multicast path has lost it | Port open and a unicast mDNS query to the HomePod's own address answers (`airplay_service_unicast_resolved` is 1), but the multicast query from the wired LAN (`airplay_service_resolved`) fails. Seen 2026-09-24 on 5 GHz clients of every access point, never on 2.4 GHz; the HomePod recovers on its own next announcement, and a phone may still list it from its cache. | None: recorded and charted. It was an alert until 2026-09-28, and fired most of the time for HomePods that could be played to. |
| HomePod's AirPlay service is down | Neither the multicast nor the unicast mDNS query answers (both gauges 0), so this is the device, not the network path. | `HomePodAirPlayServiceGone` |
| HomePod is on a distant access point or the wrong band | `unifi_tracked_client_info{ap_name,band}` history on the WiFi dashboard. On the AmpliFi the HomePods lived on a 2.4 GHz-only SSID from 2026-10-03, because HomePods on 5 GHz kept dropping out of the multicast path described above; on the Dream Router they are on the one SSID and choose their own band (2026-12-07: eight of nine on 5 GHz), and whether the multicast problem returns is what the two mDNS gauges are there to show. | None yet: recorded first, rule later. |
| Is audio playing on this HomePod | `airplay_audio_playing`, read from the HomePod's own AirPlay record every poll; `homepod:audio_active` (recording rule) is the same with a missed poll bridged. Checked 2026-09-28 against what was audible, for AirPlay from an iPad and from a Mac, Apple Music playing on the HomePod, a HomePod following another, and white noise from a Home scene: every start, stop, and pause showed at the next reading of the record (readings were 30 seconds apart). `airplay_playback_state_readable` is 0 for a HomePod that answers with a record the state cannot be read from; the exporter's log says what was wrong with it. | `HomePodPlaybackStateUnreadable`, for the monitoring going blind only; nothing alerts on what plays. |
| Which HomePods are grouped | `airplay_group_info{group}`: HomePods in one group share the label. `airplay_group_leader` is 0 for a HomePod that follows another device. `homepod:session_state` (recording rule) combines `airplay_group_leader` with `homepod:audio_active` into one state per HomePod for the dashboard. A paused or stopped stream leaves the group in place, so a shared group does not by itself mean audio is playing. | None: recorded and charted. |
| When did a stream stop, or a HomePod leave its group | `homepod:audio_ended` marks the evaluation where audio stopped, and `homepod:left_playing_group` the one where a HomePod was no longer in a group that kept playing (dashboard annotations). Seen 2026-09-28: one HomePod of eight went silent while the rest played on; it stayed on the WiFi with port 7000 open and answering queries, so nothing else showed it. A HomePod moved to another group on purpose is marked the same way, and so would be one whose whole group moved to a new session a poll after it did (not seen as of 2026-09-28). | None: recorded until a real incident says whether it needs one. |
| How much a HomePod is downloading | `homepod:download_bits_per_second:rate2m` (recording rule), from UnPoller's per-client byte counter. Audio is not read from this: the AirPlay record says it directly, and on the AmpliFi the byte counts were missing for most HomePods most of the time. | None: charted. |
| A Hue light is not responding | `hue_zigbee_connectivity{status}`: one series per device and status, exactly one of them 1. `disconnected` is what a lamp switched off at the wall reads, so it is not alerted on until a week of data shows the baseline; `connectivity_issue` and `unidirectional_incoming` are the interesting ones; `pending_discovery` is a device the bridge is still finding. `hue_bridge_zigbee_channel` against the 2.4 GHz WiFi channels says whether interference is plausible (Zigbee 11, 15 and 20 overlap WiFi 1, 6 and 11; 25 is mostly clear). | None yet: recorded first, rule later. |
| A Hue battery is running down | `hue_device_battery_ratio` (charge, 0 to 1) and `hue_device_battery_state{state}` (the bridge's own normal, low or critical, one-hot), for every battery-powered device: sensors, dimmers and buttons. | `HueDeviceBatteryCritical` (the bridge calls it critical for an hour); low is on the dashboard only. |
| The Hue bridge is unreachable, or its address moved | `hue_up` is 0 and `hue_scrape_errors_total{stage}` says why: `address` (no source of the device address inventory has seen it), `tls` (not the bridge's certificate), `login` (the key was rejected), `fetch`, `parse`. `hue_bridge_address_info` records the address it was reached at over time. | `HueScrapeFailing` |
| The bridge installed software, or changed Zigbee channel | `hue_bridge_last_software_install_timestamp_seconds` and `hue_bridge_zigbee_channel` (the Hue dashboard draws both as annotations; the bridge is unresponsive for a few minutes during an install). | None: annotations. |
| The bridge's cloud link is down | `hue_bridge_internet_connected{service}` for internet, remote access, time and software updates; matters for out-of-home control and updates, not for HomeKit or the Hue app on the LAN. | None: recorded. |
| A HomeKit accessory was reset or dropped from the Home | `homekit_accessory_paired` is 0 while `homekit_accessory_present` is 1: the accessory's own announcement says no controller is paired with it. Only an accessory that was paired within the last thirty days alerts: one that advertises HomeKit but was never added to the Home (a camera used only through its own app) is a choice. After thirty days unpaired the alert ends by itself, and an accessory that comes back from a reset under a new name has no paired history, so it never alerts. | `HomeKitAccessoryUnpaired` |
| Which HomeKit accessories are on the LAN, and since when | `homekit_accessory_info`, `homekit_accessory_present`, `homekit_accessory_last_seen_timestamp_seconds`, `homekit_accessory_config_number`, from their `_hap._tcp` announcements, read passively (so a disappearance shows only once the record's 75-minute TTL runs out). This is the view a HomeKit home hub has of every accessory, Hue or not. The `device` label is what the device address inventory calls the device at the announced address: a tracked client's name (the HomePod sensors come out as their HomePods), else the router's name for it, which is whatever the device is called in the AmpliFi app, so naming a plug or camera there labels it here. | None: recorded, as context for a Hue "no response" (was the hub there, did other accessories drop too). |
| A UniFi device has dropped out | `unifi_device_online` is 0 (the application keeps listing a device it has lost), or a device seen in the last week is no longer listed at all. | `UniFiDeviceOffline`, `UniFiDeviceMissing` |
| An access point's wireless uplink is weakening | `unifi_device_uplink_signal_dbm` and the two `unifi_device_uplink_*_link_bits_per_second` rates: about -62 dBm and 430-580 Mbit/s where the Express 7 was placed (2026-12-07). The application exposes no count of re-connections, so an uplink that keeps dropping shows only as `unifi_device_online` going to 0. | `AccessPointUplinkWeak` (mean below -72 dBm over 30 minutes, for 30 minutes; a first estimate). |
| How the access points are connected | `unifi_device_info{uplink_type,uplink_band,uplink_name}`: cable or wireless, and for a wireless uplink its band and the device it goes to. | `AccessPointUplinkOn24GHz` (an hour on 2.4 GHz; see below). |
| An access point's uplink is slow | `ping_rtt_mean_seconds` for the access point's own address: about 3 ms on a healthy 5 GHz uplink, and every client behind it pays the same. | `AccessPointUplinkSlow` (mean above 20 ms over 30 minutes, for 30 minutes). |
| The internet is bad | Loss, round trip, or jitter to the public anchor (`ping_*{target="1.1.1.1"}`). | `WanPacketLoss`, `WanLatencyHigh`, `WanJitterHigh` |
| Where the internet is bad | The first hop to show it, in order: router LAN, gateway LAN, gateway static IP, Comcast's resolver, public anchors (the layered ping panel). | Covered by the three above. |
| The cable line, not the router | DOCSIS SNR, receive power, uncorrectable codewords, and `gateway_internet_active`; these persist through a reboot, a router fault does not. | `DocsisSnrLow`, `DocsisPowerOutOfRange`, `DocsisUncorrectableCodewords*`, `GatewayInternetInactive` |
| Something rebooted (or was power cycled) | Uptime under ten minutes for the router, an access point, or the gateway; correlate with the rows above. | `UniFiDeviceRebooted`, `GatewayRebooted` |
| The WAN link is saturated | `unpoller_device_wan_*_rate_bytes` and `node_network_*_bytes_total{device="br-wan"}` against the latency panels. | None: dashboard only. |
| Prometheus cannot reach an exporter | `up` is 0 for the job. | `CollectorDown` |
| An exporter runs but cannot read its device | `<name>_up` is 0 and `<name>_scrape_errors_total{stage}` names the step (login, fetch, tls, parse, write, resolve, read, arp). | `UniFiScrapeFailing`, `GatewayScrapeFailing`, `AirPlayProbeFailing`, `LanDiscoveryFailing` |
| UnPoller runs but has stopped reading the router | It answers scrapes from its last good reading, so its series do not end; `unpoller_prometheus_cache_age_seconds` says how old that reading is. | `UnPollerReadingStale` |
| One source of device addresses has stopped | `device_address_source_last_write_timestamp_seconds{source}` stops advancing; the other sources carry on, so nothing else changes until a device moves. The router source's failure is already `UniFiScrapeFailing`, so only the two sources inside the LAN discovery exporter alert here. | `DeviceAddressSourceStale` |
| The WAN probe itself has gone missing | `absent()` of the anchor's ping series, without which the three WAN rules would be silent. | `WanProbeMissing` |
| Alerts are not being delivered | Alertmanager's failed-notification counter, or Prometheus seeing no Alertmanager. | `AlertmanagerNotificationsFailing`, `PrometheusAlertmanagerUnreachable` |
| The offsite backup is not happening | `offsite_backups_*` gauges from the `offsite_backups` role. | `OffsiteBackupStale`, `OffsiteBackupFailed`, `OffsiteBackupMetricsMissing` |

### Why five custom exporters

No existing Prometheus exporter fits any of the four devices (router, gateway, HomePods, Hue bridge);
the exporters' README (`files/exporters/README.md`) records what was found and why it was not usable.
For the Hue bridge, the exporters that exist speak the deprecated v1 API only, verify nothing about
the bridge's certificate, or need Home Assistant in between. The LAN discovery exporter exists because
the probes' addresses used to come from the router scrape alone, and on 2026-10-30 that scrape failed
for a day while the HomePods' addresses moved: the probes watched the wrong devices and said so with
confidence. It keeps the device address inventory from sources that fail independently and renders the
probe targets from it, dropping a device no source has seen lately.

### Networking

Services that need the host's network stack (`node_exporter`, `ping_exporter`, `airplay_exporter`,
`lan_discovery_exporter`) run with host networking but bind their metrics endpoints to the gateway address of a dedicated,
fixed-subnet Docker bridge network; a ufw rule admits only that subnet. Everything else lives on the
bridge and publishes on `127.0.0.1` only. This mirrors how the Immich network reaches PostgreSQL, and
keeps the parsers of untrusted router/gateway output off the host's loopback (which Postfix trusts).

### Storage

Prometheus data lives under `/opt/monitoring/data` on the root volume with a 6 GB size cap (set in
the Compose template) and no time cap, so it can never fill the disk and history is simply "as much as
fits". It is deliberately not backed up.

### Security

- The repository is public, so the list of tracked devices (names and MAC addresses) is kept in the
  vault, and no dashboard, rule, fixture, or document in git names a real household device.
- Passwords, the Slack bot token, and the Discord webhook URL are written to root-only or
  service-user-only files under `/opt/monitoring`; no Compose or config file contains a secret. The
  AWS test environment receives dummy values.
- Containers run as the unprivileged `monitoring` user with read-only root filesystems and dropped
  capabilities (`ping_exporter` keeps `NET_RAW`; `node_exporter` uses its image's `nobody` user).
- The LAN discovery exporter receives no credentials: it reads multicast DNS and the kernel's
  neighbour table (an unprivileged netlink dump) and writes only under `/opt/monitoring/shared`. The
  inventory files there list every LAN device's addresses and hostnames, which is why the directory is
  service-owned and not world readable, like the TSDB that holds the same history.
- The Hue bridge's application key (`/opt/monitoring/hue-credentials.env`, root-only, handed to the Hue
  scraper alone) grants full control of the lights. It is only ever sent over TLS whose chain is
  verified against Signify's published root certificate (`files/exporters/src/.../hue/huebridge_cacert.pem`,
  a public certificate copied from Hue's developer documentation and kept in the repository so the
  chain can be verified without a deploy-time fetch; the module that loads it records its fingerprint)
  and whose common name must be the bridge id, so a device merely holding the bridge's address never
  sees it; the exporter keeps the key out of every log line and exception. The bridge is identified by
  its MAC, which is a household device identifier and so lives in the vault with the tracked clients.
- The Dream Router is read with a local account of its own that can view and change nothing
  (`/opt/monitoring/unifi-credentials.env`, root-only, handed to UnPoller and the UniFi scraper alone),
  so its compromise exposes what the two read: every device's name, address and traffic counts. Each
  device scraper receives only its own device's credentials file, and the host-network AirPlay probe
  receives none.
- The Dream Router's certificate is self-signed and names no address, so both readers pin the exact
  certificate, fetched at deploy time and recorded in `/opt/monitoring/unifi_tls_certificate.pem`:
  UnPoller is given the file and the UniFi scraper its SHA-256 fingerprint. If the router is
  unreachable during a deploy the previous certificate is kept, and the deploy output says so, as it
  does when the certificate changed and was re-pinned; with none recorded both idle rather than hand
  the password to an unauthenticated peer. After a certificate change, re-run the role if `unifi_up`
  stays 0.
- The gateway is scraped over HTTPS with its certificate (Comcast's, for `myrouter.io`, so it does not
  name the gateway's address) pinned by SHA-256 fingerprint, computed at deploy time and recorded in
  `/opt/monitoring/gateway_tls_fingerprint`; if the gateway is unreachable during a deploy the previous
  fingerprint is kept, and the deploy output says so, as it does when the fingerprint changed and was
  re-pinned. After a certificate change (Comcast's expires yearly), re-run the role if `gateway_up`
  stays 0.

## Requirements

- Docker and Docker Compose (provided by the `docker` role).
- The Apache and DNS roles, for the `grafana.intranet.justdavis.com` name and TLS proxy.
- Vault variables (see below).

## Role Variables

`defaults/main.yml` holds only the values shared between files (paths, the service user, the Docker
network, ports, the gateway and router addresses, and the ping targets and settings) plus the image tags, so that
upgrades happen in one place; everything used once, such as alert thresholds and polling intervals, is
set in the template that uses it, with its reasoning alongside. The defaults are the production values;
in the AWS test environment the templates blank the device hosts, substitute dummy credentials, and
ping only the public anchors. The following must be set in the Ansible vault:

```yaml
vault_unifi_username: <a local, view-only account on the Dream Router, for monitoring alone>
vault_unifi_password: <its password>
vault_gateway_username: <Comcast gateway admin username>
vault_gateway_password: <Comcast gateway admin password>
vault_hue_bridge_mac: "aa:bb:cc:dd:ee:ff"
vault_hue_application_key: <created with scripts/hue_create_application_key.py>
vault_grafana_admin_password: <Grafana admin password; applied on first start only>
vault_alertmanager_slack_bot_token: <Bot User OAuth Token of the "Home Monitoring" Slack app, xoxb-...>
vault_alertmanager_discord_webhook_url: <Discord channel webhook URL>
vault_monitoring_tracked_clients:
  - mac: "aa:bb:cc:dd:ee:ff"
    name: Kitchen
    kind: homepod
    # Optional: the device's Bonjour name, when it differs from `name`.
    airplay_name: Kitchen
```

`kind` is one of `homepod`, `appletv`, `ipad`, `phone`, `laptop`, `other`, or `other_infra`. Only
`homepod` entries get AirPlay probes and HomePod alerts; phones and iPads sleep, so they are never in
loss alerts. `homepod`, `appletv` and `other_infra` devices are expected on the LAN at all times, so no
source knowing their address for three minutes is alerted on (`TrackedDeviceAddressUnknown`); use
`other_infra` for an always-on device that is none of the named kinds (the Hue bridge) and `other` for
anything that may be switched off or that rotates its address.

## Adding or Changing a Tracked Device

1. Find the device's MAC address (the UniFi app shows it; iOS devices may use a rotating private
   address per network, so prefer the Apple TV and HomePods for stable tracking).
2. Add or edit its entry in `vault_monitoring_tracked_clients`.
3. Deploy: `./ansible-playbook-wrapper site.yml --limit=eddings.justdavis.com --tags=monitoring`.

## Alerts

Alerts go to Slack and Discord. The Slack side is the "Home Monitoring" Slack app (app ID
`A0C1LFW5N9X` in the Davis Family workspace, created and installed with the Slack CLI from a manifest
requesting `chat:write` and `chat:write.public`; the manifest is kept in
`files/slack-app/manifest.json` so the app can be recreated); Alertmanager posts through the
Web API with the app's bot token into `#home-alerts` (a private channel the bot was invited to,
named by channel ID in the Alertmanager template). The bot token is on the app's settings page under
OAuth & Permissions; regenerate it there and update the vault to rotate it. The Discord side is a
channel webhook URL from Discord's channel integration settings. Thresholds are set at the top of
`templates/alerts.yml.j2` and follow common guidance: packet loss above 5%, round trip above 100 ms,
or jitter above 30 ms to the internet for 5 minutes; DOCSIS SNR below 33 dB or downstream power outside
-15 to +15 dBmV (one alert with a channel count, kept firing across the short series gaps that a
failed gateway scrape leaves); uncorrectable codewords above 1% of a channel's codewords over 15 minutes
(warning) or above 5% (critical), a share rather than a count because an OFDM channel carries ~16,000
codewords a second, and a first estimate (1% is the field rule of thumb for when calls suffer; the
worst 15 minutes of the first five days was 0.26% with nothing noticed); the
gateway reporting its Internet connection inactive for 2 minutes; HomePods off the WiFi, not answering
ping, not accepting AirPlay connections, or answering no mDNS query at all; a HomePod whose AirPlay record
can no longer be read for its playback state; a tracked device expected online at all times whose address
no source has seen for three minutes, and an address source that stops writing; the Hue exporter unable
to read the bridge for ten minutes, or the bridge calling a device's battery critical for an hour; a
HomeKit accessory that was paired in the last thirty days announcing that no controller is paired with
it; a UniFi device offline or missing from the application's list; an access point whose wireless
uplink has been on 2.4 GHz for an hour, weak for an hour, or answering ping slowly for an hour; UnPoller
going ten minutes without a fresh reading; router, access point, or gateway reboots; collectors that stop working; the WAN probe series going missing; the offsite backup
(from the `offsite_backups` role's metrics file, read by node_exporter's textfile collector): no
success for 36 hours, a failed run, or the metrics missing for an hour; and the alerting path itself:
Prometheus losing Alertmanager, or Alertmanager failing to deliver to Slack or Discord (each of which
still reaches the other). What no rule can cover is the whole stack being down at once; a dead-man's
switch to an outside heartbeat service would, and is a possible follow-up.

The downstream power rule alerts at the receiver's specified -15..+15 dBmV input range, not at the
-7..+7 dBmV ideal: this plant sits 3 to 6.5 dB above the ideal ceiling with excellent SNR and no
uncorrectable codewords, which is a data point for Comcast rather than an alert. The template states the
measured figures next to the value.

There is intentionally no "HomePod on the wrong access point" alert yet: the data is recorded first, and a
rule can be added once the dashboards show what normal looks like.

## Custom Exporters

The custom exporters live in `files/exporters/` as a uv-managed package with its own lock file and
README (what they are, why they are custom, and how to develop them). Each exporter serves
`<name>_up`, `<name>_last_success_timestamp_seconds`, `<name>_scrape_duration_seconds`, and
`<name>_consecutive_failures` at all times, plus `<name>_scrape_errors_total{stage}` to say which step
failed, and only serves device metrics from its last successful poll, so nothing goes stale silently.
An exporter whose device host variable is blank (as in the AWS test environment) serves `<name>_up 0`
and idles; the gateway and UniFi exporters do the same when no certificate fingerprint was recorded
(neither ever talks to an unauthenticated HTTPS peer). The AirPlay probe exits instead when its LAN address is not
local to the host or mDNS cannot start, since both can be transient at boot and the container's
restart policy retries.

UnPoller is not one of these: it is a third-party exporter the role runs unmodified, configured by
`templates/unpoller.conf.j2`. Its series are named `unpoller_*` and are shaped differently from the
custom exporters' in one way that matters to queries: a client's access point, channel and address are
labels, so a client that roams starts a new series. Aggregate by `mac` (and take `rate()` per series
before summing), and join to `unifi_tracked_client_info` on `mac` for the role's own names. When it
cannot reach the router it keeps answering from its last reading (see `UnPollerReadingStale`). Support
for a new UniFi Network release arrives in UnPoller's own releases, so a router update that breaks it is
fixed by bumping `monitoring_unpoller_image`.

The device address inventory (`common/device_addresses.py`) is how the probes learn each tracked
device's address. Three producers each write their own file under `/opt/monitoring/shared/device-addresses/`
and never read another's: the UniFi exporter writes the router's view (the clients it lists as connected
by WiFi or cable, where it has a live address for them), the LAN discovery exporter writes what mDNS announces and what the kernel's neighbour
table holds. Each file keeps every (device, address) pair the producer has seen with first- and
last-seen times, bounded to eight addresses per device and seven days. Consumers (the LAN discovery
exporter for the target files, the AirPlay exporter for its unicast queries) collapse at time of use:
the freshest observation within three minutes, preferring the neighbour table, then mDNS, then the
router, and nothing at all when no source is fresh. mDNS knows Apple devices by hostname only (the
AirPlay `deviceid` is not the WiFi MAC), so those observations are attributed to a
MAC through the hostname the router's directory pairs with it; the Hue bridge's `bridgeid` encodes its
MAC directly. The neighbour table is the source that stays fresh on its own, because ping_exporter's
one ping a second keeps every probed device's entry confirmed; a device no source has seen lately gets
one mDNS request and one datagram to each address it has had, never a sweep of the subnet (2.4 GHz
airtime is the scarce resource here). The host's `arp_accept` sysctl is set so a device announcing a
new lease lands in the table without being asked. Measured with the exporter running (2026-11-02, one
minute on the LAN bridge): about 60 ARP frames a minute on the whole LAN, 23 of them broadcast; eddings
itself sent about 30, of which 27 were unicast (the kernel re-validating its ping targets' entries) and
3 broadcast, none attributable to the exporter. A sweep of the /24 every poll would have added about
600 broadcasts a minute.

The Hue exporter talks to the bridge over HTTPS verified against Signify's root certificate with the
bridge id as the certificate name (the bridge's certificate has no subjectAltName, so the shared HTTP
client has an adapter that lets urllib3 match the common name). Its address comes from the device
address inventory every poll, by the bridge's MAC; with no fresh address the poll fails under the
`address` stage rather than guessing. It reads the CLIP v2 resource list in one request and the v1
configuration in another, because the Zigbee channel, its cloud links and its last software install
are only in the latter. A rejected key answers 403 on the v2 call; the v1 call would
answer 200 with the public configuration, which the parser recognises by its missing fields.

Image builds and pulls happen during Ansible deploys (handlers), never when the systemd unit starts, so
the stack restarts cleanly during a WAN outage.

## Deploying and Upgrading

- Deploy just this stack: `./ansible-playbook-wrapper site.yml --limit=eddings.justdavis.com --tags=monitoring`.
  A scoped run does not touch the Apache vhost or DNS record (those belong to the `apache` and
  `dns_server` roles); until they have been applied, reach Grafana with an SSH port forward:
  `ssh -L 3000:127.0.0.1:3000 eddings.karlanderica.justdavis.com` then `http://localhost:3000/` (use
  Chrome or Firefox; Safari rejects Grafana's secure-only cookie over plain `http://localhost`).
- Upgrade an image: bump its tag in `defaults/main.yml` and deploy; the AWS test run is the gate.
- Change a dashboard: look at it in a local Grafana of the same version before deploying, because nothing
  in the tests renders a panel, and Grafana 13 draws an empty panel (no error, no console message) for
  a timeseries whose `options.legend` is incomplete, and draws black states for a state-timeline
  coloured by thresholds or a fixed colour instead of value mappings. Six panels shipped that way and
  went unnoticed for ten days. Write the option objects the way Grafana itself writes them (edit the
  panel in the UI and copy its JSON) rather than the minimum that looks right. The local Grafana:
  `docker run --rm -p 127.0.0.1:3300:3000 -e GF_AUTH_ANONYMOUS_ENABLED=true
  -e GF_AUTH_ANONYMOUS_ORG_ROLE=Admin -v <provisioning dir>:/etc/grafana/provisioning:ro
  -v $PWD/files/grafana/dashboards:/var/lib/grafana-dashboards:ro grafana/grafana-oss:<tag>`, with a
  provisioning dir holding a file datasource provider (uid `prometheus`, URL
  `http://host.docker.internal:19090`) and a file dashboard provider for `/var/lib/grafana-dashboards`,
  and `ssh -N -L 19090:127.0.0.1:9090 eddings.justdavis.com` for real data. The file provider picks
  up edits within seconds; reload the page with a changed URL, since the browser caches the dashboard.
- Change an alert or recording rule: change its unit test in `files/prometheus/` with it, or add one.
  The role's smoke tests run them with `promtool test rules` on every run, the AWS test run included.
  The test environment deploys the alert rules without the groups for the home network's devices, so
  the smoke tests render the rules again with those groups before testing them: a device rule that
  does not parse, or does not fire when it should, fails the AWS test run and not the deploy.
- Rotate the Grafana admin password: the password file only applies on first start, so run
  `sudo docker compose exec grafana grafana cli admin reset-admin-password <new>` from
  `/opt/monitoring`.
- Delete series that tell a false story (a mislabelled metric, a dead probe target, an alert that flapped
  on a bug): do not leave them to age out, or the dashboards will mislead later. Prometheus's admin API
  is off in the deployed stack; `scripts/prometheus-admin-api.yml` turns it on for the duration of a
  cleanup, and `scripts/tsdb_cleanup_2026_09_23.py` is a worked example (one deletion per false story,
  each with its matchers and an end bound read from Prometheus itself), run from the controller with
  `uv run` over an SSH port forward so nothing is installed on eddings.

## Known Limitations

- The gateway allows a single admin session and logs every login. The exporter keeps one session alive
  and re-logs in at most every five minutes (`MONITORING_GATEWAY_RELOGIN_MIN_SECONDS` in the `.env`
  template), but using the gateway's web UI yourself will log the exporter out (and vice versa) until
  then.
- The gateway's firmware does not populate the upstream channel table and its event log has no DOCSIS
  entries, so upstream signal levels and T3/T4 timeouts are not available.
- The UniFi application has no live address for a good share of connected WiFi clients (2026-12-07: 17
  of 33), so the router source of the device address inventory covers only some devices; the neighbour
  table and mDNS cover the rest.
- UnPoller reports nothing about a wireless uplink (v5.12.0), which is why the UniFi exporter exists;
  the classic API both read is unofficial, and a UniFi update can change it.
- The passive mDNS browser can lag a device's disappearance by up to the record TTL; the active
  resolve is the signal alerts use. The `_raop._tcp` instance name carries a device-id prefix that is
  learned from passive discovery, so its resolved gauge stays 0 until the HomePod has announced once.
- A tracked device no source has seen for three minutes is not probed at all: its ping, port and
  unicast series end, `device_address_fresh` reads 0, and it comes back once any source sees it again.
  The ping and AirPlay target files keep their last contents across a stack restart, so a device that
  moved while the stack was down is probed at its old address until the first poll replaces them.
- The mDNS source is opportunistic: devices announce at start and on change, and a passive browser
  only re-queries the service pointers, so a quiet device's address record ages in the cache (the
  AirPlay exporter's own queries keep the HomePods' fresh as a side effect). The neighbour table is the
  source to rely on, and a device on 5 GHz that the wired multicast path has lost shows up there alone.
- The mDNS probes originate on the router's wired LAN port (eddings), which is the worst case for the
  multicast path to 5 GHz clients: a phone on the WiFi can list a HomePod the multicast gauge shows as
  lost. The unicast gauge tells that case from a HomePod whose AirPlay service is actually down.
- Apple does not document the AirPlay record the playback gauges are read from. Their meanings were
  worked out by observation on 2026-09-28 (the record of that session is in
  [docs/airplay-playback-state.md](docs/airplay-playback-state.md)), so a HomePod
  software update could change them without notice. If the record loses the form the state is
  read from, `airplay_playback_state_readable` goes to 0, `HomePodPlaybackStateUnreadable` fires
  after 15 minutes, and the exporter logs what it found; if only a bit's meaning changes, nothing
  says so, and `airplay_status_flags` keeps the raw value for comparison.
- HomeKit accessory presence is read passively from mDNS and lags a disappearance by up to the record's
  75-minute TTL; it starts empty after a restart, so an accessory that was already gone when the stack
  started is never listed. Only the announcement is read: what an accessory is doing (a thermostat's
  temperature, a HomePod's sensors) needs a HomeKit pairing, which Apple does not hand out.
- The Hue v1 API, deprecated by Signify, is still read for the Zigbee channel, cloud links and last
  software install, which the v2 API does not expose; a rejected key is detected by the shape of
  the v1 answer. Battery levels are reported by the bridge only when a device wakes, so they update
  sporadically.

## Troubleshooting

```bash
sudo systemctl status monitoring
sudo docker compose -f /opt/monitoring/docker-compose.yml logs --tail=100 unifi_exporter unpoller
curl -s http://127.0.0.1:9090/api/v1/targets | python3 -m json.tool | grep -E '"job"|"health"'
# The device address inventory: which source last wrote, and which tracked devices have a fresh address.
sudo ls -l /opt/monitoring/shared/device-addresses/
curl -s http://172.28.0.1:9804/metrics | grep -E '^device_address_(fresh|source)'
# The Hue bridge: which step failed, if any, and every device's Zigbee link status.
sudo docker compose -f /opt/monitoring/docker-compose.yml exec hue_exporter python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:9805/metrics').read().decode())" | grep -E '^hue_(up|scrape_errors_total|zigbee_connectivity.* 1\.0$)'
```

### Diagnostic Scripts

The scripts in `scripts/` answer questions the dashboards cannot. They run from this repository on the
controller, and nothing is installed on eddings. Each script's header (also printed by `--help`) has the
full instructions, sample output, and how to read it; this section says which one to reach for. Names
and addresses in the samples are examples, and all times are UTC.

The two that read Prometheus need an SSH port forward first, and it should be closed afterwards:

```bash
ssh -N -L 19090:127.0.0.1:9090 eddings.justdavis.com &
TUNNEL=$!
# Run the scripts, then:
kill "$TUNNEL"
```

#### `airplay_mdns_probe.py`: is a HomePod down, or has the network lost track of it?

Run it when `HomePodAirPlayServiceGone` is firing, when a phone's AirPlay picker is missing a HomePod, or
after a WiFi change to see whether it helped. It asks each HomePod for its AirPlay records by multicast
(how a phone looks for it) and by unicast (straight to its address).

```bash
ssh eddings.justdavis.com 'IPS=$(curl -s http://127.0.0.1:9090/api/v1/query \
    --data-urlencode "query=monitoring_target_info{kind=\"homepod\"}") &&
    cd /opt/monitoring &&
    sudo docker compose exec -T -e HOMEPOD_IPS="$IPS" airplay_exporter python -' \
    < roles/monitoring/scripts/airplay_mdns_probe.py
```

```text
probing from 192.0.2.2 (multicast, then unicast; multicast timeout 4 s)
Speaker-A   192.0.2.110   _airplay._tcp.local.   Speaker A   multicast: resolved in 0.4 s    unicast: answered
Speaker-B   192.0.2.212   _airplay._tcp.local.   Speaker B   multicast: NOT resolved (4 s)   unicast: answered
Speaker-C   192.0.2.214   _airplay._tcp.local.   Speaker C   multicast: NOT resolved (4 s)   unicast: NO ANSWER
```

Speaker A is fine. Speaker B is up, but multicast from the wired LAN is not reaching it; it comes back
on its own, usually within half an hour. Speaker C's AirPlay service is down: restart the HomePod.

#### `homepod_traffic.py`: how much was each HomePod downloading, and did the rate drop mid-stream?

Run it when music stuttered and you want to see the stream's rate around that time. For whether
audio was playing at all, read the HomePod dashboard's "What each HomePod is doing" panel instead.

```bash
uv run roles/monitoring/scripts/homepod_traffic.py --hours 6
uv run roles/monitoring/scripts/homepod_traffic.py --shape Speaker-A "2026-09-27 19:40" "2026-09-27 19:50"
```

```text
== download kbit/s per HomePod, 5-minute buckets at or above 40 kbit/s, 2026-09-27 14:01 to 2026-09-27 20:01 UTC
   Speaker-A          09-27 14:01 to 09-27 20:01 ~255k
   Speaker-B          09-27 16:36 to 09-27 16:36 ~73k; 09-27 17:16 to 09-27 17:16 ~54k
   Speaker-C          quiet (below 40 kbit/s throughout)

== Speaker-A: download kbit/s, 30-second samples, 2026-09-27 19:40 to 2026-09-27 19:50 UTC
   min 42  mean 65  max 99
   94 97 99 45 49 44 48 55 42 43 48 42 44 53 42 92 91 84 77 84 92
```

Each stretch is a time the HomePod downloaded at or above the threshold, with its average rate. The
second form prints one number per 30 seconds for a closer look; a drop to near zero mid-stream is a
dropout. A HomePod shown as quiet may only lack byte counts (see Known Limitations), and a stretch
above the threshold is not proof of audio: on 2026-09-28 two silent HomePods read 50 and 66 kbit/s
while their group re-formed.

#### `docsis_uncorrectables.py`: the modem lost data; did the Internet connection suffer?

Run it when a `DocsisUncorrectableCodewords*` alert fired, or when the Internet felt bad and the cable
line is a suspect, before calling Comcast.

```bash
uv run roles/monitoring/scripts/docsis_uncorrectables.py --hours 110
```

```text
== alert episodes (firing)
   09-24 23:40 to 09-25 00:08  DocsisUncorrectableCodewords channel 34
== uncorrectable codewords per channel over 110 h, as a share of that channel's codewords
   channel  34     OFDM    957 MHz      161889 uncorrectable  (0.00122 % of codewords)
== 5-minute buckets with uncorrectables (all channels summed), with WAN ping to 1.1.1.1, SNR
   09-24 23:41  +  64563 uncorrectable   WAN max loss   0.0 %  max RTT   16.7 ms   min SNR 34.4 dB
   09-24 23:46  +  99877 uncorrectable   WAN max loss   0.0 %  max RTT   16.5 ms   min SNR 34.4 dB
```

The last section is the test of whether it mattered: ping loss or a jump in round-trip time in the same
5 minutes means the connection suffered. Here the worst episode cost no ping loss.

#### `hue_create_application_key.py`: create (or re-create) the Hue bridge's application key

Run it once, from a Mac on the LAN, before the Hue exporter's first deploy, and again if the bridge is
ever factory reset. It verifies the bridge's certificate the way the exporter does, waits for the
bridge's link button, and writes the key to a file only you can read, never printing it; you paste the
file's contents into `vault_hue_application_key` yourself and remove the file. `--check` only verifies
TLS and prints the bridge id.

```bash
uv run roles/monitoring/scripts/hue_create_application_key.py --bridge 192.0.2.21
```

```text
bridge 192.0.2.21: id 001788FFFE000000, model BSB002, software 1978545030, API 1.78.0
TLS: chain verified against Signify's root; certificate names the bridge id
Press the round link button on the bridge, then press Enter here (within 30 seconds)...
key written to /Users/example/hue-application-key.txt (40 characters, mode 0600)
```

#### `tsdb_cleanup_2026_09_23.py` with `prometheus-admin-api.yml`

Deletes series that tell a false story; a worked example to copy for the next cleanup (see Deploying
and Upgrading).

#### `tsdb_cleanup_2026_10_31.py`

Deletes the series two HomePods' probes wrote while their targets were frozen on each other's
addresses (2026-10-30 to 11-01). An example of a cleanup bounded at both ends, with the devices' names
and addresses given on the command line so that they stay out of the repository.

## References

- [Prometheus](https://prometheus.io/docs/), [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/),
  [Alertmanager](https://prometheus.io/docs/alerting/latest/configuration/).
- [ping_exporter](https://github.com/czerwonk/ping_exporter), [blackbox_exporter](https://github.com/prometheus/blackbox_exporter),
  [node_exporter](https://github.com/prometheus/node_exporter).

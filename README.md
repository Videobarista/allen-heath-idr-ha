# Allen & Heath iDR for Home Assistant

[![Release](https://img.shields.io/github/v/release/Videobarista/allen-heath-idr-ha)](https://github.com/Videobarista/allen-heath-idr-ha/releases)
[![License](https://img.shields.io/github/license/Videobarista/allen-heath-idr-ha)](LICENSE)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Works with Home Assistant 2025.2+](https://img.shields.io/badge/Home%20Assistant-2025.2%2B-41BDF5)](https://www.home-assistant.io)
[![Ruff](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/hassfest.yml)
[![HACS Validate](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/codeql.yml)
[![Tests](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/tests.yml)
[![Local only](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/allen-heath-idr-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fallen-heath-idr-ha%2Fmain%2Fcustom_components%2Fallen_heath_idr%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![Aligned with the Home Assistant quality scale: Bronze](https://img.shields.io/badge/HA%20quality%20scale-Bronze%20(aligned)-cd7f32)](custom_components/allen_heath_idr/quality_scale.yaml)

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=allen-heath-idr-ha&category=integration)

A local-polling Home Assistant integration for the Allen & Heath iDR-4 / iDR-8
audio mix processor, controlled over its Telnet protocol (TCP port 23). No
cloud, no app, no third-party server.

Not affiliated with or endorsed by Allen & Heath. "Allen & Heath" and "iDR"
are trademarks of their respective owner.

## Status

| Version | Notes |
|---|---|
| 1.7.1 | Maintenance only, nothing changes in Home Assistant: the automated tests now run on Home Assistant 2026.12 and the code style check uses a fixed version. |
| 1.7.0 | Finds your iDR: "Add integration" lists the iDRs on your network, and Home Assistant offers one by itself when it sees it (DHCP). A configured iDR is followed to its new IP address. New entries are called "Foyer" again instead of "Unit Name : Foyer". Changing the address or password reconnects once instead of twice. Needs Home Assistant 2025.2 or later. |
| 1.5.0 | The device page now shows the iDR's MAC address and has an "IP address" sensor; the exact model (iDR4/iDR8) is also right when Home Assistant started while the unit was off. New automated "Local only" check and IoT class badge. |
| 1.4.2 | The Telnet session to the iDR is now closed gracefully when Home Assistant stops, instead of being cut off when the process exits. |
| 1.4.1 | Clearer connection error messages: a timeout now reads "timed out" instead of ending in an empty colon. |
| 1.4.0 | Security hardening: stricter input checks (host, port, password, service gains), defensive handling of malformed or oversized replies from the device, automatic poll pacing for very large matrices, least-privilege CI with pinned actions. No change in normal behavior. |
| 1.3.0 | Clearer device page: "Active preset" at the top, crosspoints moved to the Configuration section; entities left behind by older versions (or by lowering channel counts in the options) are cleaned up automatically; restored the "Unit name" diagnostic sensor. |
| 1.2.1 | A switched-off iDR no longer writes an error to the Home Assistant log: going offline and coming back are logged once each, at info level. |
| 1.2.0 | Setup no longer fails when the iDR is switched off at startup (it's assumed to simply be offline and polling keeps retrying); aligned the integration with the Home Assistant quality scale Bronze tier (tests, `quality_scale.yaml`). |
| 1.1.2 | Friendlier, specific error message when the iDR can't be reached. |
| 1.1.1 | Fixed `set_crosspoint` after a Home Assistant breaking change removed device filters from service targets; the service now targets entities (a device pick still works, HA expands it automatically). |
| 1.1.0 | Added the `set_crosspoint` service for scripting a single crosspoint without needing its entities enabled. |
| 1.0.0 | Added an "Integration version" diagnostic sensor; crosspoint matrix support (optional, off by default) with configurable channel counts, groups and poll interval. |
| 0.2.0 | Gain, mute and preset control. |
| 0.1.0 | Initial release: read-only sensors. |

## Requirements

- An iDR-4 or iDR-8 running firmware **V3.50 or later** (the Telnet control
  protocol was introduced in that version).
- The iDR's Telnet port (23) reachable from Home Assistant. There's no way to
  check the firmware version over Telnet itself — if nothing responds, try
  updating the unit's firmware first.

## Installation

### HACS (custom repository)

1. HACS → the **⋮** menu (top right) → **Custom repositories**.
2. Add `https://github.com/Videobarista/allen-heath-idr-ha`, category **Integration**.
3. Find "Allen & Heath iDR" in HACS and install it.
4. Restart Home Assistant.

Or use the badge above ("Open in HACS") to jump straight to adding the
repository.

### Manual

Copy `custom_components/allen_heath_idr` into your Home Assistant `config/custom_components/` folder and restart.

## Configuration

Go to **Settings → Devices & Services → Add Integration → "Allen & Heath iDR"**.
Home Assistant takes a few seconds to look for iDRs on its own network and
lists what it finds, so usually you only have to click **Submit**. You can
always type an address yourself:

- **Host** — the iDR's IP address or hostname.
- **Port** — 23, unless you've changed it on the unit.
- **Password** — only if a Telnet password is set on the unit. Printable
  ASCII only (letters, digits, common symbols): that's all the iDR's Telnet
  protocol can carry.

### Finding an iDR

An iDR is recognised by its MAC address, which starts with `00:04:C4` (you'll
find it on the unit under menu *8.4*). There are two ways:

- **When you add the integration**, Home Assistant searches its own network.
  This finds every iDR on the same subnet that is switched on, also one with a
  fixed IP address.
- **Automatically**: the iDR appears under **Settings → Devices & Services →
  Discovered**. Home Assistant only notices it when at least one of these is
  true:
  - the iDR asks the router for an address: DHCP is on (menu *5.1*) and the
    unit is switched on while Home Assistant is running, on the same subnet;
  - your router or DNS server has a name for the iDR's address, on the same
    subnet (checked every hour);
  - a router integration in Home Assistant lists the iDR as a connected device.

Other Allen & Heath products can have a MAC address in the same range. So
before anything is offered, the integration briefly connects to the device on
port 23 to check that it really is an iDR-4 or iDR-8. For an automatic
discovery it tries up to four times in a little over half a minute, as the iDR
may still be starting up. Anything else is left alone.

An iDR you've already added isn't offered again. Instead, when Home Assistant
notices that it has another IP address, the integration follows by itself. If
you entered a host name, that is kept.

### Options

After adding the integration, open its entry and click **Configure** to set:

| Option | Default | What it does |
|---|---|---|
| Number of input channels | 8 | How many of the 16 possible inputs to expose. |
| Number of output channels | 8 | How many of the 16 possible outputs to expose. |
| Expose groups | Off | Adds 16 entities (8 input + 8 output group gains). |
| Expose crosspoints | Off | Adds a gain **and** a mute entity for every input/output pair — see below before turning this on. |
| Poll interval | 10s | How often to poll. Lower reacts faster but puts more load on the iDR's single Telnet connection. With very large matrices the integration raises this automatically (see below). |

Most Home Assistant users don't expect an integration to have an options
step at all — if **Configure** isn't greyed out on the integration's card,
that's where these live.

**Crosspoints adds a lot of entities, on purpose.** Every input/output pair
gets its own gain and mute entity (inputs × outputs × 2), because that's
what it takes to control a true mixing matrix (see below). Some examples:

| Inputs × outputs | Groups | Crosspoints | Entities |
|---|---|---|---|
| 8 × 8 | off | off | 37 (the default) |
| 8 × 8 | on | on | 181 |
| 16 × 16 | off | off | 69 |
| 16 × 16 | on | on | 597 |

If you only need to script one or two crosspoints, the `set_crosspoint`
service (below) does that without turning this option on at all.

**Poll pacing.** Every value is read with its own Telnet command, one at a
time. So the iDR is never kept busy non-stop, the poll interval is never
shorter than about twice the time a full poll takes: 16 × 16 with
crosspoints (~580 commands) polls at most every 24 s, even if you set 2 s.
At the default 8 × 8 nothing changes. Changes you make from Home Assistant
are still sent immediately.

## Entities

On the device page they're grouped like this (Home Assistant always sorts
alphabetically within each section):

- **Controls**: Active preset, then per input its gain and mute, the
  input/output groups (if enabled), then per output its gain and mute.
- **Configuration**: the crosspoints (if enabled) — one gain and one mute per
  input/output pair. They live here so the main controls stay short and easy
  to find; they work exactly the same.
- **Diagnostic**: unit name, IP address, response time, integration version.

The **Device info** card on the same page shows the model (iDR4 or iDR8) and
the MAC address. Home Assistant has no field for an IP address there, which is
why that one is a diagnostic sensor.

The iDR's Telnet protocol can't report the MAC address, so the integration
looks it up in the network table (ARP cache) of the machine Home Assistant runs
on, right after connecting. That only works when both are in the same subnet:
with the iDR in another VLAN, behind a router, no MAC address is shown.
Controlling the iDR works the same, but it can't be found by searching then.

When you lower the channel counts or switch crosspoints/groups off in the
options, the entities that are no longer needed are removed automatically.

### Gain values

The iDR reports an "off" channel as `-Inf`, which isn't a normal dB value, so
each gain number's range includes one extra step below its real minimum,
reserved as the off position — move the slider all the way down (or set it
to that value) to turn the channel off, same as the unit's own front panel.
Each gain entity also exposes an `off` attribute if you'd rather check that
in a template or automation than compare numbers.

### Why a gain and mute per crosspoint, not one dropdown?

A routing matrix (like a video router) sends one input to an output at a
time, so a dropdown per output makes sense there. The iDR's matrix is a true
*mixer*: several inputs can be summed into one output simultaneously, each at
its own independent level. That needs a value per input/output pair, not a
single selection — which is why crosspoints are exposed as individual gain
and mute entities rather than one entity per output.

## Services

### `allen_heath_idr.set_crosspoint`

Sets the gain and/or mute state of a single crosspoint, even if crosspoint
entities aren't enabled in the integration's options. Useful for scripting a
handful of crosspoints without the full entity count above.

```yaml
action: allen_heath_idr.set_crosspoint
target:
  device_id: <your iDR device>
data:
  input: 1
  output: 3
  gain: -6.0
  mute: false
```

`gain` accepts a dB value or `"-Inf"` / `"off"`. At least one of `gain` or
`mute` is required.

## Offline behavior

The integration is built to assume the iDR can simply be switched off —
whether at the wall, or via a mains/NET IO control — and treats that as a
normal state, not a setup failure:

- Setting up the integration (including after a Home Assistant restart)
  **always succeeds**, even if the iDR doesn't respond at that moment.
- While unreachable, its entities show as **unavailable** rather than the
  integration failing to load. Only the IP address stays visible, so you can
  still see where the iDR is supposed to be.
- Polling keeps retrying in the background on the normal interval, and
  everything comes back automatically once the unit powers back on — no
  reload needed.
- Nothing is logged as an error. Going offline and coming back are each
  logged once, at info level; genuine protocol problems (a unit that
  answers with something unexpected) are still logged as errors.

The one exception is the very first time you add the integration: the setup
wizard does need to reach the iDR once, to read its name and model.

## Good to know

- The iDR only ever has **one** Telnet command in flight — sending a second
  before the first reply arrives gets a "Buffer Overrun" error back. This
  integration serializes every read and write through a single connection,
  so it won't trip that itself, but a very short poll interval combined with
  a lot of manual changes at the same time could still be slow to catch up.
- Recalling a preset can change many gains and mutes at once, so the
  integration re-reads everything right after a recall rather than waiting
  for the next scheduled poll.
- The Telnet connection is unencrypted, and a configured password is sent in
  plain text — this is a limitation of the iDR's own protocol, not something
  this integration can change. See [Security](#security) below.
- Password handling has not been verified against a real password-protected
  unit (the protocol document is slightly ambiguous about the exact bytes
  sent on a wrong password); if you hit trouble here, please open an issue
  with what you saw.
- The iDR's firmware version isn't available over Telnet, so there's no
  sensor for it — only this integration's own version (see the "Integration
  version" diagnostic sensor).

## Security

What the integration does to protect itself and the device:

- It opens **no ports** of its own (no webhooks, no listeners): it only makes
  one outgoing TCP connection to the iDR on port 23, and keeps it open.
  Only while you're adding an iDR does it look around on your own network, see
  [Local only](#local-only).
- Nothing you type ends up as raw text in a device command. Commands are
  built from fixed words and numbers only; the password is limited to
  printable ASCII so it can never smuggle in a line break and a second
  command.
- Every value is range-checked before it's sent (gains, channels, presets,
  port), and everything the device sends back is treated as untrusted:
  replies have a size limit and a timeout, text is stripped of control
  characters, and a garbled reply just drops and reopens the connection.
- One command at a time, with automatic poll pacing, so the iDR is never
  flooded. While it's offline, it's retried once per poll interval.
- The password is stored the way Home Assistant stores all integration
  credentials, and is never written to the log.

What only your network can do — Telnet has no encryption, so anyone who
can reach port 23 can control the unit:

- Put the iDR in a separate **AV/control VLAN**.
- Firewall: allow **only your Home Assistant host → iDR, TCP 23**, plus the
  PC running Allen & Heath's own iDR software → the iDR. Block everything
  else to the iDR, and give the iDR **no internet access**.
- Set a Telnet password on the unit. It travels unencrypted, but it still
  stops casual access from elsewhere on that network.
- Not sure which ports your unit exposes? A scan from a trusted machine
  (for example `nmap -p- <iDR-address>`) shows what to allow and block.

Security issues can be reported privately, see [SECURITY.md](SECURITY.md).

## Local only

The integration only talks to your iDR, never to the internet or any other
service. Two automated checks back the **Local only** badge:

- `scripts/check_local_only.py` (the badge's own workflow) reads the manifest
  and the code: local IoT class, no cloud or webhook, no extra Python
  packages, no listeners, no HTTP client at all, connections only from
  `client.py` and `search.py`, and no hard-coded internet addresses.
- The tests run the integration against a fake iDR, record every connection
  it opens during the config flow, setup, polling and commands, and check that
  all of them go to the host and port you entered, to the discovered Allen &
  Heath device being checked or, while searching, to Home Assistant's own
  private network.

**The search** runs only when you open **Add integration**. Each address in
Home Assistant's own private IPv4 network (at most 512) gets one connection
attempt on port 9, which nothing uses, and no data is sent. That's enough for
the system to learn the MAC addresses, and only Allen & Heath devices are then
contacted. Automatic discovery is done by Home Assistant's own DHCP
integration; it scans nothing for this integration.

The **IoT class** badge shows what the manifest declares: `local_polling`. The
iDR doesn't announce changes by itself, so Home Assistant asks for them over
your local network, every 10 seconds by default. Changes you make from Home
Assistant are sent immediately.

This covers the integration itself; what Home Assistant does (for example its
optional analytics) is up to your Home Assistant settings.

## Quality scale

This integration aims to stay aligned with the Home Assistant quality scale,
**Bronze** tier — see [`quality_scale.yaml`](custom_components/allen_heath_idr/quality_scale.yaml)
for the checklist and the one deliberate exception (setup doesn't fail when
the device is offline, by design — see "Offline behavior" above). This is a
self-assessment: Home Assistant only officially grades core integrations, so
nothing here is an official rating. Higher tiers aren't a current goal.

## Troubleshooting

Enable debug logging in `configuration.yaml`:

```yaml
logger:
  default: info
  logs:
    custom_components.allen_heath_idr: debug
```

## Removing the integration

**Settings → Devices & Services → Allen & Heath iDR → ⋮ → Delete.** This
only removes the integration and its entities from Home Assistant; it has no
effect on the iDR unit itself.

## Brand

`Brand/` contains a generic, self-drawn icon — not Allen & Heath's own logo,
for copyright reasons. See [`Brand/README.md`](Brand/README.md).

## License

MIT — see [LICENSE](LICENSE).

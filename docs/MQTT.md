# MQTT integration (OpenHAB / Mosquitto)

The clock can connect to an MQTT broker, accept the same commands as the HTTP API, and publish its settings
so OpenHAB (or anything else) always shows the real values. It is **off unless `NIXIE_MQTT_HOST` is set**, and
it never stops the clock: a missing library, an unreachable broker or a bad message is logged and ignored. The
clock keeps retrying the broker in the background.

Code: `nixie_mqtt.py` (bridge) and the `submitCommand` / `publishState` / `startMqtt` functions in
`clock_queue.py`. The HTTP API and MQTT share the same validators, so both accept exactly the same values.

## Install and configure

```sh
sudo apt-get install python3-paho-mqtt     # or: pip3 install paho-mqtt (1.x and 2.x both work)
```

Settings are environment variables (credentials are never stored in the repo):

| Variable | Default | Meaning |
|----------|---------|---------|
| `NIXIE_MQTT_HOST` | *(unset = MQTT off)* | Broker hostname or IP |
| `NIXIE_MQTT_PORT` | `1883` | Broker port |
| `NIXIE_MQTT_USER` / `NIXIE_MQTT_PASSWORD` | none | Broker login |
| `NIXIE_MQTT_BASE` | `nixieclock` | Topic prefix (change it to run several clocks) |
| `NIXIE_MQTT_CLIENT_ID` | `nixieclock` | Must be unique per client on the broker |

Don't put the password straight in `rc.local` (world-readable). Keep it in a root-only file instead:

```sh
sudo sh -c 'umask 077; cat > /etc/nixieclock.env' <<'EOT'
NIXIE_MQTT_HOST=mosquitto.local
NIXIE_MQTT_USER=nixieclock
NIXIE_MQTT_PASSWORD=change-me
EOT
```
and in `/etc/rc.local`:
```sh
( set -a; . /etc/nixieclock.env; set +a; exec python3 /home/jon/NixieClock/clock_queue.py ) &
```

On Mosquitto, create the login with `mosquitto_passwd -c /etc/mosquitto/passwd nixieclock`. If you use ACLs, the
clock needs **read** on `<base>/+/set` and `<base>/+/+/set` (the second covers the delays and the solar figure), and
**write** on its state topics. For a clock with the default base:

```
user nixieclock
topic read nixieclock/+/set
topic read nixieclock/+/+/set
topic write nixieclock/+
topic write nixieclock/delay/+
```

TLS is not supported yet (plain MQTT on the LAN).

## Topics

`<base>` is `nixieclock` by default. Payloads are plain text.

**Commands (you publish; do not retain them)**

| Topic | Payload |
|-------|---------|
| `<base>/scene/set` | scene name, see [SCENES.md](SCENES.md) |
| `<base>/colour/set` | `h,s,b` (h 0-360, s and b 0-100) or `RRGGBB`, `#` optional |
| `<base>/brightness/set` | `0`-`100`; `ON` = 100, `OFF` = 0. Scales every scene and alert |
| `<base>/speed/set` | `10`-`400` %; 100 = as designed |
| `<base>/hourly_sweep/set` | `ON` / `OFF` |
| `<base>/alert/set` | alert name, or `off` to cancel |
| `<base>/solar/surplus/set` | watts, negative = importing: `1234`, `-250`, `1234 W`, `1.2 kW` |
| `<base>/delay/<on\|off>/set` | seconds, `on`: 0.001-0.05, `off`: 0-0.1 |
| `<base>/mode/set` | `normal` or `lowpower` |

**State (the clock publishes, retained, QoS 1)**

| Topic | Payload |
|-------|---------|
| `<base>/status` | `online` / `offline`. `offline` is the broker's last-will message, so it also fires if the Pi loses power or the network |
| `<base>/scene` | scene name |
| `<base>/scenes` | the available scenes, comma-separated |
| `<base>/colour` | `h,s,b`, whole numbers |
| `<base>/brightness` | `0`-`100` |
| `<base>/speed` | `10`-`400` |
| `<base>/hourly_sweep` | `ON` / `OFF` |
| `<base>/delay/<on\|off>` | seconds |
| `<base>/mode` | `normal` / `lowpower` |

Alerts and the solar figure have no state topic.

State is published on every connect and after the queued commands are applied (whether they came from MQTT or HTTP), and
the clock restores its saved settings on boot (see [persisted state](ARCHITECTURE.md#persisted-state)), so
OpenHAB is correct after a restart of either side.

Behaviour worth knowing:
- **Retained commands are ignored**, otherwise the broker would replay an old command every time the clock
  reconnects. Make sure your OpenHAB command topics are not retained (the default). This includes the solar figure:
  after a restart the `solar` scene shows "no data" until the next reading.
- **An invalid command** (out of range, unknown name, queue full) is logged and the clock re-publishes its real
  state, so a UI that showed the rejected value snaps back.
- In `lowpower` the backlight is off, but settings are still accepted and published.

Quick test from a shell:
```sh
mosquitto_sub -h mosquitto.local -u nixieclock -P ... -t 'nixieclock/#' -v
mosquitto_pub -h mosquitto.local -u nixieclock -P ... -t nixieclock/scene/set -m ocean
```

## OpenHAB

Sample files, using the MQTT binding's Generic MQTT Thing:

- [`openhab/nixieclock.things`](openhab/nixieclock.things)
- [`openhab/nixieclock.items`](openhab/nixieclock.items)

They assume an existing broker bridge with UID `mqtt:broker:mosquitto`; change that to yours. The Thing uses
`<base>/status` as its availability topic, so it shows OFFLINE in OpenHAB when the clock is down.

> These samples follow the [MQTT binding documentation](https://www.openhab.org/addons/bindings/mqtt/) and the
> [profile documentation](https://www.openhab.org/docs/configuration/items.html#profiles) but
> have **not been run against a live OpenHAB instance**. Syntax differs slightly between OpenHAB versions
> (and UI/YAML configuration is an alternative), so expect to adjust. The topics themselves are tested.

Notes on the samples:

- **Colour.** The `color` channel sends `h,s,b`. Sending `OFF` or `ON` to the Color item sets that colour's own
  brightness to 0 or 100; to dim the clock, use the brightness item.
- **Solar surplus.** Link your existing surplus item to the `surplus` channel with `profile="system:follow"`, as shown
  in the items file; no rule is needed. The clock takes a plain number or a value with `W` or `kW`, so it should not
  matter whether openHAB adds the unit. Other units are rejected. If your item counts import as positive, you need a
  rule or a transformation to change the sign.
- **Stale readings.** The clock shows "no data" after 10 minutes without a reading. If your source only updates the
  item when the value changes, resend it from a timed rule.

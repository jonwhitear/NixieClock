# Architecture

The deployed program is `clock_queue.py` (single file, Python 2/3 compatible, run as root on a Raspberry Pi
because it drives GPIO directly).

This describes the program for the **PCB v2** hardware (`Hardware/pcb-v2`).

## Hardware model

A 6-tube nixie clock, **multiplexed** as three tube pairs. All numbers are **BCM** GPIO numbers.

| Role | Pins (A, B, C, D) | Tubes driven |
|------|-------------------|--------------|
| Driver 0 (BCD decoder) | 20, 16, 26, 21 | seconds (units / tens) |
| Driver 1 (BCD decoder) | 25, 24, 9, 8   | minutes (units / tens) |
| Driver 2 (BCD decoder) | 4, 2, 3, 15    | hours (units / tens) |

- Each driver is a BCD-to-decimal chip: pins A-D carry the digit in binary (A is the **most** significant bit
  in `Driver.setDigit`, so 9 = `1,0,0,1`). BCD `1,1,1,1` is out of range, so the tube shows nothing (blank).
- Each driver feeds **two** tubes. A tube lights only while its anode is switched on:
  - anode pin **23** enables the *units* tube of each pair (S, M, H)
  - anode pin **18** enables the *tens* tube of each pair
- High voltage enable: pin **19**, high = on. It is switched on at startup, once the anodes are off. A pull-down on the
  board turns the high voltage off when the pin is released (program exit, or before the Pi has booted).
- Backlight: six addressable LEDs, one under each tube, in one chain on pin **10** (SPI MOSI). The first LED in the
  chain is under the leftmost (tens of hours) tube. See *Pi setup* and *Backlight* below.

## Pi setup

In `/boot/firmware/config.txt` (`/boot/config.txt` on older releases):

```
dtparam=spi=on
dtoverlay=spi0-0cs,no_miso
```

The overlay matters: without it SPI also claims GPIO 7, 8 and 9, and GPIO 8 and 9 are inputs of the minutes driver.
GPIO 2 and 3 are the I2C pins and GPIO 14/15 the serial port, so **disable I2C and the serial console** (`raspi-config`).
Python needs `spidev` as well as `RPi.GPIO` and Flask.

## Startup sweep

On boot, before the threads and the web/MQTT interfaces start, every tube is stepped through 0-9 (0.5 s per
digit, 5 s total). This is intentional: it is a lamp test, and it exercises every digit on every tube. The
side effect is that the clock shows no time, and accepts no HTTP/MQTT commands, for those first ~5 seconds.

## Display multiplexing

`displayDigits(d1..d6, on_delay, off_delay)` takes the digits left to right (HH MM SS) and does one frame:

1. put units digits on the drivers, anode 23 on for `on_delay`, off, wait `off_delay`
2. put tens digits on the drivers, anode 18 on for `on_delay`, off, wait `off_delay`

It is called in a tight loop, so brightness is set by the duty of `on_delay` vs `off_delay`
(defaults 0.01 / 0). Longer `off_delay` = dimmer (and lower power).

## Threads

| Thread | Job |
|--------|-----|
| main | startup digit sweep 0-9, starts the threads below, then runs the Flask API (blocking, built by `create_app()`) |
| `varThread` | every 0.1 s: reads the clock into the global digit variables, and **drains `CommandQueue`** via `applyCommand()`, then saves and publishes once |
| `displayThread` | loops forever on `displayDigits`; during `second == 30` runs a 1 s random-digit "anti-poisoning" effect |
| `backlightThread` | 25 times a second (`LED_FPS`) renders a frame and writes it to the LEDs if it changed, and once a second regardless |

The clock's state is in module globals; the backlight's is in `lights`, a `backlight.Engine` with its own lock.
The API validates each request and puts a `(type, key, value)` tuple on `CommandQueue` (max 10 items); `varThread`
applies it. The exceptions are alerts and the solar figure, which go straight to the engine: every queued command
writes to the SD card and republishes state.

Command tuples: `('mode', 'lowpower'|'normal', 0)`, `('delay', 'on'|'off', float)`, and `(name, None, value)` for
`scene`, `colour` (an `(h, s, b)` tuple), `brightness`, `speed` and `hourly_sweep` (a bool).

Modes: `normal` (on 0.01 / off 0) and `lowpower` (on 0.005 / off 0.005, backlight off). Backlight settings changed
in `lowpower` show on return to `normal`.

## Backlight

`backlight.py` holds the effects, scenes, alerts and settings, and knows nothing about hardware, so it can be tested
and previewed (`tools/preview_backlight.py`) anywhere. `Engine.render()` returns six colours; `Backlight.show()` in
`clock_queue.py` applies gamma correction (`backlight.GAMMA`) and encodes them for SPI. Scenes and alerts are defined
in `scenes.json`, plus the optional `nixieclock_scenes.json`: see [SCENES.md](SCENES.md).

## MQTT

Optional, enabled by `NIXIE_MQTT_HOST`. `nixie_mqtt.MqttBridge` runs paho's own network thread: it turns incoming
`.../set` messages into `submitCommand()` calls (same validation and the same `CommandQueue` as the HTTP API)
and `varThread` calls `publishState()` after applying commands. See [MQTT.md](MQTT.md).

## Persisted state

After applying commands `varThread` writes the settings to a JSON file, and `loadState()` reads it at startup
(before the digit sweep), so a reboot or power cut keeps your scene, colour and other settings.

- File: `nixieclock_state.json` next to `clock_queue.py` (git-ignored); override with `NIXIE_STATE_FILE`.
  The service runs as root, so that directory must be writable by it.
- Contents: `mode`, `scene`, `colour` (`h,s,b`), `brightness`, `speed`, `hourly_sweep`, `on_delay`, `off_delay`.
  Alerts and the solar figure are never saved.
- Writes are atomic (temp file, `fsync`, rename) so a power cut mid-write can't corrupt it. A failed write
  is logged and ignored; it never stops the clock.
- On load every value is checked; a missing, unreadable or invalid file/value falls back to the default, and a saved
  scene that no longer exists becomes `solid`. Delete the file to reset to defaults.
- Commands waiting together are saved once, so SD-card wear is negligible.

## Time

`datetime.datetime.now()` is local system time; set the Pi's timezone with `raspi-config`.

## Known issues

Fixed (see git history; covered by `tests/test_clock_queue.py` where it can be tested off the Pi):

1. Ctrl-C did not stop the threads (`exitflag` was a local in `main()`). Now a `threading.Event`
   (`exit_event`); `main()` always sets it, joins the threads and cleans up GPIO.
2. A full command queue left `lock` held forever and wedged `varThread`. The lock is gone: `queue.Queue` is
   already thread safe and the API uses `put_nowait`.
3. `/delay` only matched values with a decimal point and had no range check. It now accepts `0` or `0.002`
   and rejects out-of-range or non-numeric values with 400 (on: 0.001-0.05 s, off: 0-0.1 s).
4. Error codes: bad input is 400 (including an invalid mode, which used to return a 500); a full queue is 503.
5. `varThread` held a lock (and printed) for its whole loop body; no lock now.
6. The random-digit effect now runs once per minute at :30 instead of re-triggering on stale time.
7. Digits are ints (`//`) rather than floats.
11. Leaving `lowpower` brings the backlight back instead of leaving it off.
12. Settings are remembered across restarts (see *Persisted state*).
13. The API host/port can be set with `NIXIE_HOST` / `NIXIE_PORT` (defaults `0.0.0.0` / `5000`).

Still open:

9. The API is unauthenticated. Mitigation only: bind to localhost or put it behind a firewall/reverse proxy.
   It also uses Flask's development server.

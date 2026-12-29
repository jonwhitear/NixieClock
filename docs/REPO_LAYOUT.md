# Repository layout

```
clock_queue.py     The current, deployed clock (what rc.local runs).  <- the only "real" program
nixie_mqtt.py      Optional MQTT bridge used by clock_queue.py (see docs/MQTT.md)
tools/             Standalone hardware test / experiment scripts (run with sudo on the Pi)
tests/             Unit tests (fake RPi.GPIO, run anywhere): python3 -m unittest discover -s tests -v  (needs flask)
archive/           Earlier iterations of the clock, kept for history only
docs/              This documentation (docs/openhab/ has sample OpenHAB .things / .items)
vendor/            Third-party code, kept locally for reference. IGNORED BY GIT, never commit it.
```

## tools/

These were written for the v1 wiring. Don't run them on a PCB v2 clock.

| File | Purpose |
|------|---------|
| `pins.py` | Both anodes on; counts 0-9 (1 s each) on the pins 24, 8, 7, 25 (the seconds driver, but in a different A-D order than `clock_queue.py` uses) |
| `anodes.py` | Alternates anode 2 / anode 3 each second, to check which tube of a pair each anode drives |
| `cycle.py` | Same 0-9 count, on pins 6, 13, 19, 26 (the hours driver, again a different A-D order) |
| `clock_test_digits.py` | Python 2 digit test for the three drivers / two anodes |
| `fade.py`, `colours.py`, `rgb.py` | PWM / RGB backlight experiments (adapted from Jeff Geerling, 2015) |
| `rotary.py`, `rotary_led.py` | Rotary encoder via `gaugette` (WiringPi pin numbering). Need `PYTHONPATH=vendor` |
| `rotary2.py` | Rotary encoder class on RPi.GPIO (m0xpd) |
| `hello-flask.py` | Flask smoke test on port 80 |

All of these set GPIO 0-26 to outputs (low) first. Most are Python 2 (`print x`). Their A-D pin orders differ from `clock_queue.py`, so they probably predate the final wiring; treat `clock_queue.py` as authoritative.

## archive/ (oldest to newest)

| File | Was |
|------|-----|
| `clock_v1_a.py`, `clock_v1_b.py` | First clock, no threads, no API (they differ only in whitespace; `_a` mixes tabs and spaces) |
| `clock_v2_threads.py` | Adds threads and the Flask API (formerly `clock.py`) |
| `clock_v3_flask_factory.py` | Reworks the API into a `create_app()` factory (formerly `clock_app.py`) |
| `clock_queue_2019.py` | Command-queue design, predecessor of the current `clock_queue.py` (formerly `clock_queue copy.py`) |

## vendor/ (not ours)

`RPi.GPIO-0.5.11` (and its tarball), `WiringPi2-Python`, `wiringPi`, `py-gaugette`, plus a `gaugette`
symlink into `py-gaugette`. On the Pi, install these with apt/pip instead of using these copies.

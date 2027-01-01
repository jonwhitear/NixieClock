# Repository layout

```
clock_queue.py     The current, deployed clock (what the service runs).  <- the only "real" program
nixie_mqtt.py      Optional MQTT bridge used by clock_queue.py (see docs/MQTT.md)
backlight.py       Backlight effects and scenes used by clock_queue.py (see docs/SCENES.md)
scenes.json        The shipped scenes and alerts. Your own go in nixieclock_scenes.json (ignored by git)
tools/             preview_backlight.py plays a scene in the terminal (no hardware needed)
tests/             Unit tests (fake RPi.GPIO, run anywhere): python3 -m unittest discover -s tests -v  (needs flask)
nixieclock.service systemd unit that starts the clock at boot (see README.md)
Hardware/          Board designs: pcb-v2/ (current) and v1/ (the original)
archive/           Earlier iterations of the clock, kept for history only
docs/              This documentation (docs/openhab/ has sample OpenHAB .things / .items)
vendor/            Third-party code, kept locally for reference. IGNORED BY GIT, never commit it.
```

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

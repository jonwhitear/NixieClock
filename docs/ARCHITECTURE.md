# Architecture

The deployed program is `clock_queue.py` (single file, Python 2/3 compatible, run as root on a Raspberry Pi
because it drives GPIO directly).

This describes the program for the **PCB v2** hardware (`Hardware/pcb-v2`). The v1 board is wired differently and needs
the version of `clock_queue.py` from before this change.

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
- Backlight: six addressable LEDs in one chain on pin **10** (SPI MOSI). See *Pi setup* below.

## Pi setup

In `/boot/firmware/config.txt` (`/boot/config.txt` on older releases):

```
dtparam=spi=on
dtoverlay=spi0-0cs,no_miso
```

The overlay matters: without it SPI also claims GPIO 7, 8 and 9, and GPIO 8 and 9 are inputs of the minutes driver.
GPIO 2 and 3 are the I2C pins and GPIO 14/15 the serial port, so **disable I2C and the serial console** (`raspi-config`).
Python needs `spidev` as well as `RPi.GPIO` and Flask.

## Display multiplexing

`displayDigits(d1..d6, on_delay, off_delay)` takes the digits left to right (HH MM SS) and does one frame:

1. put units digits on the drivers, anode 23 on for `on_delay`, off, wait `off_delay`
2. put tens digits on the drivers, anode 18 on for `on_delay`, off, wait `off_delay`

It is called in a tight loop, so brightness is set by the duty of `on_delay` vs `off_delay`
(defaults 0.01 / 0). Longer `off_delay` = dimmer (and lower power).

## Threads

| Thread | Job |
|--------|-----|
| main | startup digit sweep 0-9, starts the threads below, then runs the Flask API (blocking) |
| `varThread` | every 0.1 s: reads the clock into the global digit variables, and **drains `CommandQueue`** (the only place state is changed by API commands) |
| `displayThread` | loops forever on `displayDigits`; during `second == 30` runs a 1 s random-digit "anti-poisoning" effect |
| `backlightThread` | once a second sends the global brightness values to all six LEDs |

State is shared through module globals. The API never changes state directly: it validates the request and
puts a `(type, key, value)` tuple on `CommandQueue` (max 10 items); `varThread` applies it.

Command tuples: `('mode', 'lowpower'|'normal', 0)`, `('dutycycle', colour, 0-100)`, `('delay', 'on'|'off', float)`.

Modes: `normal` (on 0.01 / off 0) and `lowpower` (on 0.005 / off 0.005, backlight forced to 0, duty-cycle
commands ignored until back in `normal`). Switching back to `normal` does **not** restore the previous
backlight colour.

## Time

`datetime.datetime.now()` is local system time; set the Pi's timezone with `raspi-config`.

## Known issues (found while documenting; not fixed)

1. `exitflag` is assigned in `main()` without `global`, so Ctrl-C never actually stops the threads
   (`join()` hangs or the threads keep running).
2. `/mode` and `/delay`: on error paths `abort()` is raised **while holding `lock`** (and in `putmode` the
   release comes after the `abort`), so a full queue leaves the lock held forever and wedges `varThread`.
   Same for `putdutycycle` with a full queue.
3. `/delay/<type>/<float:delay>` only matches values containing a decimal point (`0.01`, not `1`), and has
   no range check, so a large `off_delay` can freeze the display.
4. Full-queue and bad-input errors return 404 (queue full should be 503/429; bad type is 400/404).
5. `varThread` holds `lock` for the whole loop body including `print`s; the lock is also used by Flask threads.
6. `randomiser()` re-triggers for every frame while `second == 30` (harmless, it just repeats).
7. `tenshours` etc. are floats (`/` division); works because BCD compares `1.0 == 1`, but use `//`.
8. State is lost on restart (no persisted colour/brightness); startup does a 5 s digit sweep.
9. The API is unauthenticated and bound to `0.0.0.0`.
10. The scripts in `tools/` use the v1 pin numbers, and `rotary_led.py` drives GPIO 19, the v2 high voltage enable. Don't
    run them on a v2 clock.

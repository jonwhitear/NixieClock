# Nixie Clock

A six-tube nixie clock (HH MM SS) with IN-12 tubes, driven by a Raspberry Pi Zero 2 W. Each tube has its own colour
LED behind it. A Python program multiplexes the tubes and runs the backlight, and can be controlled over HTTP or MQTT.

**Status:** the PCB v2 boards are designed but not yet built. The software is tested against stand-in hardware only.

> **Danger: high voltage.** The tubes run at about 175 V DC. Keep the clock in an enclosure, and after unplugging,
> check the high voltage test point with a meter before touching anything.

## Features

- Backlight scenes: static colours, slow ambient effects, time-of-day effects and your own, defined in JSON
- Alerts (for example a doorbell) that play over the current scene, and an optional silent hourly sweep
- A solar surplus display
- HTTP API, and optional MQTT with openHAB samples
- A low power mode, adjustable tube timing, and settings that survive a restart
- A once-a-minute random digit effect to limit cathode poisoning

## Hardware overview

The current design is PCB v2: two through-hole boards, designed in KiCad.

![3D render of the back of the main board](Hardware/pcb-v2/3d-render-back.png)

*The back of the main board, rendered by KiCad. The tubes mount on the other side; the fuse has no 3D model.*

| Part | What it does |
|------|--------------|
| Main board, 150 x 65 mm | Six IN-12 tubes on the front; drive electronics and the Pi header on the back |
| LED board, 134.5 x 12 mm | Six APA106 addressable RGB LEDs, plugged in behind the main board |
| Raspberry Pi Zero 2 WH | Runs the clock; plugs into the main board and is powered by it |
| 3 x K155ID1 | BCD to decimal cathode drivers, one for each pair of tubes |
| 2 anode switches | Select the units or the tens tube of each pair |
| TC4427 | Shifts the LED data from 3.3 V to 5 V |
| HV module (MAX1771) | 12 V in, about 175 V out; mounted off the board and wired to J2 |
| Power supply | 5 V for the boards and the Pi, 12 V for the HV module, 2 A each |

**Never connect 12 V to the main board**: it goes straight to the HV module.

- [Circuit design](Hardware/pcb-v2/DESIGN.md) and [requirements and decisions](Hardware/pcb-v2/REQUIREMENTS.md)
- [Gerbers, 1:1 printouts](Hardware/pcb-v2/fab/) and [parts list](Hardware/pcb-v2/fab/PARTS.md)
- [What's left to do](Hardware/pcb-v2/TODO.md), including the checks to make before applying power
- [Hardware v1](Hardware/v1/), the original hand-made board. The current software does not run on it.

## Software overview

| File | What it does |
|------|--------------|
| `clock_queue.py` | The program: tube multiplexing, LED output, HTTP API (Flask, port 5000) and saved settings |
| `backlight.py` | Effects, scenes and alerts; no hardware access |
| `scenes.json` | The shipped scenes and alerts |
| `nixie_mqtt.py` | Optional MQTT bridge |
| `nixieclock.service` | Starts the program at boot |
| `tools/preview_backlight.py` | Plays a scene in a terminal, no Pi needed |

HTTP and MQTT requests are checked, then queued for a worker thread to apply. Separate threads refresh the tubes and
the LEDs. The HTTP API has **no authentication**, so keep it on a network you trust.

```sh
curl -X PUT http://nixieclock.local:5000/scene/ocean
```

## Install

These steps are for a headless Pi running Raspberry Pi OS Lite (Bookworm or later).

1. In [Raspberry Pi Imager](https://www.raspberrypi.com/software/), choose Raspberry Pi OS Lite. In its settings, set
   the hostname (the examples use `nixieclock`), username and password, Wi-Fi and time zone, and enable SSH. Write the
   SD card.
2. Boot the Pi from the card and log in: `ssh <user>@nixieclock.local`.
3. Update it and install the packages:
   ```sh
   sudo apt update && sudo apt full-upgrade
   sudo apt install git python3-rpi.gpio python3-flask python3-spidev
   sudo apt install python3-paho-mqtt    # only if you want MQTT
   ```
4. Run `sudo raspi-config`. Under *Interface Options*, enable SPI, disable I2C, and disable both the serial login
   shell and the serial port hardware.
5. Add this line to `/boot/firmware/config.txt`, so that SPI leaves alone the pins that drive the minutes tubes:
   ```
   dtoverlay=spi0-0cs,no_miso
   ```
6. Fetch the code and install the service:
   ```sh
   git clone https://github.com/jonwhitear/NixieClock.git
   cd NixieClock
   sed "s|@DIR@|$PWD|g" nixieclock.service | sudo tee /etc/systemd/system/nixieclock.service
   sudo systemctl daemon-reload
   sudo systemctl enable nixieclock
   sudo reboot
   ```

The service runs as root, without anyone logging in. To see that it is running, and to read its output:

```sh
systemctl status nixieclock
journalctl -u nixieclock -f
```

To update: `git pull` in the repository, then `sudo systemctl restart nixieclock`.

## Documentation

- [Architecture, GPIO pins and known issues](docs/ARCHITECTURE.md)
- [HTTP API](docs/API.md)
- [Backlight scenes](docs/SCENES.md)
- [MQTT / openHAB integration](docs/MQTT.md)
- [Repository layout](docs/REPO_LAYOUT.md)

## Development

The tests need no Pi, only Flask (`pip install flask`):

```sh
python3 -m unittest discover -s tests -v
```

Third-party code in `vendor/` is local reference only and is git-ignored.

## Licence

[GNU GPL v3](LICENSE).

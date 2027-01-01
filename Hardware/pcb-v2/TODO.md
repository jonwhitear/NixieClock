# PCB v2: what's left to do

As of 30 December 2026. Both boards are routed, ground-poured and clean in DRC and ERC (with the J1 and J3 warnings
excluded). `clock_queue.py` is updated for them but has only run against stand-in hardware. Nothing has been built.

## 1. Check before ordering

- [ ] **HV module** (bench check; no longer expected to change the board): with 12 V in and no tubes, set the output to
      about 175 V; confirm SHDN high turns it off; then check that a real IN-12 strikes. See [DESIGN.md](DESIGN.md), section 3.
- [ ] 1:1 printout: IN-12 tubes, the screw terminals J1 and J2, the Pi header and the LED board connectors against real parts
      (PDFs in `fab/print/`, print at 100%).
- [x] LEDs: the flat is on the pin 4 (data out) side (APA106, confirmed by the owner).
- [ ] Parts: ratings and stock, especially the high-voltage transistors, resistor voltage ratings, fuse and TVS.
- [ ] Board-to-board gap: the headers and sockets bought give about 11 mm.
- [x] Supply: 5 V and 12 V outputs, 2 A each.
- [ ] Supply: 5 V output stays at about 5 V under load, and its ground is common with the 12 V ground.

## 2. Order

- [x] Parts list from the schematics (worth doing early, to check parts and stock against): [fab/PARTS.md](fab/PARTS.md).
- [x] Gerber and drill files for both boards: `fab/main-gerbers.zip`, `fab/led-gerbers.zip` (regenerate if a board changes).
- [ ] Check the files in a viewer, then order from PCBWay.

## 3. Case and bring-up

- [ ] Move the case posts to the new mounting holes (DESIGN.md, *Mounting holes*).
- [ ] Set up the Pi: enable SPI with `spi0-0cs,no_miso`, disable I2C and the serial console
      ([ARCHITECTURE.md](../../docs/ARCHITECTURE.md), *Pi setup*).
- [ ] Test power and HV before fitting the Pi and tubes. Leave J2 pin 1 empty. HV wire to J2 rated for at least 300 V; after unplugging,
      check the HV test point with a meter before touching anything.
- [ ] Check the default-low behaviour of GPIO 18, 19 and 23 at reset.
- [ ] Tune the 12k anode resistors.
- [ ] Check the LED colour order (`LED_ORDER` in `clock_queue.py`).
- [ ] Digits stay steady while the LEDs update 25 times a second (lower `LED_FPS` in `clock_queue.py` if not).
- [ ] LEDs run left to right: try the `gradient` or `digits` scene.
- [ ] Gamma looks right: fades look even (`GAMMA` in `backlight.py`), and the `solar` scene's faint glow is visible
      (its `glow` setting in `scenes.json`).

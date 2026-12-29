# PCB v2: circuit design (proposed)

Companion to [REQUIREMENTS.md](REQUIREMENTS.md). This is the circuit the schematic will be drawn from. Every part and
value is **proposed**: ratings and stock must be checked before ordering, and nothing has been built. Values quoted
from datasheets or standard application circuits are marked *(verify)* until checked against the current datasheet.

All through-hole. Tubes on top; everything else on the bottom (LEDs excepted).

## 1. Power input (single 5 V supply)

```
5 V supply -> J1 (2-way screw terminal) -> PTC fuse (3 A hold) -> +5V rail
                                       TVS across the rail (P6KE6.8A class, unidirectional, DO-15)
                                       1000 uF / 10 V bulk capacitor
```
- No series diode: at 5 V, a Schottky's 0.4-0.5 V drop at 2-3 A would starve the Pi. A reverse-connected supply makes the
  TVS conduct as a forward diode and trips the PTC. This protects the board but may stress the supply briefly; mark the
  polarity clearly on the silkscreen.
- Check the TVS standoff voltage against the supply: a 6.8 V TVS (about 5.8 V standoff) leaves headroom for a 5.1-5.25 V
  supply *(verify the exact part)*.
- A PTC adds some resistance (about 0.1 Ω class at 3 A *(verify)*), so use a 5.1 V supply and keep the input path short and wide.

## 2. 5 V rail (Pi + K155ID1 + LEDs + HV module)

The supply feeds the rail directly (no regulator). Budget about 2.2 A worst case: Pi Zero 2 W up to ~1.2 A, LEDs ~0.4 A at full white,
ICs ~0.07 A, HV module ~0.5 A *(estimates)*. 5 V feeds header pins 2 and 4 (Pi power), the six LEDs, the LED level shifter, the
three K155ID1 chips (100 nF decoupling each) and the HV module. The Pi's micro-USB power must stay unplugged; this is silkscreened next to
the header.

## 3. High voltage

HV module (5-9 V in, 170 V out per the owner's product listing, **maximum output current not stated**) -> HV rail -> test point.
The module is **not on the board**: it is mounted separately in the chassis and wired to a 4-way screw terminal, J2
(1 power in, 2 GND, 3 ENABLE, 4 HV out; the HV terminal is last, with the ENABLE terminal next to GND).
ENABLE on the module is active low (low = HV on, high = HV off). GPIO 19 (header pin 35, "HV_ON") drives it: high turns the
HV on. A BC337 (QH1, base 1 k from the GPIO and 10 k to GND) pulls ENABLE low, and a 10 k pull-up (RH3) to the module's own
supply holds ENABLE high, so the HV stays **off** whenever the GPIO is low or floating, including while the Pi boots. GPIO 19
was chosen because GPIO 9-27 default to pull-down at reset *(BCM283x documentation; verify)*. `clock_queue.py` sets it high
at startup, once both anode groups are off.
The module's power comes from the +5V rail through J2 pin 1 (no jumper). To measure the module's current, put a meter in the
J2 pin 1 wire; to feed it from a separate 5-9 V supply instead (if the 5 V rail turns out to sit too close to the module's
5 V minimum), wire that supply to the module and leave J2 pin 1 unconnected.

Risks with this module, to settle on the bench **before ordering the board**:
- **Strike margin.** The IN-12 strikes at up to about 170 V *(secondary sources)*. A fixed 170 V output has no margin, so some
  tubes may fail to ignite or flicker. Measure the actual output and test a real tube; check whether the module has an
  adjustment (and whether it has to be set to 175-180 V).
- **Input at the limit.** 5-9 V in with our rail at about 4.8-5.1 V after the PTC and connector. Test the module at the actual rail voltage.
- **Output current.** We need about 8 mA (3 tubes x 2.5 mA) plus the bleeder; confirm the module can supply about 10 mA at 170 V.

## 4. Anode switches (2 groups: units, tens)

Per group:
```
GPIO --3.3k--+--> base Q_N (MPSA42-class NPN, emitter GND)
             |
            47k to GND (keeps the group off at boot / if the GPIO floats)

Q_N collector --470k--> base Q_P (MPSA92-class PNP); 100k from Q_P base to Q_P emitter
Q_P emitter = HV rail;  Q_P collector = group anode bus
group anode bus --12k--> each of the group's 3 tube anodes   (one resistor PER TUBE)
group anode bus --1M--> GND   (optional: pulls the switched-off group's anodes low; evaluate ghosting)
```
Calculations *(rough, to be checked in simulation or on the bench)*:
- Q_N base current: (3.3 - 0.7) / 3.3k ~ 0.8 mA, minus the pull-down's share: plenty to pull 0.4 mA through the 470k.
- Q_P base current: (180 - 0.7) / 470k ~ 0.38 mA; the load is 3 tubes x ~2.5 mA = 7.5 mA, so a gain of 20 is enough
  (MPSA92 is specified well above this *(verify)*).
- Anode resistor: I = (V_HV - 143 V burning - ~0.5 V PNP saturation) / R. With R = 12k: 170 V gives about 2.2 mA, 175 V about 2.6 mA,
  180 V about 3.0 mA (the IN-12's nominal current is about 2.5 mA). 12k is a middle value; **tune it on the bench** once the real supply voltage is known.
- Q_N sees up to the HV rail on its collector when off: needs >= 300 V Vceo (MPSA42 is a 300 V part *(verify)*).
- Resistor ratings: 12k at 2.5 mA is only ~0.1 W; use >= 0.5 W parts and a voltage rating that suits 180 V.

## 5. Cathode drive

3 x K155ID1 (DIP-16, in sockets). Pins: A 3, B 6, C 7, D 4, Vcc 5, GND 12; outputs 0-9 on pins
16, 15, 8, 9, 13, 14, 11, 10, 1, 2 (verified against the 74141 datasheet). Each driver's ten outputs go to the matching
cathode pins of **both tubes of its pair** (units and tens), paralleled on the board. Inputs come straight from GPIO
(3.3 V is above the 2 V input threshold). A at the chip is the least significant bit; the code's `PinA` is the most
significant, so the net names on the schematic follow the code: `S_MSB..S_LSB`.

| Driver | Tubes | Code pins (MSB..LSB) |
|--------|-------|----------------------|
| Seconds | S units, S tens | GPIO 20, 16, 26, 21 |
| Minutes | M units, M tens | GPIO 25, 24, 9, 8 |
| Hours | H units, H tens | GPIO 4, 2, 3, 15 |

The pins are chosen to reduce crossed tracks between the header and the chips. GPIO 2 and 3 are the I2C pins and GPIO 15
is serial receive, so **I2C and the serial console must be disabled** on the Pi. GPIO 2-4 are high at boot, which is harmless
on a driver input because both anode groups are off then.

Anode select (units group, tens group): **GPIO 23 (units) and GPIO 18 (tens)**, replacing v1's 2 and 3. GPIO 2/3 have
fixed pull-ups to 3.3 V, so they would switch the HV on at boot. GPIO 9-27 are expected to default low at reset
*(BCM283x documentation; verify)*, and 23 and 18 are free: they avoid the pins already used above.

## 6. LED backlight

6 addressable 5 mm RGB LEDs (APA106 or PL9823 type, each with its own controller), powered from 5 V and chained on one data
line. There are no LED series resistors or switching transistors, and each tube can have its own colour.

The Pi needs `dtoverlay=spi0-0cs,no_miso`, so that SPI0 leaves GPIO 7, 8 and 9 alone (8 and 9 drive the minutes chip);
see *Pi setup* in [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

Data path: GPIO 10 (SPI MOSI) -> U4 (TC4427 non-inverting MOSFET driver on 5 V, used as a level shifter: its 2.4 V input
threshold accepts the Pi's 3.3 V; one of its two channels is used, the other input to GND) -> R2 (330 ohm) -> J5 pin 3 ->
LED board: LED6 -> LED5 -> ... -> LED1. LED6 is first because the chain runs left to right. LED1's data out is unconnected.

### LED board (`led-board/`)

A second, narrow PCB (134.5 x 12 mm, two layers, ground plane on both) carries the six LEDs on its front and their 100 nF
capacitors (CL1-CL6) on its back. It sits behind the main board, and each LED reaches forward through the tube's widened
(5.3 mm) hole, 4.3 mm north of the tube centre. There are no bezels: the board holds the LEDs.

It plugs into two 4-way sockets on the back of the main board, in the wider gaps between NX2/NX3 (J4) and NX4/NX5 (J5).
The pin headers are on the front of the LED board, and the mated gap between the boards is about 11 mm *(verify against the
parts bought)*.

| Pin | J4 | J5 |
|-----|----|----|
| 1 | +5V | +5V |
| 2 | GND | GND |
| 3 | +5V | LED data |
| 4 | GND | GND |

Assembly, before the tubes are fitted: put the LEDs in the LED board without soldering, plug it into the main board, ease
each dome forward to where it should sit, then solder the legs.

**Leg order.** The owner's LEDs are numbered 1 data in, 2 +5 V, 3 GND, 4 data out, with the dome's flat on the leg 4
side. The board uses KiCad's `NeoPixel_THT` symbol and wide-pin 5 mm footprint, which number the same legs from the
other end: pad 1 (next to the flat) is data out, 2 GND, 3 +5 V, 4 data in. So pad *n* takes leg 5 - *n*, and the LED
goes in with its flat on the silkscreen's flat. *(Verify before ordering)*: the flat side on a real part; also the
data-high threshold, timing and colour order.

The LED board's schematic is generated by `tools/gen_led_board.py`; `tools/check_led_board.py` (run with KiCad's Python)
checks its wiring and that it lines up with the main board. The connector positions are chosen so that the two boards
are only meant to fit one way round: NX1 to NX6 are labelled on the LED board.

## 7. Pi header (2x20, bottom side)

5 V on pins 2 and 4; ground on pins 6, 9, 14, 20, 25, 30, 34, 39; the 3.3 V pins are unused. The GPIO assignment is in
sections 5-6. Ground is one net on this board (v1 left the logic and HV grounds separate).

## 8. Open items before ordering

- HV module: measure its output voltage and current, and check its pinout against J2 (section 3).
- LED part: flat side on leg 4 as expected, colour order (`LED_ORDER` in `clock_queue.py`) and timing.
- Footprints of the IN-12 tubes, J1 and J2 against the real parts, ideally with a 1:1 printout.
- On the bench: the default-low behaviour of GPIO 18, 19 and 23 at reset, and that LED updates leave the digits alone.
- IN-12 datasheet confirmation of the current/voltage figures.

## Tube footprint

`kicad/NixieClock.pretty/IN-12.kicad_mod`, adapted from `nixies-us-IN-12` in
[judge2005's nixie libraries](https://github.com/judge2005/Eagle-and-KiCAD-Nixie-Libs): the centre hole is 5.3 mm and
4.3 mm towards the 6 cathode for the LED (the tube's nipple is below centre), and the `LHDP` pad is 2 mm.

## Mounting holes

Four M3 holes (3.2 mm), centres 4 mm in from each edge of the 150 x 65 mm board: (4, 4), (146, 4), (146, 61) and
(4, 61), measured from the top left seen from the front. They differ from v1, so the case posts have to be moved to match.
The bottom-left hole (4, 61) lies under the Pi Zero: fit that screw before plugging the Pi in, and do not put a post
behind the board there.

## Routing and ground

Both boards are routed in KiCad's `.kicad_pcb` files, which are the master copy.

- Main board: two layers. The cathode wiring of one tube pair is repeated for the other two. HV tracks keep 0.9 mm
  clearance, stay above the tubes and away from the Pi header. The 5 V bus runs along the board edge below the header.
  Cathodes use 0.3 mm clearance.
- Ground is a pour on both layers, kept clear of the screw heads, with short tracks to the pads the pours cannot reach.
  All eight Pi header ground pins are connected. DRC reports one spoke on four of them (J3 pins 6, 14, 20 and 34) on one
  layer; each is fully connected on the other.
- LED board: two layers, ground pour on both, no vias.

`tools/gen_pcb.py`, `route.py`, `route_bus.py`, `led_links.py` and `stitch_gnd.py` belong to an earlier layout. Don't run
them: `gen_pcb.py` rebuilds the board without routing and discards hand edits.

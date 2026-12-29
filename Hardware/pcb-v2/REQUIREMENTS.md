# PCB v2: requirements and decisions

Status: **draft**. Decisions marked *(owner)* were made by the project owner; everything else is a
recommendation or an open question. Nothing here has been verified on hardware.

## Goal

One custom PCB, ordered from PCBWay, that replaces the hand-made v1 board **and** the separate vero-board LED
driver. It carries the six tubes, all drive electronics and the high-voltage supply, and connects to a
Raspberry Pi that runs `clock_queue.py`.

## Decisions

| # | Decision | |
|---|----------|---|
| 1 | **Revised:** a main board (tubes, anode/cathode drive, LED data buffer, HV supply) and a narrow LED board that plugs in behind it | owner |
| 2 | Tubes on one side (top); everything else on the other (bottom). Exception: the LEDs (decision 11) | owner |
| 3 | **Revised:** one external **5 V** supply (about 3 A; 5.1 V preferred) powers everything, including the Pi and the high voltage. No 12 V rail and no buck converter | owner |
| 4 | Six IN-12 tubes, each with its own RGB LED below the base. **Revised:** addressable LEDs (APA106 / PL9823 type), chained on one data line | owner |
| 5 | Design in KiCad (9.0.7 is installed; the old KiCad files are v5 and only partial) | owner |
| 6 | Fabricate with PCBWay's prototype service; multilayer is available | owner |
| 7 | **Through-hole components only** (hand soldered); no SMD | owner |
| 8 | **Board outline stays 150 x 65 mm** (fits the existing case); mounting on the Pi must not enlarge the footprint | owner |
| 9 | Board sits on the Pi (stacked header), provided the above holds | owner |
| 10 | Keep the K155ID1 (existing stock) | owner |
| 11 | **Revised:** LEDs light from the **tube side**, reaching through holes in the main board from the LED board. No bezels | owner |
| 12 | **Revised:** rev 1 uses a **plug-in HV module** (5 V in, ~180 V out) on a through-hole footprint, not a discrete boost on the board. No verifiable through-hole reference design was found, and a failed HV section would waste the board. A discrete boost can be a later revision | owner |
| 13 | Pi model: **Raspberry Pi Zero 2 WH** (has Wi-Fi and a pre-soldered header) | owner |
| 14 | The board is mounted **vertically**, tubes facing the case front, with plenty of depth behind. Only the board's length and width are constrained (150 x 65 mm) | owner |
| 15 | KiCad **10.0.9** (being installed). Files are first written and checked with 9.0.7 and re-checked once 10 is installed | owner |

## Block diagram

```
5 V in --> PTC + TVS --> +5V rail --+--> Pi (via 40-pin header) + 6 addressable LEDs + K155ID1 x3
                                    |
                                    +--> HV module (~180 V) --> 2 anode switches (HV PNP, level-shifted by HV NPN)
                                                    --> 6 anode resistors --> 6 tubes (anodes)

Pi GPIO --> 3 x K155ID1 (BCD)  --> cathodes (each driver feeds the 2 tubes of its pair, in parallel)
Pi GPIO --> 2 anode-select lines (units / tens)
Pi GPIO --> 1 data line --> TC4427 level shifter --> 6 addressable RGB LEDs in a chain
```

## Requirements by block

**Power input.** One 5 V DC supply into a barrel jack (or screw terminal), then a PTC fuse and a unidirectional TVS
across the rail. There is deliberately **no series reverse-polarity diode**: at 5 V the drop (about 0.4-0.5 V at
2-3 A) would push the Pi below its minimum supply voltage. Instead the TVS conducts if the polarity is reversed and
trips the PTC. Budget the drop of the PTC and connector too (about 0.1-0.3 V at 3 A), so use a **5.1 V supply** (as
Pi supplies are) and mark the polarity on the silkscreen. The Pi's under-voltage threshold is about 4.63 V *(verify)*.

**Through-hole parts.** Everything is through-hole, so candidates must come in that form (to be confirmed per part,
checking ratings and stock): HV transistors in TO-92; a DIP
level shifter (TC4427) for the LED data line. Resistors
axial or radial, 0.25 W or larger as required.

**5 V rail and power budget.** The supply feeds the rail directly. Estimated worst case at 5 V: Pi Zero 2 W up to ~1.2 A,
LEDs ~0.4 A, K155ID1 chips ~0.07 A, and the HV module ~0.5 A (the public reference converter below drew about 0.55 A
from 5 V for 9.5 mA at 180 V). That is roughly 2.2 A, so a **5 V 3 A supply** is the target (estimate; confirm once the design
is final). The 5 V rail also carries the HV module's switching current, so keep that loop short and put the bulk
capacitor next to the module. The Pi is powered through the header's 5 V pins, so its micro-USB power input must stay
unplugged.

**High voltage (about 170-180 V).** A module mounted separately in the chassis (wired to terminal block J2), powered from the +5V rail
straight from J2 pin 1 (no jumper: put a meter in that wire to measure the module current, or power the module separately). The owner's
module is a **5-9 V input, 170 V output** boost converter (an Amazon listing; no output-current rating, pinout or
adjustment stated in the pasted specification). Its output goes to a test point and the anode switches.
Open risks, to bench-test before ordering the board: the fixed 170 V is right at the IN-12's strike limit
(no margin); the 5 V rail sits at the bottom of the module's input range; the output current capability is unknown
(about 10 mA needed). Pinout and size are still needed for the footprint (Q5). Anode current is multiplexed (3 tubes lit at once), so the supply needs
only about 8 mA (3 tubes x 2.5 mA) plus margin.

*IN-12 figures (secondary sources, not the datasheet; verify against the IN-12 datasheet before ordering):* nominal
anode current about 2.5 mA, striking voltage about 170 V, burning voltage about 143 V (one hobbyist measurement). With a
180 V supply and 143 V burning, a per-tube anode resistor of about 15 k gives (180-143)/15 k = 2.5 mA (the v1 value). With the 170 V module the same
current needs about 10-11 k, and 12 k is used as a safe middle value to tune on the bench. The supply must stay a safe margin above
the 170 V strike voltage.

*Reference point:* a public 12 V to 180 V flyback design (esynr3z/nixie-ps, no license so it can't be copied) measured
about 177 V out at 12 V in, 9-19 mA load, 53-84 % efficiency; at 5 V in it measured 180 V at 9.5 mA for about 0.55 A in
(61 % efficiency). For our ~8 mA load, expect roughly 0.5 A from a 5 V supply. It is a transformer-based, SMD design, so it is a benchmark only, not a through-hole starting point. Include a bleeder resistor so the output capacitor discharges when power is removed. A discrete on-board boost is deferred to a later revision.

**Anode switching (2 groups: units tubes, tens tubes).** Keep the v1 topology: GPIO -> resistor -> NPN -> resistor ->
HV PNP high-side switch. Changes from v1:
- **One anode resistor per tube (6)**, after the switch. v1 shared one 15 k resistor between 3 simultaneously-lit tubes,
  which is a known problem with paralleled glow tubes.
- HV transistors: through-hole NPN and PNP rated >= 300 V (TO-92 MPSA42 / MPSA92 class; confirm parts and stock).
- Pull-downs so both groups are **off** unless software drives them.
- Evaluate ghosting on the switched-off group (anode floating while its paralleled cathodes are driven); an anode
  pull-down or blanking may be needed.

**Cathode drive.** 3 x K155ID1 (74141 equivalent, DIP-16) as in v1, so the code needs no changes to digit handling.
Each driver feeds the matching tube in the units and the tens group, with **all ten cathodes of each pair
paralleled on the board** (v1 needed 30 hand-wired links). Use DIP sockets. These chips are obsolete (new-old-stock),
so check supply before committing (Q2).

**LEDs.** 6 addressable RGB LEDs (decision 4), on the LED board (decision 11), powered from 5 V. One GPIO
drives the chain through a 3.3 V to 5 V buffer and a series resistor. The LEDs and their 100 nF capacitors are on the LED board, which plugs into two
4-way sockets on the main board. This replaces the three shared PWM channels, their transistors and the 18
resistors, which did not leave room to route the board. The LED code in `clock_queue.py` has to be rewritten.
The LED part's leg order needs checking before the LED board is ordered (Q3).

**Pi interface.** 2x20 female header on the **bottom**, so the board sits on top of the Pi (HAT-style) with the
tubes facing up. A Pi 3/4 (85 x 56 mm) lies entirely inside the 150 x 65 mm outline, so the footprint does not grow;
the **height** does (stack gap roughly 11 mm; check the HAT spec), but depth is not a constraint (decision 14). The Pi
Zero 2 WH (65 x 30 mm) occupies only a small part of the 150 x 65 mm board. Keep the HV section away from the header
and the Pi, and keep bottom-side parts directly over the Pi **below the stack gap height**; tall parts (electrolytic
capacitors, inductors) go in the rest of the board. Keep the Zero's SD card slot reachable. The Pi is powered from the
board through the header's 5 V pins, so its micro-USB power input must stay unplugged.

**Assembly and solder side.** Through-hole parts on the bottom are inserted from the bottom and soldered on the top
side, under and between the tubes, before the tubes are fitted. That needs enough clearance under each tube body for
the solder joints and lead stubs (trim leads short), and HV on exposed solder joints on the top side means an
enclosure is mandatory. The tubes are inserted from the top and soldered last. The alternative is to put the
non-tube parts on the top side too, which breaks decision 2.

**Mechanical.** v1 was 150 x 65 mm with 6 tubes in a row (decision 8); each IN-12 needs a centre hole for its glass tip. The
IN-12 footprint will come from the third-party nixie libraries (kept locally, not in git). Enclosure and mounting
holes TBD.

**Safety.** 180 V DC at around 10 mA is painful and potentially dangerous. Keep HV creepage/clearance generous (to be
set against IPC-2221 for the final voltage), keep HV traces off the board edges, mark HV areas on the silkscreen, and
plan for an enclosure.

**Manufacturing (PCBWay).** PCBWay's pages list standard 4/4 to 6/6 mil track/space for prototypes and recommend
above 6 mil to save cost. With through-hole parts only, nothing needs a fine pitch, so 2 layers is likely enough; a 4-layer stack with a ground
plane is an option if the boost converter's noise or routing density demands it. Confirm current limits on their
capabilities page before final DRC rules. No assembly service is needed (through-hole, hand soldered).

## GPIO assignment

Start from the current `clock_queue.py` assignment, with two proposed changes.

| Function | GPIO (BCM) | Note |
|----------|-----------|------|
| Seconds driver A,B,C,D | 8, 24, 25, 7 | code's `A` is the most significant bit; K155ID1 input `A` is the least |
| Minutes driver A,B,C,D | 20, 12, 16, 21 | |
| Hours driver A,B,C,D | 19, 6, 13, 26 | |
| LED data | 10 | SPI MOSI, to the addressable LEDs; `clock_queue.py` needs new LED code |
| Anode select (units / tens) | **2, 3 today; propose moving** | GPIO 2/3 have the Pi's fixed 1.8 k pull-ups to 3.3 V, so an NPN driven from them would be on at boot and can't be reliably pulled down. Choose pins in the 9-27 range, which default low at reset (BCM283x datasheet; verify). `clock_queue.py` needs a two-constant change |

On the new board, the header-to-driver wiring is whatever we draw, so it is documented in the schematic and this
table, unlike v1 where the pinout was never recorded.

## Open questions

Resolved (see Decisions): HV supply on board, keep K155ID1, LEDs on the tube side, keep the 150 x 65 mm outline, Pi model
(Zero 2 WH), case depth (not a constraint), KiCad schematic generated by script and layout done together in the GUI.

1. **HV module (Q5):** the owner's 5-9 V in, 170 V out module is chosen. Still needed: its pinout and board size (for the footprint), its output current rating, whether the output is adjustable, and a bench test (strike margin, operation at the rail voltage, current). *(owner)*
2. **LED (Q3):** the exact 5 mm addressable part and its leg order, and the space under each tube base. *(owner, later: not at home)*
3. **5 V supply:** about 3 A, 5.1 V preferred (see the power budget). The owner is choosing one; the exact product has not been confirmed (its web page could not be read).

## Plan

1. Settle the open questions above.
2. Schematic in KiCad (generated by script from this spec, so it is reviewable); run ERC with `kicad-cli`.
3. Layout (tube placement and mechanical first), DRC with `kicad-cli`, review together.
4. Gerber export, check in a viewer, order a prototype from PCBWay.
5. Bring-up and update `clock_queue.py` pins and the docs.

## Reference

v1 hardware files in `Hardware/v1/` (Fritzing = the as-built board; KiCad = an early 2-tube sketch). Review findings from
the v1 files are in the PR conversation for the hardware design files.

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
| 1 | Single board: tubes + anode/cathode drive + LED driver + HV supply | owner |
| 2 | Tubes on one side (top); everything else on the other (bottom). Exception: the LEDs, see Q3 | owner |
| 3 | One external **12 V** supply powers everything, including the Pi and the high voltage | owner |
| 4 | Six IN-12 tubes, each with its own RGB LED below the base (common anode) | owner |
| 5 | Design in KiCad (9.0.7 is installed; the old KiCad files are v5 and only partial) | owner |
| 6 | Fabricate with PCBWay's prototype service; multilayer is available | owner |

## Block diagram

```
12 V in --+--> protection --> 5 V buck --> Pi (via 40-pin header) + LED anodes + K155ID1 x3
          |
          +--> HV boost (~180 V, adjustable) --> 2 anode switches (HV PNP, level-shifted by HV NPN)
                                                    --> 6 anode resistors --> 6 tubes (anodes)

Pi GPIO --> 3 x K155ID1 (BCD)  --> cathodes (each driver feeds the 2 tubes of its pair, in parallel)
Pi GPIO --> 2 anode-select lines (units / tens)
Pi GPIO --> 3 PWM lines --> 3 logic-level N-MOSFETs --> RGB LED cathodes (6 LEDs, one colour per line)
```

## Requirements by block

**Power input.** 12 V DC (barrel jack and/or screw terminal), reverse-polarity protection, fuse or PTC, TVS.

**5 V rail.** Buck from 12 V. Size for the Pi (budget 3 A for a Pi 4; confirm which Pi) plus about 0.4 A for LEDs and
the logic ICs. The Pi is powered through the header's 5 V pins, which bypasses the Pi's own input protection, so the
Pi's USB power must never be connected at the same time. Mark this on the silkscreen.

**High voltage (about 180 V).** Boost converter from 12 V with an adjustable output (feedback divider with a trimmer
or selectable resistors) and a test point. Anode current is multiplexed (3 tubes lit at once), so the supply needs
only a few tens of mA; the IN-12 anode current is **not verified, get it from the datasheet** (searches suggest roughly
2-4 mA per tube). Include a bleeder resistor so the output capacitor discharges when power is removed. Candidate
topologies to evaluate: a discrete boost around a controller IC, or a footprint for a ready-made HV module. Decision
needed (Q1).

**Anode switching (2 groups: units tubes, tens tubes).** Keep the v1 topology: GPIO -> resistor -> NPN -> resistor ->
HV PNP high-side switch. Changes from v1:
- **One anode resistor per tube (6)**, after the switch. v1 shared one 15 k resistor between 3 simultaneously-lit tubes,
  which is a known problem with paralleled glow tubes.
- HV transistors: NPN and PNP rated >= 300 V (e.g. SOT-23 MMBTA42 / MMBTA92 class; confirm parts and stock).
- Pull-downs so both groups are **off** unless software drives them.
- Evaluate ghosting on the switched-off group (anode floating while its paralleled cathodes are driven); an anode
  pull-down or blanking may be needed.

**Cathode drive.** 3 x K155ID1 (74141 equivalent, DIP-16) as in v1, so the code needs no changes to digit handling.
Each driver feeds the matching tube in the units and the tens group, with **all ten cathodes of each pair
paralleled on the board** (v1 needed 30 hand-wired links). Use DIP sockets. These chips are obsolete (new-old-stock),
so check supply before committing (Q2).

**LEDs.** 6 common-anode RGB LEDs. Anodes to 5 V; each colour channel (red/green/blue) is shared by all six LEDs
and switched by one logic-level N-MOSFET (gate threshold well below 3.3 V). **One current-limit resistor per LED
per colour (18)**, since the colours have different forward voltages. Matches the current code (3 PWM lines).
LED part and mounting height depend on the tube base (Q3).

**Pi interface.** 2x20 header on the **bottom**, so the board can sit on top of the Pi on standoffs (HAT-style) with
the tubes facing up. A ribbon-cable footprint is an alternative; no preference yet (Q4). Keep the HV section away
from the header.

**Mechanical.** v1 was 150 x 65 mm with 6 tubes in a row; each IN-12 needs a centre hole for its glass tip. The
IN-12 footprint will come from the third-party nixie libraries (kept locally, not in git). Enclosure and mounting
holes TBD.

**Safety.** 180 V DC at around 10 mA is painful and potentially dangerous. Keep HV creepage/clearance generous (to be
set against IPC-2221 for the final voltage), keep HV traces off the board edges, mark HV areas on the silkscreen, and
plan for an enclosure.

**Manufacturing (PCBWay).** PCBWay's pages list standard 4/4 to 6/6 mil track/space for prototypes and recommend
above 6 mil to save cost. Nothing here needs a fine pitch, so 2 layers is likely enough; a 4-layer stack with a ground
plane is an option if the boost converter's noise or routing density demands it. Confirm current limits on their
capabilities page before final DRC rules. Decide later whether to use their assembly service for the SMD parts.

## GPIO assignment

Start from the current `clock_queue.py` assignment, with two proposed changes.

| Function | GPIO (BCM) | Note |
|----------|-----------|------|
| Seconds driver A,B,C,D | 8, 24, 25, 7 | code's `A` is the most significant bit; K155ID1 input `A` is the least |
| Minutes driver A,B,C,D | 20, 12, 16, 21 | |
| Hours driver A,B,C,D | 19, 6, 13, 26 | |
| LED red / green / blue | 27, 17, 22 | |
| Anode select (units / tens) | **2, 3 today; propose moving** | GPIO 2/3 have the Pi's fixed 1.8 k pull-ups to 3.3 V, so an NPN driven from them would be on at boot and can't be reliably pulled down. Choose pins in the 9-27 range, which default low at reset (BCM283x datasheet; verify). `clock_queue.py` needs a two-constant change |

On the new board, the header-to-driver wiring is whatever we draw, so it is documented in the schematic and this
table, unlike v1 where the pinout was never recorded.

## Open questions

1. **HV supply:** discrete boost on the board, or a footprint for a ready-made module? (Recommend discrete, adjustable.)
2. **Cathode driver:** stay with K155ID1 (obsolete, DIP) or design around a modern part? (Recommend K155ID1 for v1, if stock is confirmed.)
3. **LEDs:** which LED did the vero board use (size, package), and how much space is under each tube base? LEDs likely
   have to sit on the tube side, which is the one exception to "everything else on the bottom".
4. **Pi connection:** stacked 2x20 header (default) or ribbon?
5. Which **Pi model**, and what 12 V supply current rating?
6. Tube spacing and board outline: reuse v1's 150 x 65 mm?

## Plan

1. Settle the open questions above.
2. Schematic in KiCad 9; run ERC with `kicad-cli`.
3. Layout (tube placement and mechanical first), DRC with `kicad-cli`, review together.
4. Gerber export, check in a viewer, order a prototype from PCBWay.
5. Bring-up and update `clock_queue.py` pins and the docs.

## Reference

v1 hardware files in `Hardware/` (Fritzing = the as-built board; KiCad = an early 2-tube sketch). Review findings from
the v1 files are in the PR conversation for the hardware design files.

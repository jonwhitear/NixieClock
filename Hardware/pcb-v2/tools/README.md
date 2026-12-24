# PCB v2 tools

Generates and checks the KiCad schematic in `../kicad/` (needs KiCad 10 and Python 3, no extra packages).

```sh
python3 gen_schematic.py        # rewrite ../kicad/NixieClock.kicad_sch from the circuit description in the script
python3 check_netlist.py        # export the netlist with kicad-cli and check it against the design and clock_queue.py
kicad-cli sch erc --severity-all --format report --output erc.rpt ../kicad/NixieClock.kicad_sch
```

- `gen_schematic.py`: the circuit as data (parts, values, footprints, nets). Small circuits are drawn with real wires,
  rails with power symbols, and only the buses between sections (Pi GPIOs, HV, anode buses, LED returns) use net labels.
  A built-in check refuses to write the file if any wire or pin would touch a different net. Symbols come from KiCad's own libraries;
  the IN-12 tube symbol is defined in the script. Edit the script, not the generated `.kicad_sch`, if you want
  changes to survive a regeneration; once the schematic is being edited by hand in KiCad, stop regenerating.
- `check_netlist.py`: ERC only checks electrical rules, so this checks intent: driver outputs reach the right
  cathodes, one anode resistor per tube on the right switch, and the Pi header pins match the GPIOs in `clock_queue.py`.
- `kicadlib.py`, `sexpr.py`: helpers (read KiCad libraries, S-expression reader/writer).

Expected ERC result: 0 violations, provided the third-party `nixies-us` footprint library is installed and registered in
KiCad (it is not part of this repository; the generator also checks the tube footprint's pads against the symbol if
`nixies-us.mod` is at `~/Documents/Development/Eagle-and-KiCAD-Nixie-Libs/`, or at `$NIXIE_MOD`). Without that library
there are six `footprint_link_issues` warnings, one per tube.

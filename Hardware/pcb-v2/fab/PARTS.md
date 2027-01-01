# PCB v2 parts list

From the schematics, 30 December 2026. Stock and datasheets have **not** been checked.
"Rating to buy" is derived from the circuit (HV rail about 175 V).

## Main board

| Ref | Qty | Part | Rating to buy / note |
|---|---|---|---|
| NX1-NX6 | 6 | IN-12 tube | |
| U1-U3 | 3 | K155ID1 (DIP-16) | existing stock |
| U4 | 1 | TC4427CPA (DIP-8) | non-inverting version |
| QN1, QN2 | 2 | MPSA42 (TO-92) | 300 V; pin order E-B-C |
| QP1, QP2 | 2 | MPSA92 (TO-92) | 300 V; pin order E-B-C |
| QH1 | 1 | BC337 (TO-92) | pin order C-B-E |
| D2 | 1 | P6KE6.8A (DO-15) | unidirectional (A, not CA) |
| F1 | 1 | PTC, 3 A hold | footprint is Bourns MF-RG300; check any other part against it |
| C1 | 1 | 1000 uF electrolytic | 10 V or more; 10 mm dia, 5 mm pitch; height must clear the Pi |
| CD1-CD4 | 4 | 100 nF disc ceramic | 5 mm pitch |
| RA1-RA6 | 6 | 12k 0.5 W | 200 V or more; buy 10k and 15k too, for tuning |
| R1 | 1 | 220k 0.5 W | 200 V or more (bleeder) |
| RC1, RC2 | 2 | 470k 0.25 W | 200 V or more |
| RD1, RD2 | 2 | 1M 0.5 W | 200 V or more |
| RE1, RE2 | 2 | 100k 0.25 W | |
| RG1, RG2 | 2 | 3.3k 0.25 W | |
| RH1 | 1 | 1k 0.25 W | |
| RH2, RH3 | 2 | 10k 0.25 W | |
| R2 | 1 | 330 R 0.25 W | |
| RP1, RP2 | 2 | 47k 0.25 W | |
| J1 | 1 | Screw terminal, 2-way, 5.08 mm | Phoenix MKDS 1,5 footprint |
| J2 | 1 | Screw terminal, 4-way, 5.08 mm | Phoenix MKDS 1,5 footprint |
| J3 | 1 | Socket, 2x20, 2.54 mm | |
| J4, J5 | 2 | Socket, 1x4, 2.54 mm | |

TP1-TP3 are bare pads and H1-H4 are holes: nothing to buy for the pads.

## LED board

| Ref | Qty | Part | Note |
|---|---|---|---|
| LED1-LED6 | 6 | APA106, 5 mm | flat marks data out; check this if substituting a PL9823 |
| CL1-CL6 | 6 | 100 nF disc ceramic | 5 mm pitch |
| J4, J5 | 2 | Pin header, 1x4, 2.54 mm | |

## Not on the schematics

- DIP sockets: 3 x DIP-16, 1 x DIP-8
- HV module (MAX1771, 12 V in), Raspberry Pi Zero 2 WH, supply (5 V and 12 V, 2 A each)
- M3 screws and posts for four holes
- Wire: 300 V rated for the HV lead to J2

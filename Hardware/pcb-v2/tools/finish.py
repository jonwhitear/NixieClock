#!/usr/bin/env python3
"""Tidy a routed board (run with KiCad's Python): widen sub-0.2 mm track stubs, shrink and thin the silkscreen
text, hide values, and refill the GND zones with solid pad connections.   finish.py board.kicad_pcb"""
import re
import sys

import pcbnew

mm = pcbnew.FromMM
b = pcbnew.LoadBoard(sys.argv[1])
n = 0
for t in b.GetTracks():
    if t.GetClass() == 'PCB_TRACK' and t.GetWidth() < mm(0.2):
        t.SetWidth(mm(0.2))
        n += 1
for fp in b.GetFootprints():
    r, v = fp.Reference(), fp.Value()
    r.SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
    r.SetTextThickness(mm(0.15))
    v.SetVisible(False)
    if re.fullmatch(r'H\d', fp.GetReference()):               # mounting holes: no label (it would run off the edge)
        r.SetVisible(False)
    if re.fullmatch(r'(L[RGB]|RA)\d', fp.GetReference()):      # lying-flat resistors: the label goes inside the body outline
        pads = list(fp.Pads())
        r.SetPosition(pcbnew.VECTOR2I(sum(p.GetX() for p in pads) // len(pads), sum(p.GetY() for p in pads) // len(pads)))
        r.SetTextAngleDegrees(90 if len(pads) == 2 and abs(pads[0].GetY() - pads[1].GetY()) > abs(pads[0].GetX() - pads[1].GetX()) else 0)
# the tube footprint draws a silk circle round its centre hole; follow the hole (moved onto the tube axis, widened)
for fp in b.GetFootprints():
    if not fp.GetReference().startswith('NX'):
        continue
    hole = [p for p in fp.Pads() if str(p.GetNumber()) == ''][0]
    for g in fp.GraphicalItems():
        if g.GetShape() == pcbnew.SHAPE_T_CIRCLE and g.GetLayer() == pcbnew.F_SilkS:
            r = hole.GetDrillSize().x // 2 + mm(0.3)
            g.SetCenter(hole.GetPosition())
            g.SetEnd(pcbnew.VECTOR2I(hole.GetX() + r, hole.GetY()))
for z in b.Zones():
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
if b.Zones():
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save(sys.argv[1])
print('widened', n, 'tracks')

#!/usr/bin/env python3
"""Draw the 18 short LED-to-resistor tracks by hand (the autorouter crosses them and adds vias).

All run on the FRONT with no vias, R and G passing left of the tube's unused decimal-point pad and B right of it.
That needs the decimal-point pad (LHDP) smaller than the library's 2.54 mm. Run with KiCad's Python:

    .../python3 led_links.py board.kicad_pcb [tube numbers, default all six]
"""
import sys

import pcbnew

mm = pcbnew.FromMM
LHDP_PAD = 2.0          # mm; drill stays 1.1 mm
WIDTH = 0.3
# resistor, LED pad, then the corner points as (x from the tube centre, y from the LED pad row)
PATHS = [('LR', '1', [(-1.8, 1.5), (-1.8, 9.6)]),
         ('LG', '3', [(0.63, 1.2), (-1.28, 3.11), (-1.28, 10.6)]),
         ('LB', '4', [(1.8, 1.5), (1.8, 10.6)])]


def add_links(board, tubes=range(1, 7)):
    for n in tubes:
        tube = board.FindFootprintByReference('NX%d' % n)
        led = {str(p.GetNumber()): p for p in board.FindFootprintByReference('LED%d' % n).Pads()}
        cx = sum(p.GetPosition().x for p in led.values()) // len(led)
        for p in tube.Pads():
            if str(p.GetNumber()) == 'LHDP':
                p.SetSize(pcbnew.VECTOR2I(mm(LHDP_PAD), mm(LHDP_PAD)))
            if str(p.GetNumber()) == '':                  # the centre hole marks the tube axis
                cx = p.GetPosition().x
        for res, num, corners in PATHS:
            start = led[num]
            end = [p for p in board.FindFootprintByReference('%s%d' % (res, n)).Pads() if str(p.GetNumber()) == '1'][0]
            net = start.GetNetname()
            assert end.GetNetname() == net, (n, res, net, end.GetNetname())
            for t in list(board.GetTracks()):             # replace whatever was there
                if t.GetNetname() == net:
                    board.RemoveNative(t)
            y0 = start.GetPosition().y
            pts = [start.GetPosition()] + [pcbnew.VECTOR2I(cx + mm(x), y0 + mm(y)) for x, y in corners] + [end.GetPosition()]
            for a, b in zip(pts, pts[1:]):
                t = pcbnew.PCB_TRACK(board)
                t.SetStart(a)
                t.SetEnd(b)
                t.SetWidth(mm(WIDTH))
                t.SetLayer(pcbnew.F_Cu)
                t.SetNet(start.GetNet())
                board.Add(t)


if __name__ == '__main__':
    b = pcbnew.LoadBoard(sys.argv[1])
    add_links(b, [int(a) for a in sys.argv[2:]] or range(1, 7))
    b.Save(sys.argv[1])
    print('LED links drawn')

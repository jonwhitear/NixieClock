#!/usr/bin/env python3
"""Check the LED board against the design intent and against the main board it plugs into.

Usage:  <KiCad's python3> check_led_board.py

Checks the data chain and power wiring from the netlist, then that the two boards fit together: both connectors
carry the same nets at the same positions, and every LED sits on the centre of its hole in the main board.
"""
import math
import os
import sys

import pcbnew

import check_netlist as C

HERE = os.path.dirname(os.path.abspath(__file__))
SCH = os.path.join(HERE, '..', 'led-board', 'LEDBoard.kicad_sch')
LED_PCB = os.path.join(HERE, '..', 'led-board', 'LEDBoard.kicad_pcb')
MAIN_PCB = os.path.join(HERE, '..', 'kicad', 'NixieClock.kicad_pcb')


def pads(board, ref):
    return {p.GetNumber(): (pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), p.GetNetname())
            for p in board.FindFootprintByReference(ref).Pads()}


def main():
    nets = C.load_nets(SCH)
    # LED pins: 1 data out, 2 GND, 3 +5 V, 4 data in
    C.check(nets[C.net_of(nets, 'J5', '3')] == {('J5', '3'), ('LED6', '4')}, 'data comes in on J5 pin 3 to LED6')
    for n in range(2, 7):
        C.check(nets[C.net_of(nets, 'LED%d' % n, '1')] == {('LED%d' % n, '1'), ('LED%d' % (n - 1), '4')},
                'LED%d data out should feed LED%d data in' % (n, n - 1))
    for n in range(1, 7):
        C.check(('LED%d' % n, '3') in nets['+5V'] and ('LED%d' % n, '2') in nets['GND'], 'LED%d power' % n)
        C.check(('CL%d' % n, '1') in nets['+5V'] and ('CL%d' % n, '2') in nets['GND'], 'CL%d decoupling' % n)

    board, main_board = pcbnew.LoadBoard(LED_PCB), pcbnew.LoadBoard(MAIN_PCB)
    for ref in ('J4', 'J5'):
        here, there = pads(board, ref), pads(main_board, ref)
        for num in ('1', '2', '3', '4'):
            (x1, y1, n1), (x2, y2, n2) = here[num], there[num]
            C.check(math.hypot(x1 - x2, y1 - y2) < 0.01, '%s pin %s is not over its socket' % (ref, num))
            C.check(n1 == n2, '%s pin %s carries %s here but %s on the main board' % (ref, num, n1, n2))
    for n in range(1, 7):
        hole = [p for p in main_board.FindFootprintByReference('NX%d' % n).Pads()
                if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH][0].GetPosition()
        legs = pads(board, 'LED%d' % n).values()
        cx, cy = sum(q[0] for q in legs) / 4, sum(q[1] for q in legs) / 4
        C.check(math.hypot(cx - pcbnew.ToMM(hole.x), cy - pcbnew.ToMM(hole.y)) < 0.05, 'LED%d is not under its hole' % n)

    print('LED board checks failed: %d' % len(C.failures))
    for f in C.failures:
        print('  FAIL', f)
    return 1 if C.failures else 0


if __name__ == '__main__':
    sys.exit(main())

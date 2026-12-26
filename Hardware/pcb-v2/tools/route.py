#!/usr/bin/env python3
"""Autoroute NixieClock.kicad_pcb with Freerouting, then add GND copper zones on both layers.

Run with KiCad's Python (needs `pcbnew`):

    .../Python.framework/Versions/Current/bin/python3 route.py board.kicad_pcb [passes]

Freerouting is NOT part of this repository. Point FREEROUTING at the `freerouting-cli` binary
(https://github.com/freerouting/freerouting/releases, the macOS arm64 "cli" archive).
Steps: export Specctra DSN -> freerouting -> import SES -> GND zones -> save. The DSN carries the net
classes from the .kicad_pro (HV clearance etc.), so the router respects them.
"""
import os
import subprocess
import sys
import tempfile

import pcbnew

FREEROUTING = os.environ.get('FREEROUTING', '')
mm = pcbnew.FromMM


def inset_boundary(t, um):
    """Shrink the (axis-aligned, rectangular) routing boundary of a DSN by `um` micrometres on every side."""
    import re
    m = re.search(r'\(boundary\s*\(path pcb 0\s+([^)]*)\)', t)
    nums = [float(v) for v in m.group(1).split()]
    xs, ys = nums[0::2], nums[1::2]
    x0, x1, y0, y1 = min(xs) + um, max(xs) - um, min(ys) + um, max(ys) - um
    pts = [(x0, y1), (x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    new = '(boundary\n      (path pcb 0  ' + '  '.join('%d %d' % p for p in pts) + ')'
    return t[:m.start()] + new + t[m.end():]


def route(path, passes=40):
    if not (FREEROUTING and os.path.exists(FREEROUTING)):
        raise SystemExit('set FREEROUTING to the freerouting-cli binary')
    board = pcbnew.LoadBoard(path)
    work = tempfile.mkdtemp()
    dsn, ses = os.path.join(work, 'board.dsn'), os.path.join(work, 'board.ses')
    if not pcbnew.ExportSpecctraDSN(board, dsn):
        raise SystemExit('DSN export failed')
    # KiCad writes `(resolution um 10)`; Freerouting 2.6 overflows an array on a board this size with it
    # (NegativeArraySizeException in DrillPageArray), so coarsen to 1 um units.
    t = open(dsn).read().replace('(resolution um 10)', '(resolution um 1)')
    t = inset_boundary(t, 500)       # keep copper 0.5 mm away from the board edge (rule: 0.3 mm)
    open(dsn, 'w').write(t)
    print('DSN exported:', dsn)
    r = subprocess.run([FREEROUTING, '-de', dsn, '-do', ses, '-mp', str(passes)], capture_output=True, text=True,
                       timeout=int(os.environ.get('ROUTE_TIMEOUT', '1500')))
    log = r.stdout + r.stderr
    open(os.path.join(os.path.dirname(path), 'freerouting.log'), 'w').write(log)
    tail = [l for l in log.splitlines() if l.strip()][-8:]
    print('\n'.join(tail))
    if not os.path.exists(ses):
        raise SystemExit('freerouting produced no session file')
    if not pcbnew.ImportSpecctraSES(board, ses):
        raise SystemExit('SES import failed')
    return board


def add_gnd_zones(board):
    for z in list(board.Zones()):          # re-running must not stack a second set of zones
        board.Remove(z)
    gnd = None
    for name, ni in board.GetNetsByName().items():
        if str(name) == 'GND':
            gnd = ni
    if gnd is None:
        return
    bb = board.GetBoardEdgesBoundingBox()
    inset = mm(0.5)
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        z = pcbnew.ZONE(board)
        z.SetLayer(layer)
        z.SetNet(gnd)
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetMinThickness(mm(0.25))
        z.SetLocalClearance(mm(0.3))
        z.SetThermalReliefGap(mm(0.3))
        z.SetThermalReliefSpokeWidth(mm(0.4))
        o = z.Outline()
        o.NewOutline()
        for x, y in [(bb.GetLeft() + inset, bb.GetTop() + inset), (bb.GetRight() - inset, bb.GetTop() + inset),
                     (bb.GetRight() - inset, bb.GetBottom() - inset), (bb.GetLeft() + inset, bb.GetBottom() - inset)]:
            o.Append(x, y)
        board.Add(z)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


if __name__ == '__main__':
    path = os.path.abspath(sys.argv[1])
    passes = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    b = route(path, passes)
    b.Save(path)
    print('routed, saved', path)
    add_gnd_zones(b)
    b.Save(path)
    print('GND zones added')

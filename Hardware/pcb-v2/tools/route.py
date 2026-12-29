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
import re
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


def _tokens(text):
    import re
    return re.findall(r'\(|\)|"[^"]*"|[^\s()"]+', text)


def _parse(tokens, i=0):
    """Parse tokens[i] == '(' into a nested list; returns (list, next index)."""
    out, i = [], i + 1
    while tokens[i] != ')':
        if tokens[i] == '(':
            sub, i = _parse(tokens, i)
            out.append(sub)
        else:
            out.append(tokens[i])
            i += 1
    return out, i + 1


def _dump(node):
    return '(' + ' '.join(_dump(n) if isinstance(n, list) else n for n in node) + ')'


def restrict_nets(t, patterns):
    """Keep only the nets whose name matches one of the regexes in the DSN's (network ...) section, so the router
    only routes those. Everything else stays on the board as pads/obstacles. Returns (dsn text, nets kept)."""
    import re
    rx = [re.compile(p) for p in patterns]
    keep = lambda name: any(r.fullmatch(name.strip('"')) for r in rx)
    start = t.index('(network')
    toks = _tokens(t[start:])
    net_tree, used = _parse(toks, 0)
    kept = [n for n in net_tree[1:] if n[0] == 'net' and keep(n[1])]
    names = {n[1] for n in kept}
    out = ['network']
    out += kept
    for n in net_tree[1:]:
        if n[0] == 'class':                                   # class entries list net names: drop the removed ones
            head = [n[1]] + [x for x in n[2:] if not isinstance(x, list) and x in names]
            out.append(head[:1] + head[1:] + [x for x in n[2:] if isinstance(x, list)])
        elif n[0] != 'net':
            out.append(n)
    # find where the original network block ends in the text
    depth, i, q = 0, start, False
    while True:
        ch = t[i]
        if ch == '"':
            q = not q
        elif not q:
            depth += ch == '('
            depth -= ch == ')'
            if depth == 0:
                break
        i += 1
    return t[:start] + _dump(out) + t[i + 1:], len(kept)


def guard_nets(board, patterns, extra):
    """Grow every track, via and pad of the matching nets by `extra` mm on each side. Used only on the throw-away copy
    that is exported to the router, which then stays that much further from that copper than from everything else."""
    rx = [re.compile(p) for p in patterns]
    hv = lambda item: any(r.fullmatch(item.GetNetname()) for r in rx)
    grow = 2 * mm(extra)
    for t in board.GetTracks():
        if hv(t):
            if t.Type() == pcbnew.PCB_VIA_T:
                t.SetWidth(t.GetWidth(pcbnew.F_Cu) + grow)
            else:
                t.SetWidth(t.GetWidth() + grow)
    for f in board.GetFootprints():
        for p in f.Pads():
            if hv(p):
                size = p.GetSize()
                p.SetSize(pcbnew.VECTOR2I(size.x + grow, size.y + grow))


def route(path, passes=40, only=None, clearance_um=None, width_um=None, hv_guard=None, cathode_guard=None):
    if not (FREEROUTING and os.path.exists(FREEROUTING)):
        raise SystemExit('set FREEROUTING to the freerouting-cli binary')
    board = pcbnew.LoadBoard(path)
    preserved = []
    if only:
        # Importing the router's session replaces ALL tracks, so remember the ones on nets we are not routing now
        import re
        rx = [re.compile(p) for p in only]
        for t in board.GetTracks():
            if not any(r.fullmatch(t.GetNetname()) for r in rx):
                preserved.append((t.GetNetname(), t.Duplicate()))
        print('keeping %d existing tracks/vias on other nets' % len(preserved))
    work = tempfile.mkdtemp()
    dsn, ses = os.path.join(work, 'board.dsn'), os.path.join(work, 'board.ses')
    export = board
    if hv_guard or cathode_guard:
        export = pcbnew.LoadBoard(path)
        if hv_guard:
            guard_nets(export, GROUPS['hv'], hv_guard)
        if cathode_guard:
            guard_nets(export, [r'/K[SMH]\d'], cathode_guard)
    if not pcbnew.ExportSpecctraDSN(export, dsn):
        raise SystemExit('DSN export failed')
    # KiCad writes `(resolution um 10)`; Freerouting 2.6 overflows an array on a board this size with it
    # (NegativeArraySizeException in DrillPageArray), so coarsen to 1 um units.
    t = open(dsn).read().replace('(resolution um 10)', '(resolution um 1)')
    t = inset_boundary(t, 500)       # keep copper 0.5 mm away from the board edge (rule: 0.3 mm)
    if clearance_um:
        # Freerouting enforces a class's clearance only against items of its own class, so for the HV step give every
        # class the same (large) clearance: the HV tracks then keep that distance from everything.
        import re
        t = re.sub(r'\(clearance (\d+)\)', '(clearance %d)' % clearance_um, t)
    if width_um:                          # Freerouting also ignores per-class widths: set one for the whole run
        import re
        t = re.sub(r'\(width (\d+)\)', '(width %d)' % width_um, t)
    if only:
        t, n = restrict_nets(t, only)
        print('routing only %d nets matching %s' % (n, only))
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
    for name, item in preserved:                      # put the earlier steps' routing back
        ni = board.FindNet(name)
        if ni is not None:
            item.SetNet(ni)
        board.Add(item)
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
        z.SetMinThickness(mm(0.2))
        z.SetLocalClearance(mm(0.2))
        z.SetThermalReliefGap(mm(0.2))
        z.SetThermalReliefSpokeWidth(mm(0.3))
        o = z.Outline()
        o.NewOutline()
        for x, y in [(bb.GetLeft() + inset, bb.GetTop() + inset), (bb.GetRight() - inset, bb.GetTop() + inset),
                     (bb.GetRight() - inset, bb.GetBottom() - inset), (bb.GetLeft() + inset, bb.GetBottom() - inset)]:
            o.Append(x, y)
        board.Add(z)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


# named groups of nets for step-by-step routing
GROUPS = {
    'hv': [r'/HV', r'/ANBUS_.*', r'/QPB_.*', r'/QNC_.*', r'Net-\(NX\d-PadA\)'],
    'power': [r'\+5V', r'/VIN_RAW'],
    'cathode': [r'/K[SMH]\d'],                                                       # tube cathodes, to the drivers
    'logic': [r'/[SMH]_B\d', r'/SEL_[TU]', r'/QNB_[TU]'],                             # Pi to drivers and anode switches
    'switch': [r'/HV_EN', r'/HV_ON', r'Net-\(QH1-B\)',                              # HV module enable
               r'Net-\(QL\d-C\)', r'Net-\(LED\d-[RGB]K\)', r'Net-\(QL\d-B\)', r'/PWM_[RGB]'],    # LED backlight
}

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('board')
    ap.add_argument('--passes', type=int, default=40)
    ap.add_argument('--group', choices=sorted(GROUPS), help='route only this group of nets (others stay as obstacles)')
    ap.add_argument('--nets', help='comma-separated regexes of net names to route, e.g. "/HV,/ANBUS_.*"')
    ap.add_argument('--clearance', type=float, help='override every clearance in the router input, in mm (HV step: 0.95)')
    ap.add_argument('--width', type=float, help='override every track width in the router input, in mm')
    ap.add_argument('--zones', action='store_true', help='also add the GND zones when done')
    ap.add_argument('--hv-guard', type=float, help='keep this much EXTRA distance (mm) from HV copper; not for the HV step')
    ap.add_argument('--cathode-guard', type=float, help='keep this much EXTRA distance (mm) from cathode copper')
    a = ap.parse_args()
    path = os.path.abspath(a.board)
    only = GROUPS[a.group] if a.group else (a.nets.split(',') if a.nets else None)
    b = route(path, a.passes, only, int(a.clearance * 1000) if a.clearance else None,
              int(a.width * 1000) if a.width else None, a.hv_guard, a.cathode_guard)
    b.Save(path)
    print('routed, saved', path)
    if a.zones or not only:
        add_gnd_zones(b)
        b.Save(path)
        print('GND zones added')

#!/usr/bin/env python3
"""Build the Nixie Clock v2 PCB (placement only) from the schematic netlist.

Run with KiCad's own Python (it provides the `pcbnew` module):

    /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 gen_pcb.py [out.kicad_pcb]

What it does
  * exports the netlist from ../kicad/NixieClock.kicad_sch with kicad-cli (single source of truth),
  * creates a 150 x 65 mm two-layer board with the four mounting holes 4 mm in from the corners,
  * puts the six tubes, their LEDs and the mounting holes on the FRONT; everything else goes on the BACK,
  * places the fixed parts (tubes at the v1 spacing, driver sockets, Pi socket) and packs the rest next to the
    parts they connect to,
  * assigns every pad its net, writes the net classes (HV clearance etc.) into the .kicad_pro.
Routing is a separate step (route.py): this file only decides where parts go.

All numbers that come from the owner's v1 board or are guesses are in the CONFIG block below.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbnew          # noqa: E402  (KiCad's python)
import sexpr           # noqa: E402

KICAD_CLI = os.environ.get('KICAD_CLI', '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')
FP_DIR = os.environ.get('KICAD_FOOTPRINT_DIR', '/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints')
NIXIE_MOD = os.environ.get('NIXIE_MOD', os.path.expanduser(
    '~/Documents/Development/Eagle-and-KiCAD-Nixie-Libs/nixies-us.mod'))
KICAD_DIR = os.path.join(HERE, '..', 'kicad')
SCH = os.path.join(KICAD_DIR, 'NixieClock.kicad_sch')

# ----------------------------------------------------------------------------- CONFIG
BOARD_W, BOARD_H = 150.0, 65.0           # fixed by the case
ORIGIN = (40.0, 40.0)                    # where the board's top-left corner sits on the KiCad page
# Tube centres (mm from the board's top-left), measured from the v1 Fritzing file: pairs 22.9 mm apart, 27.9 mm between pairs.
TUBE_Y = 27.4
TUBE_X = {6: 12.13, 5: 34.96, 4: 62.80, 3: 85.79, 2: 113.69, 1: 136.52}      # NX6 (hours tens) ... NX1 (seconds units)
# Mounting holes (M3 clearance 3.2 mm), 4 mm in from each edge so the screw heads sit on the board (v1's were uneven).
HOLES = [(4.0, 4.0), (146.0, 4.0), (146.0, 61.0), (4.0, 61.0)]
LED_HOLE = 5.3                           # enlarged centre hole: the 5 mm LED goes through it from the back
LED_HOLE_DY = -4.3                       # hole moved north (towards pin 6) to clear the nipple under the tube; limit: LED rim vs pin 6 pad
LED_PAD_Y0 = -0.9                        # top of the LED pads from the tube centre: pad centres in line with cathodes 3 and 9
LED_PAD_W, LED_PAD_L = 1.07, 1.8         # four plated holes at the LED's 1.27 mm leg pitch; the legs are bent over and pushed through
LED_DY_UNUSED = 19.0                            # LED centre below its tube centre, on the tube side (a guess: see README)
EDGE_MARGIN = 1.2
GAP = 0.9                                # minimum gap between packed parts (bounding boxes)
PI_HEADER_CENTRE = (34.0, 60.4)          # 2x20 socket along the bottom edge; the Pi Zero hangs behind the board
PI_KEEPOUT = (1.0, 33.0, 67.0, 64.0)   # region the Pi Zero (65 x 30 mm) covers: only low parts allowed there
DRIVER_Y = 9.6                           # K155ID1 sockets in the top band, above their tube pair
# the anode-switch circuit is packed as one compact block, before everything else, around this point
CLUSTER = ['R1', 'RD1', 'QN1', 'QP1', 'QN2', 'QP2', 'RD2', 'RC1', 'RE1', 'RG1', 'RP1', 'RC2', 'RE2', 'RG2', 'RP2', 
           'QH1', 'RH1', 'RH2', 'RH3']      # the whole high-voltage / HV-control circuit stays together
CLUSTER_CENTRE = (125.0, 46.0)           # ... near the HV terminal block J2, by mounting hole H3 (bottom right)
# screw terminals (centre x, y, rotation); wire entry must face the board edge they sit on (their entry is at the footprint's top)
TERMINALS = {'J2': (127.0, 59.0, 180),   # HV module: bottom edge, bottom-right corner by H3
             'J1': (105.5, 7.0, 0),      # 5 V power: top edge, next to the smoothing capacitor C1
             'C1': (91.5, 9.0, 0)}       # 1000 uF smoothing capacitor, right beside J1
LED_R_DX = (-4.8, -1.6, 1.6)            # x of the R, G, B resistor columns from the tube centre
LED_R_TOP = 39.8                        # y of their upper (LED end) pads
COPYRIGHT = '© Jon Whitear - jon@whitear.org'
TP1_DX = 6.0                             # TP1 sits this far beyond J2's HV terminal, along the edge
RA_DX, RA_DY = 2.0, 3.4                 # anode resistor top pad, from the tube anode pin
J2_TARGET = (104.0, 12.0)                # HV module terminal block: next to the power terminal, at the top edge
HV_CENTRE_UNUSED = (122.0, 51.5)                # the module plugs into J2 and floats above the board: only tall parts keep out
TALL = {'C1', 'F1', 'D2', 'J1', 'J2', 'U1', 'U2', 'U3', 'J3'}      # not allowed under the Pi
RAILS = {'+5V', 'GND', 'HV'}

mm = pcbnew.FromMM


def V(x, y):
    return pcbnew.VECTOR2I(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))


def tomm(v):
    return pcbnew.ToMM(v)


# ----------------------------------------------------------------------------- netlist

def load_netlist():
    out = os.path.join(tempfile.mkdtemp(), 'nl.net')
    subprocess.run([KICAD_CLI, 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', out, SCH], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    root = sexpr.parse(open(out).read())
    comps = {}
    for c in sexpr.find(sexpr.get(root, 'components'), 'comp'):
        ref = str(sexpr.get(c, 'ref')[1])
        if ref.startswith('#'):
            continue
        comps[ref] = dict(value=str(sexpr.get(c, 'value')[1]), fp=str(sexpr.get(c, 'footprint')[1]))
    nets = {}
    for n in sexpr.find(sexpr.get(root, 'nets'), 'net'):
        name = str(sexpr.get(n, 'name')[1])
        nodes = [(str(sexpr.get(x, 'ref')[1]), str(sexpr.get(x, 'pin')[1])) for x in sexpr.find(n, 'node')]
        nodes = [x for x in nodes if not x[0].startswith('#')]
        if nodes:
            nets[name] = nodes
    return comps, nets


def load_footprint(lib_id):
    lib, name = lib_id.split(':', 1)
    path = NIXIE_MOD if lib == 'nixies-us' else os.path.join(FP_DIR, lib + '.pretty')
    fp = pcbnew.FootprintLoad(path, name)
    if fp is None:
        raise SystemExit('footprint not found: %s' % lib_id)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


# ----------------------------------------------------------------------------- geometry helpers

def bbox_mm(fp):
    b = fp.GetBoundingBox(False)
    return (tomm(b.GetLeft()) - ORIGIN[0], tomm(b.GetTop()) - ORIGIN[1],
            tomm(b.GetRight()) - ORIGIN[0], tomm(b.GetBottom()) - ORIGIN[1])


def place(fp, x, y, rot=0.0, back=False):
    """Put the footprint's origin at (x, y) with the given rotation; flip it to the back if asked."""
    if fp.GetLayer() == pcbnew.B_Cu:
        fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(0)
    fp.SetPosition(V(x, y))
    if back:
        fp.Flip(V(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(rot if not back else -rot)
    fp.SetPosition(V(x, y))


def overlaps(a, b, gap=0.0):
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])


# ----------------------------------------------------------------------------- the board

def build(out_path):
    comps, nets = load_netlist()
    board = pcbnew.CreateEmptyBoard()
    board.SetCopperLayerCount(2)

    netinfo = {}
    for name in nets:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netinfo[name] = ni
    pinnet = {}
    for name, nodes in nets.items():
        for ref, pin in nodes:
            pinnet[(ref, pin)] = name

    fps = {}
    for ref, c in sorted(comps.items()):
        fp = load_footprint(c['fp'])
        fp.SetReference(ref)
        fp.SetValue(c['value'])
        for pad in fp.Pads():
            n = pinnet.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(netinfo[n])
        board.Add(fp)
        fps[ref] = fp

    # ---- outline
    def line(x1, y1, x2, y2):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(V(x1, y1))
        s.SetEnd(V(x2, y2))
        s.SetWidth(mm(0.1))
        board.Add(s)
    for a, b in [((0, 0), (BOARD_W, 0)), ((BOARD_W, 0), (BOARD_W, BOARD_H)),
                 ((BOARD_W, BOARD_H), (0, BOARD_H)), ((0, BOARD_H), (0, 0))]:
        line(a[0], a[1], b[0], b[1])

    placed = {}          # ref -> bbox (board mm), for packing
    pads_front = []      # through-hole obstacles for BOTH sides: (x0, y0, x1, y1)

    def fix(ref, x, y, rot=0, back=False):
        fp = fps[ref]
        place(fp, x, y, rot, back)
        placed[ref] = bbox_mm(fp)
        return fp

    # ---- front side: tubes, LEDs, holes
    for n, tx in TUBE_X.items():
        fix('NX%d' % n, tx, TUBE_Y)
        pads_front.append((tx - 10.5, TUBE_Y - 10.5, tx + 10.5, TUBE_Y + 10.5))
        # the 5 mm LED is pushed through the tube's centre hole from the back (dome to the front, rim on the back)
        # and its four legs are bent over and pushed back through four plated holes south of the hole
        # the library footprint's pin ring is not centred on its origin (the centre hole is ~0.5 mm off): centre the
        # RING on the tube position, and put the centre hole and the LED holes on the same axis
        nxf = fps['NX%d' % n]
        for p in nxf.Pads():                  # unused decimal-point pin: smaller pad, so two LED tracks fit beside it
            if str(p.GetNumber()) == 'LHDP':
                p.SetSize(pcbnew.VECTOR2I(mm(2.0), mm(2.0)))
        ring = [tomm(p.GetX()) - ORIGIN[0] for p in nxf.Pads() if str(p.GetNumber()) != '']
        ring_cx = (min(ring) + max(ring)) / 2.0
        fix('NX%d' % n, tx - (ring_cx - tx), TUBE_Y)
        for p in nxf.Pads():
            if str(p.GetNumber()) == '':
                p.SetDrillSize(pcbnew.VECTOR2I(mm(LED_HOLE), mm(LED_HOLE)))
                p.SetSize(pcbnew.VECTOR2I(mm(LED_HOLE), mm(LED_HOLE)))
                p.SetPosition(V(tx, TUBE_Y + LED_HOLE_DY))
        led = fps['LED%d' % n]
        # The LED is a back-side part: its footprint is on B.Cu. Check (printed below) that pad 1 is the LEFT pad, as seen from
        # the front: the dome faces the front, so a mirrored order would cross the red/green/blue legs. The origin is
        # chosen so its row of four through-holes sits centred on the tube, south of the widened hole.
        place(led, 0, 0, 0, back=True)
        xs = [tomm(p.GetX()) - ORIGIN[0] for p in led.Pads()]
        ys = [tomm(p.GetY()) - ORIGIN[1] for p in led.Pads()]
        cx0, cy0 = sum(xs) / len(xs), sum(ys) / len(ys)
        for p in led.Pads():
            p.SetShape(pcbnew.PAD_SHAPE_OVAL)                   # plated through-hole, slim oval: 1.27 mm leg pitch
            p.SetDrillSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
            p.SetSize(pcbnew.VECTOR2I(mm(LED_PAD_W), mm(LED_PAD_L)))
        place(led, tx - cx0, TUBE_Y + LED_PAD_Y0 + LED_PAD_L / 2.0 - cy0, 0, back=True)
        px = {str(p.GetNumber()): p.GetX() for p in led.Pads()}
        assert px['1'] < px['2'] < px['3'] < px['4'], 'LED%d pad order is mirrored' % n
        # keep parts off the back of the LED rim (dia ~5.8 mm) and off its pads
        placed['LED%d' % n] = (tx - 3.4, TUBE_Y + LED_HOLE_DY - 3.4, tx + 3.4, TUBE_Y + LED_PAD_Y0 + LED_PAD_L + 0.4)
        pads_front.append(placed['LED%d' % n])
    for i, (hx, hy) in enumerate(HOLES):
        fix('H%d' % (i + 1), hx, hy)
        pads_front.append((hx - 3.6, hy - 3.6, hx + 3.6, hy + 3.6))

    # ---- back side: fixed parts
    fix('J3', PI_HEADER_CENTRE[0], PI_HEADER_CENTRE[1], rot=90, back=True)
    for ref, a, b in [('U3', 5, 6), ('U2', 3, 4), ('U1', 1, 2)]:
        fix(ref, (TUBE_X[a] + TUBE_X[b]) / 2.0, DRIVER_Y, rot=90, back=True)
    # centre the sockets and the header on their targets using the real bounding boxes
    for ref, cx, cy in [('J3', PI_HEADER_CENTRE[0], PI_HEADER_CENTRE[1])] + \
            [(r, (TUBE_X[a] + TUBE_X[b]) / 2.0, DRIVER_Y) for r, a, b in [('U3', 5, 6), ('U2', 3, 4), ('U1', 1, 2)]]:
        b = placed[ref]
        fp = fps[ref]
        dx, dy = cx - (b[0] + b[2]) / 2.0, cy - (b[1] + b[3]) / 2.0
        fp.SetPosition(pcbnew.VECTOR2I(fp.GetPosition().x + mm(dx), fp.GetPosition().y + mm(dy)))
        placed[ref] = bbox_mm(fp)

    for ref, (cx, cy, trot) in TERMINALS.items():                     # screw terminals on the bottom edge, bottom-right corner
        fix(ref, cx, cy, rot=trot, back=True)
        b = placed[ref]
        fp = fps[ref]
        dx, dy = cx - (b[0] + b[2]) / 2.0, cy - (b[1] + b[3]) / 2.0
        fp.SetPosition(pcbnew.VECTOR2I(fp.GetPosition().x + mm(dx), fp.GetPosition().y + mm(dy)))
        placed[ref] = bbox_mm(fp)
        pads_front.append(placed[ref])

    # HV test point TP1 right beside J2, level with it, just past the HV terminal (pin 4)
    j2 = fps['J2']
    hvpad = [p for p in j2.Pads() if str(p.GetNumber()) == '4'][0]
    tp = fps['TP1']
    jb = placed['J2']
    side = -1 if tomm(hvpad.GetX()) - ORIGIN[0] < (jb[0] + jb[2]) / 2.0 else 1      # the end of J2 that the HV pin is at
    place(tp, tomm(hvpad.GetX()) - ORIGIN[0] + side * TP1_DX, (jb[1] + jb[3]) / 2.0, 0, back=True)
    placed['TP1'] = bbox_mm(tp)
    pads_front.append(placed['TP1'])

    # Resistors run north-south under their tubes, the end that feeds the tube or LED at the top.
    def upright(ref, top_pad, x, y, back):
        """Place ref vertically with pad `top_pad` at (x, y) and its other pad below it."""
        fp = fps[ref]
        for rot in (90, 270):
            place(fp, 0, 0, rot, back=back)
            q = {str(p.GetNumber()): (tomm(p.GetX()) - ORIGIN[0], tomm(p.GetY()) - ORIGIN[1]) for p in fp.Pads()}
            if q[top_pad][1] < q['2' if top_pad == '1' else '1'][1]:
                break
        place(fp, x - q[top_pad][0], y - q[top_pad][1], rot, back=back)
        placed[ref] = bbox_mm(fp)
        pads_front.append(placed[ref])               # holes go through the board: keep both sides clear
    for n, tx in TUBE_X.items():
        # LED resistors (front), in the same R, G, B order as the LED holes so the tracks fan out without crossing;
        # pad 1 (the LED end) at the top
        for col, dx in zip('RGB', LED_R_DX):
            upright('L%s%d' % (col, n), '1', tx + dx, LED_R_TOP, back=False)
        # anode resistor (back): pad 2 (the tube end) just below the tube's anode pin
        apad = [p for p in fps['NX%d' % n].Pads() if str(p.GetNumber()) == 'A'][0]
        ax, ay = tomm(apad.GetX()) - ORIGIN[0], tomm(apad.GetY()) - ORIGIN[1]
        upright('RA%d' % n, '2', ax + RA_DX, ay + RA_DY, back=True)

    tall_zones = [PI_KEEPOUT]
    obstacles = list(pads_front) + [placed[r] for r in placed if r.startswith(('J3', 'U'))]

    # ---- pack the rest
    remaining = [r for r in comps if r not in placed]
    nets_of = {}
    for name, nodes in nets.items():
        if name in RAILS or len(nodes) > 4:        # buses would pull every part toward the middle
            continue
        for ref, _ in nodes:
            nets_of.setdefault(ref, []).append(name)

    def pad_pos(ref, pin_name):
        for p in fps[ref].Pads():
            if p.GetNumber() == pin_name:
                return tomm(p.GetX()) - ORIGIN[0], tomm(p.GetY()) - ORIGIN[1]
        return None

    def target(ref):
        pts = []
        for nname in nets_of.get(ref, []):
            for r2, pin in nets[nname]:
                if r2 != ref and r2 in placed:
                    q = pad_pos(r2, pin)
                    if q:
                        pts.append(q)
        if not pts:
            return None
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

    gap_now = [GAP]

    def rect_ok(r, ref):
        if r[0] < EDGE_MARGIN or r[1] < EDGE_MARGIN or r[2] > BOARD_W - EDGE_MARGIN or r[3] > BOARD_H - EDGE_MARGIN:
            return False
        if ref in TALL and any(overlaps(r, z) for z in tall_zones):
            return False
        return not any(overlaps(r, o, gap_now[0]) for o in obstacles)

    if os.environ.get('PCB_DEBUG'):
        for o in obstacles:
            print('OBST', [round(v, 1) for v in o])
        print('TALL', tall_zones)
    unplaced = []
    rounds = 0
    retry = [0.6, 0.4, 0.3]                  # if parts do not fit, squeeze the gap a little and try the leftovers again
    while (remaining or (unplaced and retry)) and rounds < 400:
        if not remaining:
            gap_now[0] = retry.pop(0)
            print('retrying', unplaced, 'with gap', gap_now[0])
            remaining, unplaced = unplaced, []
        rounds += 1
        cand = [(target(r), r) for r in remaining]
        talls = [c for c in cand if c[1] in TALL]
        with_t = [c for c in cand if c[0]]
        clus = [c for c in cand if c[1] in CLUSTER]
        if talls:
            pool = talls
        elif clus:
            pool = clus                       # place the whole anode-switch block first, together
        else:
            pool = with_t if with_t else cand
        # biggest first among those that have a placed neighbour
        def area(r):
            b = bbox_mm(fps[r])
            return (b[2] - b[0]) * (b[3] - b[1])
        if pool is clus:
            t, ref = min(clus, key=lambda c: CLUSTER.index(c[1]))   # in list order: transistors first, then their resistors
        else:
            t, ref = max(pool, key=lambda c: area(c[1]))
        if ref == 'J2':
            t = J2_TARGET
        elif ref == 'R1':                    # HV bleeder: beside J2's HV terminal (and TP1)
            t = ((placed['TP1'][0] + placed['TP1'][2]) / 2.0, (placed['TP1'][1] + placed['TP1'][3]) / 2.0)
        elif ref in ('RD1', 'RD2'):          # anode bus pull-downs: beside the bus end of RA1 / RA2, near QP1 / QP2
            ra = placed['RA1' if ref == 'RD1' else 'RA2']
            t = (ra[0] - 2.0 if ref == 'RD1' else (ra[0] + ra[2]) / 2.0, ra[3] - 2.0)
        elif ref == 'D2':                    # the TVS clamp belongs at the power input
            t = (TERMINALS['J1'][0], TERMINALS['J1'][1])
        elif ref in CLUSTER and (t is None or ref == 'QN1'):
            t = CLUSTER_CENTRE
        elif t is None:
            t = (BOARD_W / 2.0, BOARD_H / 2.0)
        best = None
        for rot in (0, 90):
            place(fps[ref], 0, 0, rot, back=True)
            b0 = bbox_mm(fps[ref])
            cx0, cy0 = (b0[0] + b0[2]) / 2.0, (b0[1] + b0[3]) / 2.0
            w, h = b0[2] - b0[0], b0[3] - b0[1]
            # candidate centres on a 0.5 mm grid, nearest to the target first
            for ring in range(0, 260):
                found = None
                step = 0.5
                for ix in range(-ring, ring + 1):
                    for iy in range(-ring, ring + 1):
                        if max(abs(ix), abs(iy)) != ring:
                            continue
                        cx, cy = t[0] + ix * step, t[1] + iy * step
                        r = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                        if rect_ok(r, ref):
                            d = math.hypot(cx - t[0], cy - t[1])
                            if found is None or d < found[0]:
                                found = (d, cx, cy, r)
                if found:
                    if best is None or found[0] < best[0]:
                        best = (found[0], rot, found[1], found[2], found[3], (cx0, cy0))
                    break
        if best is None:
            unplaced.append(ref)
            remaining.remove(ref)
            continue
        d, rot, cx, cy, r, (cx0, cy0) = best
        place(fps[ref], cx - cx0, cy - cy0, rot, back=True)
        placed[ref] = bbox_mm(fps[ref])
        obstacles.append(placed[ref])
        remaining.remove(ref)
    if unplaced:
        print('COULD NOT PLACE:', unplaced)

    # ---- silkscreen on the front: copyright line along the top edge (clear of the mounting holes and the pads)
    t = pcbnew.PCB_TEXT(board)
    t.SetText(COPYRIGHT)
    t.SetLayer(pcbnew.F_SilkS)
    t.SetPosition(V(BOARD_W / 2.0, 2.4))
    t.SetTextSize(pcbnew.VECTOR2I(mm(1.0), mm(1.0)))
    t.SetTextThickness(mm(0.15))
    board.Add(t)
    board.Save(out_path)
    return board, fps, placed, unplaced


def write_project_rules(pro_path):
    """Net classes: HV nets need big clearance, cathodes medium, power wide tracks."""
    d = json.load(open(pro_path)) if os.path.exists(pro_path) else {}
    base = {'bus_width': 12, 'clearance': 0.2, 'diff_pair_gap': 0.25, 'diff_pair_via_gap': 0.25, 'diff_pair_width': 0.2,
            'line_style': 0, 'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'pcb_color': 'rgba(0, 0, 0, 0.000)',
            'schematic_color': 'rgba(0, 0, 0, 0.000)', 'track_width': 0.25, 'via_diameter': 0.8, 'via_drill': 0.4,
            'wire_width': 6}

    def cls(name, **kw):
        c = dict(base)
        c['name'] = name
        c.update(kw)
        return c
    classes = [cls('Default'),
               cls('HV', clearance=0.9, track_width=0.4),
               cls('Cathode', clearance=0.6, track_width=0.25),
               cls('Power', clearance=0.2, track_width=0.6, via_diameter=0.9, via_drill=0.45)]
    patterns = [('HV', '/HV'), ('HV', '/ANBUS_*'), ('HV', 'Net-(NX?-PadA)'), ('HV', '/QNC_*'), ('HV', '/QPB_*'),
                ('Cathode', '/KS*'), ('Cathode', '/KM*'), ('Cathode', '/KH*'),
                ('Power', '+5V'), ('Power', 'GND'), ('Power', '/VIN_RAW')]
    d['net_settings'] = {'classes': classes, 'meta': {'version': 4}, 'net_colors': None, 'netclass_assignments': None,
                         'netclass_patterns': [{'netclass': c, 'pattern': p} for c, p in patterns]}
    ds = d.setdefault('board', {}).setdefault('design_settings', {})
    rules = ds.setdefault('rules', {})
    rules.update({'min_clearance': 0.2, 'min_track_width': 0.2, 'min_through_hole_diameter': 0.3, 'min_via_diameter': 0.6,
                  'min_copper_edge_clearance': 0.3, 'min_hole_to_hole': 0.25, 'min_hole_clearance': 0.25,
                  'min_silk_clearance': 0.0})
    json.dump(d, open(pro_path, 'w'), indent=2)
    open(pro_path, 'a').write('\n')


if __name__ == '__main__':
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(KICAD_DIR, 'NixieClock.kicad_pcb'))
    write_project_rules(os.path.splitext(out)[0] + '.kicad_pro')
    board, fps, placed, unplaced = build(out)
    print('wrote', out, '(%d footprints)' % len(fps))
    sys.exit(1 if unplaced else 0)

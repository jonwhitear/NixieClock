#!/usr/bin/env python3
"""Route the cathodes and then the Pi control lines in a fixed, readable order.

For each pair of tubes and their driver:
  1. drop cathodes 1-5 from the LEFT tube to the driver, and cathodes 6-0 from the RIGHT tube (back layer preferred),
  2. run the cross-link for each cathode between the two tubes (front layer preferred),
then
  3. the lines from the Pi header (and the anode-switch base lines).

Every stage is routed on a 0.254 mm grid keeping the net-class clearances. Within a stage the connections negotiate for
space: each may at first cross the others at a price that rises until nothing overlaps. Earlier stages are fixed unless
a later one cannot fit, in which case they are allowed to move too. Run with KiCad's Python:

    .../python3 route_bus.py board.kicad_pcb
"""
import heapq
import math
import random
import re
import sys

import pcbnew

mm, tomm = pcbnew.FromMM, pcbnew.ToMM
GRID, WIDTH, VIA, DRILL = 0.254, 0.25, 0.6, 0.3
EDGE, MARGIN = 0.5, 0.03
VIA_COST, WRONG_LAYER = 40.0, 1.25
CLEAN_VIA_COST = 250.0                        # in grid steps (about 60 mm of track)
LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
F, B = 0, 1
CLASSES = {'k': 0.6, 'l': 0.2}                                     # cathode and logic clearance
PAIRS = [('U1', 'S', 'NX2', 'NX1'), ('U2', 'M', 'NX4', 'NX3'), ('U3', 'H', 'NX6', 'NX5')]   # driver, net, left, right
GND_LINKS = [('CD3', '2')]
LOGIC = re.compile(r'/[SMH]_B\d|/SEL_[TU]|/QNB_[TU]')


class Grid:
    def __init__(self, b):
        self.b = b
        bb = b.GetBoardEdgesBoundingBox()
        self.x0, self.y0 = tomm(bb.GetLeft()), tomm(bb.GetTop())
        self.nx, self.ny = int(tomm(bb.GetWidth()) / GRID) + 1, int(tomm(bb.GetHeight()) / GRID) + 1
        self.n = self.nx * self.ny
        self.fixed = {(c, k): {} for c in CLASSES for k in ('track', 'via')}      # cell -> netname or '*'
        self.no_via = set()
        self.stamp_fixed()

    def cell(self, i, j, l):
        return l * self.n + j * self.nx + i

    def split(self, c):
        l, r = divmod(c, self.n)
        j, i = divmod(r, self.nx)
        return i, j, l

    def point(self, c):
        i, j, _ = self.split(c)
        return pcbnew.VECTOR2I(mm(self.x0 + i * GRID), mm(self.y0 + j * GRID))

    def segment(self, ax, ay, bx, by, r, layers):
        """Cells closer than r to the segment a-b (absolute mm)."""
        dx, dy = bx - ax, by - ay
        for i in range(max(0, int((min(ax, bx) - r - self.x0) / GRID)),
                       min(self.nx, int((max(ax, bx) + r - self.x0) / GRID) + 2)):
            for j in range(max(0, int((min(ay, by) - r - self.y0) / GRID)),
                           min(self.ny, int((max(ay, by) + r - self.y0) / GRID) + 2)):
                x, y = self.x0 + i * GRID, self.y0 + j * GRID
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                if math.hypot(x - ax - t * dx, y - ay - t * dy) < r:
                    for l in layers:
                        yield self.cell(i, j, l)

    def mark(self, cells, key, net):
        d = self.fixed[key]
        for c in cells:
            if d.setdefault(c, net) != net:
                d[c] = '*'

    def stamp_fixed(self):
        self.rects = []
        items = []                                                  # (a, b, radius of copper, clearance, layers, net)
        for t in self.b.GetTracks():
            via = t.Type() == pcbnew.PCB_VIA_T
            layers = (F, B) if via else (LAYERS.index(t.GetLayer()),)
            w = tomm(t.GetWidth(pcbnew.F_Cu) if via else t.GetWidth())
            a, z = t.GetStart(), t.GetEnd()
            items.append(((tomm(a.x), tomm(a.y)), (tomm(z.x), tomm(z.y)), w / 2,
                          tomm(t.GetOwnClearance(LAYERS[layers[0]])), layers, t.GetNetname()))
        for f in self.b.GetFootprints():
            for p in f.Pads():
                c, box = p.GetPosition(), p.GetBoundingBox()
                w, h = tomm(box.GetWidth()), tomm(box.GetHeight())
                x, y = tomm(c.x), tomm(c.y)
                clear = max(0.25, tomm(p.GetOwnClearance(pcbnew.F_Cu)))
                net = p.GetNetname() or '*'
                long = max(w, h) - min(w, h)                        # an oblong pad is a thick segment
                a = (x - long / 2, y) if w > h else (x, y - long / 2)
                z = (x + long / 2, y) if w > h else (x, y + long / 2)
                if p.GetShape(pcbnew.F_Cu) in (pcbnew.PAD_SHAPE_CIRCLE, pcbnew.PAD_SHAPE_OVAL):
                    items.append((a, z, min(w, h) / 2, clear, (F, B), net))
                else:                                               # square-cornered pad: keep clear of the rectangle
                    self.rects.append((x - w / 2, y - h / 2, x + w / 2, y + h / 2, clear, net))
                for c in self.segment(a[0], a[1], z[0], z[1], min(w, h) / 2 + VIA / 2, (F,)):
                    self.no_via.add(c % self.n)                     # never a via on top of a pad
        for a, z, rad, clear, layers, net in items:
            for name, own in CLASSES.items():
                for kind, half in (('track', WIDTH / 2), ('via', VIA / 2)):
                    r = rad + half + max(own, clear) + MARGIN
                    self.mark(self.segment(a[0], a[1], z[0], z[1], r, layers), (name, kind), net)
        for x0, y0, x1, y1, clear, net in self.rects:
            for name, own in CLASSES.items():
                for kind, half in (('track', WIDTH / 2), ('via', VIA / 2)):
                    r = half + max(own, clear) + MARGIN
                    cells = []
                    for i in range(max(0, int((x0 - r - self.x0) / GRID)), min(self.nx, int((x1 + r - self.x0) / GRID) + 2)):
                        for j in range(max(0, int((y0 - r - self.y0) / GRID)), min(self.ny, int((y1 + r - self.y0) / GRID) + 2)):
                            x, y = self.x0 + i * GRID, self.y0 + j * GRID
                            if math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) < r:
                                cells += [self.cell(i, j, F), self.cell(i, j, B)]
                    self.mark(cells, (name, kind), net)
            for c in self.segment((x0 + x1) / 2, (y0 + y1) / 2, (x0 + x1) / 2, (y0 + y1) / 2,
                                  min(x1 - x0, y1 - y0) / 2 + VIA / 2, (F,)):
                self.no_via.add(c % self.n)
        for c_key, d in self.fixed.items():
            half = WIDTH / 2 if c_key[1] == 'track' else VIA / 2
            lim = int((EDGE + half) / GRID) + 1
            for i in range(self.nx):
                for j in range(self.ny):
                    if i < lim or j < lim or i >= self.nx - lim or j >= self.ny - lim:
                        d[self.cell(i, j, F)] = d[self.cell(i, j, B)] = '*'


class Conn:
    def __init__(self, stage, net, cls, sources, targets, layer):
        self.stage, self.net, self.cls, self.layer = stage, net, cls, layer
        self.sources, self.targets = sources, targets               # pads
        self.path = None
        self.stamp = None


class Router:
    def __init__(self, grid):
        self.g = grid
        self.use = {(c, k): {} for c in CLASSES for k in ('track', 'via')}      # cell -> {net: count}
        self.hist = {}
        self.offsets = {}
        for a, ca in CLASSES.items():
            for b, cb in CLASSES.items():
                for ka, ha in (('track', WIDTH / 2), ('via', VIA / 2)):
                    for kb, hb in (('track', WIDTH / 2), ('via', VIA / 2)):
                        r = (ha + hb + max(ca, cb) + MARGIN) / GRID
                        self.offsets[a, ka, b, kb] = [(i, j) for i in range(-6, 7) for j in range(-6, 7)
                                                      if math.hypot(i, j) < r]
        self.pad_cells = {}

    def padcells(self, pad):
        key = (pad.GetPosition().x, pad.GetPosition().y)
        if key not in self.pad_cells:
            x, y = tomm(key[0]), tomm(key[1])
            box = pad.GetBoundingBox()
            r = max(0.2, min(tomm(box.GetWidth()), tomm(box.GetHeight())) / 2 - 0.3)
            self.pad_cells[key] = list(self.g.segment(x, y, x, y, r, (F, B)))
        return self.pad_cells[key]

    def footprint(self, c):
        """Cells that the path of connection c denies to other nets, per (class, kind)."""
        g = self.g
        cells = set(c.path)
        vias = {s % g.n for s, t in zip(c.path, c.path[1:]) if s % g.n == t % g.n}
        out = {}
        for name in CLASSES:
            for kind in ('track', 'via'):
                mine = set()
                for s in cells:
                    i, j, l = g.split(s)
                    isvia = s % g.n in vias
                    for di, dj in self.offsets[name, kind, c.cls, 'via' if isvia else 'track']:
                        x, y = i + di, j + dj
                        if 0 <= x < g.nx and 0 <= y < g.ny:
                            mine.add(g.cell(x, y, l))
                out[name, kind] = mine
        return out

    def add(self, c, sign):
        if c.path is None:
            return
        if sign > 0:
            c.stamp = self.footprint(c)
        for key, cells in c.stamp.items():
            d = self.use[key]
            for s in cells:
                nets = d.setdefault(s, {})
                nets[c.net] = nets.get(c.net, 0) + sign
                if not nets[c.net]:
                    del nets[c.net]
                    if not nets:
                        del d[s]

    def others(self, key, s, net):
        nets = self.use[key].get(s)
        if not nets:
            return 0
        return len(nets) - (net in nets)

    def search(self, c, own_cells, penalty):
        g = self.g
        fixed_t, fixed_v = g.fixed[c.cls, 'track'], g.fixed[c.cls, 'via']
        key_t, key_v = (c.cls, 'track'), (c.cls, 'via')
        net = c.net
        targets = set()
        for p in c.targets:
            targets.update(self.padcells(p))
        targets.update(own_cells)
        starts = set()
        for p in c.sources:
            starts.update(self.padcells(p))
        pts = [g.split(t)[:2] for p in c.targets for t in self.padcells(p)[:1]]

        def h(i, j):
            if own_cells:
                return 0.0
            return min(max(abs(i - x), abs(j - y)) + 0.414 * min(abs(i - x), abs(j - y)) for x, y in pts) * 0.99

        best = {s: 0.0 for s in starts}
        prev = {}
        heap = [(0.0, 0.0, s) for s in starts]
        heapq.heapify(heap)
        nx, ny, n = g.nx, g.ny, g.n
        while heap:
            _, d, s = heapq.heappop(heap)
            if d > best[s]:
                continue
            if s in targets:
                path = [s]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return path[::-1]
            l, r = divmod(s, n)
            j, i = divmod(r, nx)
            base = 1.0 if l == c.layer else WRONG_LAYER
            steps = []
            for di, dj, step in ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                                 (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)):
                if 0 <= i + di < nx and 0 <= j + dj < ny:
                    steps.append((s + dj * nx + di, i + di, j + dj, step * base, False))
            if r not in g.no_via:
                steps.append((r + (1 - l) * n, i, j, VIA_COST, True))
            for t, x, y, cost, via in steps:
                f = fixed_t.get(t)
                if f is not None and f != net:
                    continue
                if via:
                    other = (1 - l) * n + r
                    if fixed_v.get(other, net) != net or fixed_v.get(s, net) != net:
                        continue
                    cost += penalty * (self.others(key_v, other, net) + self.others(key_v, s, net))
                o = self.others(key_t, t, net)
                nd = d + cost * (1.0 + self.hist.get(t, 0.0)) + penalty * o
                if nd < best.get(t, 1e18):
                    best[t] = nd
                    prev[t] = s
                    heapq.heappush(heap, (nd + h(x, y), nd, t))
        return None

    def conflicts(self, c):
        bad = []
        if c.path is None:
            return bad
        for s, t in zip(c.path, c.path[1:] + [None]):
            if self.others((c.cls, 'track'), s, c.net):
                bad.append(s)
            if t is not None and s % self.g.n == t % self.g.n:
                if self.others((c.cls, 'via'), s, c.net) or self.others((c.cls, 'via'), t, c.net):
                    bad.extend((s, t))
        return bad

    def negotiate(self, active, done, rounds, label):
        """Route `active` until no two nets conflict. `done` stay where they are. Returns True on success."""
        everything = done + active
        penalty = 2.0
        rng = random.Random(1)
        order = list(active)
        for it in range(rounds):
            for c in order:
                if it and c.path is not None and not self.conflicts(c):
                    continue
                self.add(c, -1)
                own = set()                                          # copper this net already has: join onto it
                for o in everything:
                    if o is not c and o.net == c.net and o.path and o.stage < c.stage:
                        own.update(o.path)
                c.path = self.search(c, own if c.stage == 2 else set(), penalty)
                self.add(c, 1)
            lost = [c for c in active if c.path is None]
            bad = [c for c in everything if self.conflicts(c)]
            if not bad and not lost:
                print('%s: done in %d rounds' % (label, it + 1), flush=True)
                return True
            if it % 10 == 9:
                print('%s: round %d, %d connections still overlap, %d have no path' % (label, it + 1, len(bad),
                                                                                       len(lost)), flush=True)
            for c in bad:
                for s in self.conflicts(c):
                    self.hist[s] = self.hist.get(s, 0.0) + 0.3
            penalty = min(penalty * 1.4, 400.0)
            rng.shuffle(order)
        for c in everything:
            if c.path is None or self.conflicts(c):
                print('   unresolved: stage %d %s' % (c.stage, c.net))
        return False


def cost(router, conns):
    n = router.g.n
    total = 0.0
    for c in conns:
        for s, t in zip(c.path, c.path[1:]):
            d = abs(s - t)
            total += CLEAN_VIA_COST if s % n == t % n else (1.0 if d in (1, router.g.nx) else 1.414)
    return total


def polish(router, conns, passes):
    """Re-route one net at a time, with vias dear and no overlapping allowed; keep the result only if it is better."""
    global VIA_COST, WRONG_LAYER
    saved = VIA_COST, WRONG_LAYER
    VIA_COST, WRONG_LAYER = CLEAN_VIA_COST, 1.0
    router.hist.clear()
    nets = {}
    for c in conns:
        nets.setdefault(c.net, []).append(c)
    for it in range(passes):
        improved = 0
        for net, mine in nets.items():
            mine.sort(key=lambda c: c.stage)
            old = [c.path for c in mine]
            before = cost(router, mine)
            for c in mine:
                router.add(c, -1)
                c.path = None
            good = True
            for c in mine:
                own = set()
                if c.stage == 2:
                    for o in mine:
                        if o is not c and o.path:
                            own.update(o.path)
                c.path = router.search(c, own, 1e7)
                router.add(c, 1)
                if c.path is None or router.conflicts(c):
                    good = False
                    break
            if good and cost(router, mine) < before - 0.5:
                improved += 1
                continue
            for c, path in zip(mine, old):
                router.add(c, -1)
                c.path = path
                router.add(c, 1)
        print('clean-up pass %d: %d nets improved' % (it + 1, improved), flush=True)
        if not improved:
            break
    VIA_COST, WRONG_LAYER = saved


def pad(board, ref, net):
    return [p for p in board.FindFootprintByReference(ref).Pads() if p.GetNetname() == net][0]


def connections(board):
    out = []
    for drv, k, left, right in PAIRS:
        for d in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0):
            net = '/K%s%d' % (k, d)
            tube = left if 1 <= d <= 5 else right
            out.append(Conn(1, net, 'k', [pad(board, tube, net)], [pad(board, drv, net)], B))
        for d in range(10):
            net = '/K%s%d' % (k, d)
            frm, to = (right, left) if 1 <= d <= 5 else (left, right)     # from the tube without a drop, to the net
            out.append(Conn(2, net, 'k', [pad(board, frm, net)], [pad(board, to, net)], F))
    nets = {}
    for f in board.GetFootprints():
        for p in f.Pads():
            if LOGIC.fullmatch(p.GetNetname()):
                nets.setdefault(p.GetNetname(), []).append(p)
    for net, pads in sorted(nets.items()):
        joined = [pads[0]]
        for p in pads[1:]:
            out.append(Conn(3, net, 'l', [p], list(joined), F))
            joined.append(p)
    for ref, num in GND_LINKS:                                       # ground pads the signal tracks would wall in
        start = [p for p in board.FindFootprintByReference(ref).Pads() if str(p.GetNumber()) == num][0]
        ends = [p for u, _, _, _ in PAIRS for p in board.FindFootprintByReference(u).Pads() if str(p.GetNumber()) == '12']
        out.append(Conn(3, 'GND', 'l', [start], ends, F))
    return out


def write(board, grid, conns):
    g = grid
    made = set()
    for c in conns:
        if not c.path:
            continue
        net = board.FindNet(c.net)
        corners = [c.path[0]]
        for a, s, z in zip(c.path, c.path[1:], c.path[2:]):
            if s - a != z - s:
                corners.append(s)
        corners.append(c.path[-1])
        points = [(corners[0], corners[0])] + list(zip(corners, corners[1:]))
        ends = {}
        for p in c.sources + c.targets:
            cells = set(r % g.n for r in [])
            ends[p.GetPosition().x, p.GetPosition().y] = p

        def snap(cell):
            """Cells inside an end pad are drawn to the pad centre."""
            at = g.point(cell)
            for p in c.sources + c.targets:
                if p.HitTest(at):
                    return p.GetPosition()
            return at

        for a, z in points:
            if a % g.n == z % g.n and a != z:
                v = pcbnew.PCB_VIA(board)
                v.SetPosition(g.point(a))
                v.SetWidth(mm(VIA))
                v.SetDrill(mm(DRILL))
                v.SetNet(net)
                board.Add(v)
                continue
            if a == z:
                continue
            l = g.split(a)[2]
            pts = [g.point(a), g.point(z)]
            if a == c.path[0] and snap(a) != pts[0]:
                pts.insert(0, snap(a))
            if z == c.path[-1] and snap(z) != pts[-1]:
                pts.append(snap(z))
            for p, q in zip(pts, pts[1:]):
                key = (min((p.x, p.y), (q.x, q.y)), max((p.x, p.y), (q.x, q.y)), l)
                if p == q or key in made:
                    continue
                made.add(key)
                t = pcbnew.PCB_TRACK(board)
                t.SetStart(p)
                t.SetEnd(q)
                t.SetWidth(mm(WIDTH))
                t.SetLayer(LAYERS[l])
                t.SetNet(net)
                board.Add(t)


def main(path):
    board = pcbnew.LoadBoard(path)
    for z in list(board.Zones()):
        board.RemoveNative(z)
    cath = re.compile(r'/K[SMH]\d')
    for t in list(board.GetTracks()):
        n = t.GetNetname()
        if n == 'GND' or cath.fullmatch(n) or LOGIC.fullmatch(n):
            board.RemoveNative(t)
    grid = Grid(board)
    router = Router(grid)
    conns = connections(board)
    done = []
    ok = True
    for stage, name in ((1, 'cathode drops'), (2, 'cathode cross-links'), (3, 'Pi lines')):
        active = [c for c in conns if c.stage == stage]
        if not router.negotiate(active, done, 40, name):
            print('%s: letting the earlier stages move too' % name)
            ok = router.negotiate(done + active, [], 120, name + ' + earlier') and ok
        done += active
    if ok:
        polish(router, done, 8)
    write(board, grid, conns)
    board.Save(path)
    print('vias %d' % sum(t.Type() == pcbnew.PCB_VIA_T for t in board.GetTracks()))
    return ok


if __name__ == '__main__':
    sys.exit(0 if main(sys.argv[1]) else 1)

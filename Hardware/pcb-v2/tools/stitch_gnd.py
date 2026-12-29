#!/usr/bin/env python3
"""Connect the GND pads that the copper planes cannot reach, with short tracks (and vias) to the main plane.

Dense signal routing cuts the planes into pieces. For every piece that holds a GND pad but is not part of the main
ground, this finds the cheapest path on a 0.127 mm grid over both layers to the main ground, keeping each other net's
clearance (HV, cathode, default), then refills the planes. Run with KiCad's Python:

    .../python3 stitch_gnd.py board.kicad_pcb
"""
import heapq
import math
import os
import re
import subprocess
import sys
import tempfile

import pcbnew

mm, tomm = pcbnew.FromMM, pcbnew.ToMM
PASSES = [(0.2, 0.25, 0.8, 0.4, 0.03), (0.127, 0.2, 0.6, 0.3, 0.005), (0.1, 0.2, 0.6, 0.3, 0.001)]   # grid, track, via, drill, extra clearance:
EDGE, VIA_COST = 0.5, 15                                            # roomy first, then fine for what is left
LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
KICAD_CLI = os.environ.get('KICAD_CLI', '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')


class Board:
    def __init__(self, b):
        self.b = b
        self.gnd = b.FindNet('GND')
        bb = b.GetBoardEdgesBoundingBox()
        self.x0, self.y0 = tomm(bb.GetLeft()), tomm(bb.GetTop())
        self.nx, self.ny = int(tomm(bb.GetWidth()) / GRID) + 1, int(tomm(bb.GetHeight()) / GRID) + 1

    def xy(self, i, j):
        return self.x0 + i * GRID, self.y0 + j * GRID

    def cells(self, x0, y0, x1, y1):
        for i in range(max(0, int((x0 - self.x0) / GRID)), min(self.nx, int((x1 - self.x0) / GRID) + 2)):
            for j in range(max(0, int((y0 - self.y0) / GRID)), min(self.ny, int((y1 - self.y0) / GRID) + 2)):
                yield i, j

    def blocked(self, half):
        """Cells (i, j, layer) where copper of radius `half` would be too close to something that is not GND."""
        out = set()
        def disc(ax, ay, bx, by, r, layers):              # everything within r of the segment a-b
            dx, dy = bx - ax, by - ay
            for i, j in self.cells(min(ax, bx) - r, min(ay, by) - r, max(ax, bx) + r, max(ay, by) + r):
                x, y = self.xy(i, j)
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                if math.hypot(x - ax - t * dx, y - ay - t * dy) < r:
                    out.update((i, j, l) for l in layers)
        for t in self.b.GetTracks():
            if t.GetNetname() == 'GND':
                continue
            via = t.Type() == pcbnew.PCB_VIA_T
            layers = (0, 1) if via else (LAYERS.index(t.GetLayer()),)
            w = tomm(t.GetWidth(pcbnew.F_Cu) if via else t.GetWidth())
            r = w / 2 + half + max(0.2, tomm(t.GetOwnClearance(LAYERS[layers[0]]))) + MARGIN
            a, b = t.GetStart(), t.GetEnd()
            disc(tomm(a.x), tomm(a.y), tomm(b.x), tomm(b.y), r, layers)
        for f in self.b.GetFootprints():
            for p in f.Pads():
                if p.GetNetname() == 'GND':
                    continue
                clear = max(0.25, tomm(p.GetOwnClearance(pcbnew.F_Cu))) + half + MARGIN
                c, box = p.GetPosition(), p.GetBoundingBox()
                if box.GetWidth() == box.GetHeight() and p.GetShape(pcbnew.F_Cu) == pcbnew.PAD_SHAPE_CIRCLE:
                    disc(tomm(c.x), tomm(c.y), tomm(c.x), tomm(c.y), tomm(box.GetWidth()) / 2 + clear, (0, 1))
                else:
                    for i, j in self.cells(tomm(box.GetLeft()) - clear, tomm(box.GetTop()) - clear,
                                           tomm(box.GetRight()) + clear, tomm(box.GetBottom()) + clear):
                        x, y = self.xy(i, j)
                        dx = max(tomm(box.GetLeft()) - x, 0, x - tomm(box.GetRight()))
                        dy = max(tomm(box.GetTop()) - y, 0, y - tomm(box.GetBottom()))
                        if math.hypot(dx, dy) < clear:
                            out.update(((i, j, 0), (i, j, 1)))
        for i in range(self.nx):
            for j in range(self.ny):
                x, y = self.xy(i, j)
                if min(x - self.x0, y - self.y0, self.x0 + (self.nx - 1) * GRID - x,
                       self.y0 + (self.ny - 1) * GRID - y) < EDGE + half:
                    out.update(((i, j, 0), (i, j, 1)))
        return out

    def clusters(self):
        """Group the filled plane pieces and GND pads that touch each other. Returns (pieces, pads, root function)."""
        pieces = []                                        # (layer index, SHAPE_POLY_SET with one outline)
        for z in self.b.Zones():
            l = LAYERS.index(z.GetLayer())
            polys = z.GetFilledPolysList(z.GetLayer())
            for k in range(polys.OutlineCount()):
                one = pcbnew.SHAPE_POLY_SET()
                one.AddOutline(polys.Outline(k))
                pieces.append((l, one))
        pads = [p for f in self.b.GetFootprints() for p in f.Pads() if p.GetNetname() == 'GND']
        parent = list(range(len(pieces) + len(pads)))
        def root(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        def join(a, b):
            parent[root(a)] = root(b)
        def touches(poly, x, y, r):
            pts = [(x, y)] + [(x + r * math.cos(a * math.pi / 8), y + r * math.sin(a * math.pi / 8)) for a in range(16)]
            return any(poly.Collide(pcbnew.VECTOR2I(mm(px), mm(py))) for px, py in pts)
        for n, p in enumerate(pads):
            c = p.GetPosition()
            r = tomm(min(p.GetBoundingBox().GetWidth(), p.GetBoundingBox().GetHeight())) / 2 - 0.02
            for k, (l, poly) in enumerate(pieces):
                if touches(poly, tomm(c.x), tomm(c.y), r):
                    join(len(pieces) + n, k)
        for t in self.b.GetTracks():                       # earlier stitches join things too
            if t.GetNetname() != 'GND':
                continue
            via = t.Type() == pcbnew.PCB_VIA_T
            hit = []
            for q in (t.GetStart(), t.GetEnd()):
                for k, (l, poly) in enumerate(pieces):
                    if (via or LAYERS[l] == t.GetLayer()) and poly.Collide(q):
                        hit.append(k)
                for n, p in enumerate(pads):
                    if p.HitTest(q):
                        hit.append(len(pieces) + n)
            for h in hit[1:]:
                join(hit[0], h)
        return pieces, pads, root


def stitch(path):
    b = pcbnew.LoadBoard(path)
    board = Board(b)
    blk_track, blk_via = board.blocked(WIDTH / 2), board.blocked(VIA / 2)
    holes = set()                                          # no vias on top of any pad
    for f in b.GetFootprints():
        for p in f.Pads():
            box = p.GetBoundingBox()
            holes.update(board.cells(tomm(box.GetLeft()) - VIA / 2, tomm(box.GetTop()) - VIA / 2,
                                     tomm(box.GetRight()) + VIA / 2, tomm(box.GetBottom()) + VIA / 2))
    failed = set()
    while True:
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        pieces, pads, root = board.clusters()
        count = {}
        for n in range(len(pads)):
            count[root(len(pieces) + n)] = count.get(root(len(pieces) + n), 0) + 1
        main = max(count, key=count.get)
        loose = [p for n, p in enumerate(pads) if root(len(pieces) + n) != main]
        todo = [p for p in loose if (p.GetPosition().x, p.GetPosition().y) not in failed]
        if not todo:
            break
        pad = todo[0]
        goal = [(l, poly) for k, (l, poly) in enumerate(pieces) if root(k) == main]
        c = pad.GetPosition()
        start = (round((tomm(c.x) - board.x0) / GRID), round((tomm(c.y) - board.y0) / GRID))
        def reached(i, j, l):
            x, y = board.xy(i, j)
            return any(gl == l and all(poly.Collide(pcbnew.VECTOR2I(mm(x + dx), mm(y + dy)))
                                       for dx, dy in ((0, 0), (0.15, 0), (-0.15, 0), (0, 0.15), (0, -0.15)))
                       for gl, poly in goal)
        best = {(start[0], start[1], l): 0 for l in (0, 1)}
        prev = {}
        heap = [(0, s) for s in best]
        end = None
        while heap:
            d, s = heapq.heappop(heap)
            if d > best[s]:
                continue
            i, j, l = s
            if d and reached(i, j, l):
                end = s
                break
            steps = [((i + di, j + dj, l), math.hypot(di, dj)) for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj]
            if (i, j) not in holes and (i, j, 0) not in blk_via and (i, j, 1) not in blk_via:
                steps.append(((i, j, 1 - l), VIA_COST))
            for n, cost in steps:
                if 0 <= n[0] < board.nx and 0 <= n[1] < board.ny and n not in blk_track and d + cost < best.get(n, 1e18):
                    best[n] = d + cost
                    prev[n] = s
                    heapq.heappush(heap, (d + cost, n))
        if end is None:
            failed.add((c.x, c.y))
            continue
        chain = [end]
        while chain[-1] in prev:
            chain.append(prev[chain[-1]])
        chain.reverse()
        point = lambda s: pcbnew.VECTOR2I(mm(board.xy(s[0], s[1])[0]), mm(board.xy(s[0], s[1])[1]))
        corners = [chain[0]]                               # keep only the points where the path turns
        for a, s, z in zip(chain, chain[1:], chain[2:]):
            if (s[0] - a[0], s[1] - a[1], s[2] - a[2]) != (z[0] - s[0], z[1] - s[1], z[2] - s[2]):
                corners.append(s)
        corners.append(chain[-1])
        prevpt = c
        for a, z in zip([chain[0]] + corners, corners):
            if a[2] != z[2]:
                v = pcbnew.PCB_VIA(b)
                v.SetPosition(point(z))
                v.SetWidth(mm(VIA))
                v.SetDrill(mm(DRILL))
                v.SetNet(board.gnd)
                b.Add(v)
                continue
            if point(z) != prevpt:
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(prevpt)
                t.SetEnd(point(z))
                t.SetWidth(mm(WIDTH))
                t.SetLayer(LAYERS[z[2]])
                t.SetNet(board.gnd)
                b.Add(t)
                prevpt = point(z)
        print('stitched %s.%s' % (pad.GetParentFootprint().GetReference(), pad.GetNumber()))
    b.Save(path)
    print('GND pads still cut off: %d' % len(failed))


def main(path):
    global GRID, WIDTH, VIA, DRILL, MARGIN
    for _ in range(4):
        for GRID, WIDTH, VIA, DRILL, MARGIN in PASSES:
            stitch(path)
        if not drop_starved(path):
            break


def drop_starved(path):
    """Pads whose plane spokes are too few or lead only to a cut-off scrap: connect them by track alone instead."""
    report = os.path.join(tempfile.mkdtemp(), 'drc.txt')
    subprocess.run([KICAD_CLI, 'pcb', 'drc', '--severity-error', '-o', report, path], check=True, capture_output=True)
    starved = set()
    for block in re.split(r'\n(?=\[)', open(report).read()):
        if block.startswith('[starved_thermal'):
            starved.update(re.findall(r'PTH pad (\w+) \[GND\] of (\w+)', block))
    if not starved:
        return False
    b = pcbnew.LoadBoard(path)
    for num, ref in starved:
        for p in b.FindFootprintByReference(ref).Pads():
            if str(p.GetNumber()) == num:
                p.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_NONE)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(path)
    print('%d pads taken off the plane spokes' % len(starved))
    return True


if __name__ == '__main__':
    main(sys.argv[1])

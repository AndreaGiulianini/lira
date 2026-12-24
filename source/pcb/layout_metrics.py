"""Copper path between two pads on the routed PCB: the shortest way along one net's tracks and vias, its length (mm)
and the number of vias on it. pcb/verify_netlist.py measures the pairs listed in circuit.LAYOUT_PAIRS with it and
writes them into build/netlist.json, where pcb/check_circuit.py (G01) judges them.

A net is a graph: its nodes are the points where tracks, vias and pads meet, its edges the pieces of track between them. A
pad on the middle of a track sits at the point nearest to the pad's centre. Lengths run from where the tracks meet the
pads (usually the pads' centres), so they include up to half a pad at each end.
"""
import heapq
import math

import pcbnew


def mm(v):
    return pcbnew.ToMM(v)


def _pt(v):
    return round(mm(v.x), 4), round(mm(v.y), 4)


def _along(p, a, b):
    """Where the point of the segment a-b nearest to p is (0 = a, 1 = b), and how far p is from it."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return t, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


class NetGraph:
    def __init__(self, board, net):
        self.adj = {}
        tracks = [t for t in board.GetTracks() if t.GetNetname() == net]
        segs = [(t.GetLayer(), _pt(t.GetStart()), _pt(t.GetEnd()), mm(t.GetWidth()) / 2)
                for t in tracks if t.GetClass() == "PCB_TRACK"]
        vias = [(_pt(t.GetPosition()), mm(t.GetWidth(pcbnew.F_Cu)) / 2) for t in tracks if t.GetClass() == "PCB_VIA"]
        pads = [(("pad", f.GetReference(), p.GetNumber()), p, _pt(p.GetPosition()))
                for f in board.GetFootprints() for p in f.Pads() if p.GetNetname() == net]
        ends = {(layer, p) for layer, a, b, _ in segs for p in (a, b)}
        for layer, a, b, half in segs:  # what touches this track, in order from a to b
            on = {(_along(p, a, b)[0], p) for l, p in ends if l == layer and _along(p, a, b)[1] < half}
            on |= {(_along(c, a, b)[0], c) for c, _ in vias if _along(c, a, b)[1] < half}
            for _, pad, c in pads:
                t, _ = _along(c, a, b)
                q = round(a[0] + t * (b[0] - a[0]), 4), round(a[1] + t * (b[1] - a[1]), 4)
                if self._in(pad, layer, q):
                    on.add((t, q))
            on = sorted(on)
            for (t0, p), (t1, q) in zip(on, on[1:]):
                self._edge(("pt", layer) + p, ("pt", layer) + q, (t1 - t0) * math.dist(a, b))
        points = [n for n in self.adj if n[0] == "pt"]
        for c, radius in vias:
            for n in points:
                if math.dist(n[2:], c) <= radius + 1e-3:
                    self._edge(("via",) + c, n, math.dist(n[2:], c))
        for node, pad, _ in pads:
            self.adj.setdefault(node, [])
            for n in list(self.adj):
                if n[0] == "pt" and self._in(pad, n[1], n[2:]) or n[0] == "via" and self._in(pad, None, n[1:]):
                    self._edge(node, n, 0.0)

    @staticmethod
    def _in(pad, layer, p):
        return (layer is None or pad.IsOnLayer(layer)) and pad.HitTest(pcbnew.VECTOR2I(pcbnew.FromMM(p[0]),
                                                                                        pcbnew.FromMM(p[1])))

    def _edge(self, a, b, w):
        self.adj.setdefault(a, []).append((b, w))
        self.adj.setdefault(b, []).append((a, w))

    def path(self, src, dst):
        """(length mm, vias on the way) of the shortest copper path, or None if the two are not joined by tracks."""
        best, hops = {src: 0.0}, {src: 0}
        heap = [(0.0, src)]
        while heap:
            d, n = heapq.heappop(heap)
            if n == dst:
                return round(d, 2), hops[n]
            if d > best[n]:
                continue
            for m, w in self.adj.get(n, ()):
                if d + w < best.get(m, 1e9):
                    best[m] = d + w
                    hops[m] = hops[n] + (m[0] == "via")
                    heapq.heappush(heap, (d + w, m))
        return None


def measure(board, pairs):
    """pairs: (kind, net, (ref, pad), (ref, pad)) -> one dict per pair with the copper length and vias."""
    graphs, out = {}, []
    for kind, net, a, b in pairs:
        g = graphs.setdefault(net, NetGraph(board, net))
        r = g.path(("pad",) + tuple(map(str, a)), ("pad",) + tuple(map(str, b)))
        out.append({"kind": kind, "net": net, "from": "%s.%s" % a, "to": "%s.%s" % b,
                    "mm": r[0] if r else None, "vias": r[1] if r else None})
    return out
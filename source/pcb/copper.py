"""Copper primitives: tracks, differential pairs, vias and jumps between layers, given in board mm.

Every track of the board is laid out in route_keys.py, route_usb.py, route_mcu.py and route_audio.py as a polyline of
explicit points; route() cuts its right-angle corners at 45 degrees. There is no autorouter.

Board side: every part and most tracks are on the bottom (layer "B"); the top layer ("F") is the ground plane, crossed
only by the matrix rows in the key field and by a few short jumps in the electronics strip.
"""
import math

import pcbnew

VIA = (0.6, 0.3)  # diameter, drill
POWER_VIA = (0.7, 0.35)
LAYERS = {"B": pcbnew.B_Cu, "F": pcbnew.F_Cu}
PAIR = (0.3, 0.5)  # differential pairs: track width, distance between the two centre lines (~96 ohm, see route_usb.py)


def mm(v):
    return pcbnew.FromMM(float(v))


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def centre(fp):
    return pcbnew.ToMM(fp.GetPosition().x), pcbnew.ToMM(fp.GetPosition().y)


class Pads:
    """Pad centres of the placed parts: P("U1", 43) -> (x, y) in board mm."""

    def __init__(self, placed):
        self.placed = placed

    def __call__(self, ref, num):
        p = self.placed[ref].FindPadByNumber(str(num)).GetPosition()
        return pcbnew.ToMM(p.x), pcbnew.ToMM(p.y)


def track(B, net, x0, y0, x1, y1, width, layer="B"):
    if math.hypot(x1 - x0, y1 - y0) < 1e-4:
        return
    t = pcbnew.PCB_TRACK(B.b)
    t.SetStart(pt(x0, y0))
    t.SetEnd(pt(x1, y1))
    t.SetWidth(mm(width))
    t.SetLayer(LAYERS[layer])
    t.SetNet(B.net(net))
    B.b.Add(t)


def via(B, net, x, y, size=VIA):
    v = pcbnew.PCB_VIA(B.b)
    v.SetPosition(pt(x, y))
    v.SetWidth(mm(size[0]))
    v.SetDrill(mm(size[1]))
    v.SetNet(B.net(net))
    B.b.Add(v)


def cut_corners(pts, cut=0.5):
    """The polyline with every right-angle corner replaced by a 45 degree cut, `cut` mm along both sides (less where a
    side is too short). A point may carry its own cut as a third value: (x, y, cut); nested corners of parallel tracks
    keep their distance when the cut grows by 0.586 times the pitch from one track to the next."""
    out = [tuple(pts[0][:2])]
    for i in range(1, len(pts) - 1):
        (x0, y0), (x, y), (x1, y1) = pts[i - 1][:2], pts[i][:2], pts[i + 1][:2]
        c = pts[i][2] if len(pts[i]) > 2 else cut
        a, b = math.hypot(x - x0, y - y0), math.hypot(x1 - x, y1 - y)
        if a < 1e-6 or b < 1e-6:
            continue
        ua, ub = ((x - x0) / a, (y - y0) / a), ((x1 - x) / b, (y1 - y) / b)
        if abs(ua[0] * ub[0] + ua[1] * ub[1]) > 1e-3 or c <= 0:  # not a right angle: leave the corner as it is
            out.append((x, y))
            continue
        # a side between two corners is shared by their cuts
        a_free = a if i == 1 else a / 2
        b_free = b if i == len(pts) - 2 else b / 2
        c = min(c, a_free, b_free)
        out += [(x - ua[0] * c, y - ua[1] * c), (x + ub[0] * c, y + ub[1] * c)]
    out.append(tuple(pts[-1][:2]))
    return out


def route(B, net, pts, width=0.25, layer="B", cut=0.5):
    """A track along the points, corners cut at 45 degrees."""
    pts = cut_corners(pts, cut)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        track(B, net, x0, y0, x1, y1, width, layer)
    return pts


def beside(pts, d):
    """The polyline moved sideways by d mm, to the right of its direction of travel as seen on the board (y down);
    corners are mitred, so the distance between the two stays d all along."""
    seg = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / n, (y1 - y0) / n
        seg.append((x0 - uy * d, y0 + ux * d, ux, uy, n))
    out = [seg[0][:2]]
    for (ax, ay, ux, uy, _), (bx, by, vx, vy, _) in zip(seg, seg[1:]):
        det = ux * vy - uy * vx
        if abs(det) < 1e-9:
            out.append((bx, by))
            continue
        t = ((bx - ax) * vy - (by - ay) * vx) / det
        out.append((ax + ux * t, ay + uy * t))
    ax, ay, ux, uy, n = seg[-1]
    out.append((ax + ux * n, ay + uy * n))
    return out


def pair(B, left, right, centre_line, cut=1.0, shape=PAIR):
    """A differential pair along a centre line (corners cut at 45 degrees): `left` and `right` are the nets on either
    side in the direction of travel. Returns the two polylines."""
    width, pitch = shape
    line = cut_corners(centre_line, cut)
    sides = beside(line, -pitch / 2), beside(line, pitch / 2)
    for net, pts in zip((left, right), sides):
        route(B, net, pts, width, cut=0)
    return sides


def jump(B, net, pts, width=0.4, size=VIA, cut=0.5):
    """A crossing on the top layer: a via at each end."""
    via(B, net, *pts[0][:2], size=size)
    route(B, net, pts, width, "F", cut)
    via(B, net, *pts[-1][:2], size=size)


def drop(B, net, x0, y0, x1, y1, width=0.3, size=VIA):
    """A short track from a pad to a via of its own."""
    track(B, net, x0, y0, x1, y1, width)
    via(B, net, x1, y1, size)


def ground(B, fp, side=None, reach=0.95, width=0.35, pad=None):
    """The ground pad of a two-pad part to a via beside it: along the part, away from its other pad (default), or
    `side` = (dx, dy) mm from the pad's centre."""
    g = fp.FindPadByNumber(str(pad)) if pad else next(p for p in fp.Pads() if p.GetNetname() == "GND")
    gx, gy = pcbnew.ToMM(g.GetPosition().x), pcbnew.ToMM(g.GetPosition().y)
    if side is None:
        ox, oy = centre(fp)
        d = math.hypot(gx - ox, gy - oy)
        side = ((gx - ox) / d * reach, (gy - oy) / d * reach)
    drop(B, "GND", gx, gy, gx + side[0], gy + side[1], width)

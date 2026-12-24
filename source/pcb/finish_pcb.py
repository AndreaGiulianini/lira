"""Pours the ground on both layers of the routed board, stitches the two pours together, adds the teardrops, and saves the
final PCB.

    $KPY pcb/finish_pcb.py routed.kicad_pcb final.kicad_pcb
"""
import math
import shutil
import sys
from pathlib import Path

import pcbnew

sys.path.insert(0, str(Path(__file__).resolve().parent))
from copper import mm, pt  # noqa: E402
from gen_pcb import patch_project  # noqa: E402

LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
STRIP_END = 34.0  # board y: electronics strip behind it, key field in front of it (density of the ground stitching)

# Ground pads joined to the pour by solid copper: exposed pads and the parts that carry current or heat. All the others
# get thermal spokes, so that both ends of a small part melt together (tombstoning) and a pad can be reworked by hand.
SOLID = {"U1", "U3", "U5", "U7", "U8", "D108"}


def pour_ground(b):
    """The whole board on both layers, 0.2 mm from other nets: beside the USB pairs this makes the coplanar ground that
    their impedance counts on (route_usb.py)."""
    for fp in b.GetFootprints():
        if fp.GetReference() in SOLID:
            for p in fp.Pads():
                p.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    bb = b.GetBoardEdgesBoundingBox()
    l, t, r, d = bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()
    for layer in LAYERS:
        z = pcbnew.ZONE(b)
        z.SetLayer(layer)
        z.SetNet(b.FindNet("GND"))
        z.SetLocalClearance(mm(0.2))
        z.SetMinThickness(mm(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(mm(0.25))
        z.SetThermalReliefSpokeWidth(mm(0.3))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        o = z.Outline()
        o.NewOutline()
        for x, y in ((l, t), (r, t), (r, d), (l, d)):
            o.Append(x, y)
        b.Add(z)


def stitch_ground(b, pitch=5.0, key_pitch=12.0, size=0.6, drill=0.3, clearance=0.35):
    """Ground vias on a grid wherever both layers are free: every `pitch` mm in the electronics strip, every `key_pitch`
    mm in the key field, whose signals are slow."""
    gnd = b.FindNet("GND")
    shapes = [t.GetEffectiveShape(layer) for t in b.GetTracks() for layer in LAYERS if t.IsOnLayer(layer)]
    for fp in b.GetFootprints():
        for p in fp.Pads():
            shapes += [p.GetEffectiveShape(layer) for layer in LAYERS
                       if p.IsOnLayer(layer) or p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH]
            if p.HasHole():
                shapes.append(p.GetEffectiveHoleShape())
        body = fp.GetCourtyard(pcbnew.B_CrtYd)  # never under the parts of the bottom side
        if body.OutlineCount():
            shapes.append(body)
    areas = []  # rule areas, grown by the via's radius
    for z in b.Zones():
        if z.GetIsRuleArea():
            box = z.GetBoundingBox()
            box.Inflate(mm(size / 2 + 0.1))
            areas.append(box)
    bb = b.GetBoardEdgesBoundingBox()
    edge = mm(1.5)
    x_end, y_end, split = bb.GetRight() - edge, bb.GetBottom() - edge, mm(STRIP_END)
    vias = []
    for step, y, y_stop in ((mm(pitch), bb.GetTop() + edge, split), (mm(key_pitch), split, y_end)):
        while y < y_stop:
            x = bb.GetLeft() + edge
            while x < x_end:
                c = pcbnew.VECTOR2I(int(x), int(y))
                ring = pcbnew.SHAPE_CIRCLE(c, mm(size / 2))
                if not any(a.Contains(c) for a in areas) and not any(s.Collide(ring, mm(clearance)) for s in shapes):
                    v = pcbnew.PCB_VIA(b)
                    v.SetPosition(c)
                    v.SetDrill(mm(drill))
                    v.SetWidth(mm(size))
                    v.SetNet(gnd)
                    b.Add(v)
                    vias.append(v)
                x += step
            y += step
    return vias


def prune_dangling_vias(b, vias):
    """Removes the stitching vias that the filled pours do not reach on both layers (a via can fall on a copper island that
    the filler then deletes). Returns the vias kept."""
    zones = [z for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "GND"]

    def reached(v, layer):
        return any(z.IsOnLayer(layer) and z.GetFilledPolysList(layer).Contains(v.GetPosition()) for z in zones)

    kept = [v for v in vias if all(reached(v, layer) for layer in LAYERS)]
    for v in vias:
        if v not in kept:
            b.Remove(v)
            REMOVED.append(v)
    return kept


REMOVED = []  # items taken off the board, kept alive: freeing them upsets KiCad's Python bindings


# past the pad's edge (mm, at most a third of the track); fraction of the pad's width; widest track
TEARDROP = dict(length=0.8, width=0.85, max_track=0.45)
NO_TEARDROPS = ("GND", "USB_DP", "USB_DN")  # the pour does it better; the high-speed pair keeps its width


def add_teardrops(b):
    """Teardrops where a track meets a pad or a via: a small copper wedge of the track's net along the track, from inside
    the pad to at most 0.8 mm past its edge, so the joint survives flexing and hot-swapping. KiCad generates these only in its
    editor, so they are drawn here as small high-priority zones; the zone filler keeps them clear of other nets."""
    targets = {}  # net code -> [(position, half size along x, along y, round, item)]
    for p in b.GetPads():
        if p.GetNetCode() > 0:
            bb = p.GetBoundingBox()
            targets.setdefault(p.GetNetCode(), []).append(
                (p.GetPosition(), bb.GetWidth() / 2, bb.GetHeight() / 2, p.GetShape() == pcbnew.PAD_SHAPE_CIRCLE, p))
    for v in b.GetTracks():
        if v.GetClass() == "PCB_VIA":
            r = v.GetWidth(pcbnew.F_Cu) / 2
            targets.setdefault(v.GetNetCode(), []).append((v.GetPosition(), r, r, True, v))

    def to_edge(x, y, ux, uy, hx, hy, circle):
        """From a point inside the pad (relative to its centre) to the pad's edge in the direction (ux, uy)."""
        if circle:
            along = x * ux + y * uy
            return math.sqrt(max(along * along + hx * hx - x * x - y * y, 0)) - along
        return min(((hx if ux > 0 else -hx) - x) / ux if ux else math.inf,
                   ((hy if uy > 0 else -hy) - y) / uy if uy else math.inf)

    made = 0
    for t in [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"]:
        w = t.GetWidth()
        if w > mm(TEARDROP["max_track"]) or t.GetNetname() in NO_TEARDROPS:
            continue
        layer = t.GetLayer()
        for end, other in ((t.GetStart(), t.GetEnd()), (t.GetEnd(), t.GetStart())):
            for pos, hx, hy, circle, item in targets.get(t.GetNetCode(), []):
                if not item.IsOnLayer(layer) or abs(end.x - pos.x) > hx or abs(end.y - pos.y) > hy:
                    continue
                n = math.hypot(other.x - end.x, other.y - end.y)
                if n == 0:
                    break
                ux, uy = (other.x - end.x) / n, (other.y - end.y) / n
                px, py = -uy, ux
                x, y = end.x - pos.x, end.y - pos.y
                back = -(x * ux + y * uy)  # the wedge starts beside the pad's centre, wherever the track ends inside it
                x, y = x + ux * back, y + uy * back
                edge = to_edge(x, y, ux, uy, hx, hy, circle)
                length = min(mm(TEARDROP["length"]), (n - back - edge) / 3)  # a third: two of them never meet
                if length < mm(0.3):
                    break
                reach = edge + length
                half = TEARDROP["width"] * min(to_edge(x, y, px, py, hx, hy, circle), to_edge(x, y, -px, -py, hx, hy, circle))
                if half < w / 2 + mm(0.05):  # the track is nearly as wide as the pad
                    break
                z = pcbnew.ZONE(b)
                z.SetLayer(layer)
                z.SetNetCode(t.GetNetCode())
                z.SetAssignedPriority(100 + made)  # overlapping zones (two teardrops on one via) need distinct priorities
                z.SetLocalClearance(mm(0.2))
                z.SetMinThickness(mm(0.1))
                z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
                z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
                z.SetZoneName("teardrop")
                o = z.Outline()
                o.NewOutline()
                x, y = pos.x + x, pos.y + y
                for along, across in ((0, half), (reach, w / 2), (reach, -w / 2), (0, -half)):
                    o.Append(int(x + ux * along + px * across), int(y + uy * along + py * across))
                b.Add(z)
                made += 1
                break
    return made


def main(routed, final):
    b = pcbnew.LoadBoard(routed)
    teardrops = add_teardrops(b)
    stitching = stitch_ground(b)
    pour_ground(b)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    stitching = prune_dangling_vias(b, stitching)
    b.BuildConnectivity()
    pcbnew.SaveBoard(final, b)
    patch_project(Path(final).with_suffix(".kicad_pro"))
    shutil.copy(Path(routed).with_suffix(".kicad_dru"), Path(final).with_suffix(".kicad_dru"))
    tracks = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"]
    vias = [t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]
    print("final board: %.0f mm of tracks, %d vias (%d ground stitching), %d teardrops" % (
        sum(pcbnew.ToMM(t.GetLength()) for t in tracks), len(vias), len(stitching), teardrops))


if __name__ == "__main__":
    main(*sys.argv[1:3])

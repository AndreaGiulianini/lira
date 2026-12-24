"""3D-printable plate: the same outline, ears, back tabs, screw holes and switch / stabilizer openings as the FR4 or
laser-cut plate (mount.py), so it fits the case the same way, but stiffened for plastic.

    .venv/bin/python case/gen_plate_print.py     -> build/case/plate-print-{left,right}.stl and .step   (make case)

  * 1.5 mm thick where the switches clip in (MX spec 1.5 +- 0.1 mm): under every key a pocket leaves the plate at
    1.5 mm and gives the switch clips room (15.55 mm square for a 1u key, the whole key for the stabilized ones);
  * between the keys the material goes down to 4 mm: a grid of ribs 3.5 mm wide along the key boundaries, which
    ends 1 mm above the PCB. A 4 mm ribbed PLA plate bends about as much as the 1.6 mm FR4 one. No ribs around the
    stabilizers: their feet and wires lie on the PCB, higher than 1 mm;
  * the ears and back tabs stay 1.6 mm thick like the FR4 plate (same screws, the bolt bosses clamp the tabs the same);
  * two pieces for a 256 mm bed, split along key boundaries (a stepped line between the keys, through the middle of a
    rib) with SEAM_GAP between them, since prints come out a little oversize and the steps would jam: each piece has
    its own ears, and the switches and the PCB tie the two together once assembled.
Print orientation: the top face on the bed (flat and smooth where the switches clip in), ribs up, no supports.
Frame: the case slab frame (mount.py), z up, plate top at gen_case.PLATE_TOP; the pieces are turned over for printing.
"""
import sys
from pathlib import Path

from build123d import (Align, Box, Cylinder, Kind, Polyline, Pos, RectangleRounded, Rot, export_step, export_stl,
                       extrude, make_face, offset)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_case as G  # noqa: E402
import layout as L  # noqa: E402
import mount  # noqa: E402
from paths import BUILD  # noqa: E402

CLIP_T = 1.5  # plate thickness where the switches clip in
EAR_T = 1.6  # ears and back tabs: as thick as the FR4 plate
RIB_T = 4.0  # total thickness at the ribs
POCKET = 1.75  # pocket under a key: the key's size less this much on each side (1u: 15.55 mm, room for the clips)
POCKET_STAB = 1.0  # ...less only this much across a stabilized key
# A PCB-mount stabilizer is larger than its openings: next to them each housing has a foot on the PCB, with the lip that
# holds the wire, and the wire runs from one housing to the other. The FR4 plate passes more than 1 mm above them, a rib
# would not: there the plate is as thin as the FR4 one. Distances from the switch axis (Cherry housings, as in the 3D
# model of the footprint); on the PCB the wires are at the front, on the vertical key at the right.
STAB_REACH = (11.0, 8.2)  # housing: how far it reaches towards the wire, and away from it
STAB_HALF_W = 3.4  # housing: half its width
STAB_WIRE = 8.8  # front of the wire
STAB_ROOM, WIRE_ROOM = 0.7, 0.5  # room around the housings, room in front of the wire
SEAM_AT = 11.0  # split near this x (key units from the left edge): the boundary between the two 3u spacebars
SEAM_GAP = 0.2  # between the two pieces, all along the stepped seam
OUT = BUILD / "case"
U, KW, KD = L.U, mount.KW, mount.KD


def seam_x():
    """For each row (0 = back), the key boundary in the main block closest to SEAM_AT."""
    xs = []
    for r in range(L.HEIGHT):
        keys = [k for k in L.KEYS if k.block == "main" and k.y <= r < k.y + k.h]
        bounds = sorted({k.x for k in keys} | {k.x + k.w for k in keys})
        xs.append(min(bounds, key=lambda b: abs(b - SEAM_AT)) * U)
    return xs


def left_region():
    """Plan polygon of the left piece (slab frame): everything left of the stepped seam."""
    xs = seam_x()  # row r spans y = KD - (r + 1) U .. KD - r U
    far = 60.0
    pts = [(-far, -far), (xs[-1], -far)]
    for r in range(L.HEIGHT - 1, 0, -1):  # from the front row up: step at each row boundary
        y = KD - r * U
        pts += [(xs[r], y), (xs[r - 1], y)]
    pts += [(xs[0], KD + far), (-far, KD + far)]
    clean = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - clean[-1][0]) + abs(p[1] - clean[-1][1]) > 1e-6:
            clean.append(p)
    return clean


def prism(pts, z0, z1, grow=0.0):
    """Prism over a plan polygon, its outline moved out by grow (in if negative), corners kept sharp."""
    clean = []
    for x, y in pts:  # the filleted outline repeats a point where two arcs meet
        if not clean or abs(x - clean[-1][0]) + abs(y - clean[-1][1]) > 1e-4:
            clean.append((x, y))
    if abs(clean[0][0] - clean[-1][0]) + abs(clean[0][1] - clean[-1][1]) <= 1e-4:
        clean.pop()
    face = make_face(Polyline(*clean, close=True))
    if grow:
        face = offset(face, grow, kind=Kind.INTERSECTION)
    return Pos(0, 0, z0) * extrude(face, z1 - z0)


def stabilizer_room():
    """[(x0, x1, y0, y1)] that the ribs leave to the stabilizers: around the two housings of each, and along its wire."""
    out = []
    for k in L.KEYS:
        if not k.stabilized:
            continue
        cx, cy, d = k.cx * U, KD - k.cy * U, mount.STAB_DX[3.0 if max(k.w, k.h) >= 3 else 2.0]
        w = STAB_HALF_W + STAB_ROOM
        # u along the key, v away from the wire
        rects = [(s * d - w, s * d + w, -STAB_REACH[0] - STAB_ROOM, STAB_REACH[1] + STAB_ROOM) for s in (-1, 1)]
        for u0, u1, v0, v1 in rects + [(-d, d, -STAB_WIRE - WIRE_ROOM, 0.0)]:
            if k.h > k.w:  # vertical key: the wire on its right
                out.append((cx - v1, cx - v0, cy + u0, cy + u1))
            else:  # the front ears start at the edge of the plate and keep their own thickness
                out.append((cx + u0, cx + u1, max(cy + v0, -mount.PLATE_FRONT), cy + v1))
    return out


def plate():
    top = G.PLATE_TOP
    bolts = [tuple(b) for b in G.PORTS.get("bolts", [])]
    p = prism(mount.outline(bolts), top - EAR_T, top)
    p += Pos(KW / 2, (KD - mount.PLATE_FRONT) / 2, top - RIB_T) * Box(
        KW, KD + mount.PLATE_FRONT, RIB_T - EAR_T + 0.01, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for k in L.KEYS:
        cx, cy = k.cx * U, KD - k.cy * U
        mx = POCKET_STAB if k.stabilized and k.h > k.w else POCKET
        my = POCKET_STAB if k.stabilized and k.w > k.h else POCKET
        p -= Pos(cx, cy, top - RIB_T - 1) * Box(k.w * U - 2 * mx, k.h * U - 2 * my, RIB_T + 1 - CLIP_T,
                                                align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x0, x1, y0, y1 in stabilizer_room():
        p -= Pos((x0 + x1) / 2, (y0 + y1) / 2, top - RIB_T - 1) * Box(x1 - x0, y1 - y0, RIB_T + 1 - EAR_T,
                                                                      align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x, y, w, h in mount.openings():
        p -= Pos(x, y, top - RIB_T - 1) * extrude(RectangleRounded(w, h, mount.CUT_R), RIB_T + 2)
    holes = [(hx, hy, mount.SCREW_HOLE) for *_, (hx, hy) in mount.ears()]
    holes += [(hx, hy, mount.BOLT_HOLE) for *_, (hx, hy) in mount.tabs(bolts)]
    for x, y, d in holes:
        p -= Pos(x, y, top - RIB_T - 1) * Cylinder(d / 2, RIB_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return p


def main():
    assert G.PLATE_TOP - RIB_T >= G.PCB_TOP + 0.8, "the ribs would touch the PCB"
    OUT.mkdir(parents=True, exist_ok=True)
    whole = plate()
    left, right = [prism(left_region(), G.PLATE_TOP - RIB_T - 5, G.PLATE_TOP + 5, side * SEAM_GAP / 2)
                   for side in (-1, 1)]
    for name, piece in (("left", whole & left), ("right", whole - right)):
        piece = Rot(180, 0, 0) * piece  # top face down on the bed
        bb = piece.bounding_box()
        piece = Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * piece
        bb = piece.bounding_box()
        assert max(bb.size.X, bb.size.Y) <= G.BED - 6, "plate piece %s too big for the bed" % name
        export_stl(piece, str(OUT / ("plate-print-%s.stl" % name)), tolerance=0.02, angular_tolerance=0.2)
        export_step(piece, str(OUT / ("plate-print-%s.step" % name)))
        print("plate-print-%-5s %6.1f x %5.1f x %4.1f mm  %5.1f cm3" % (name, bb.size.X, bb.size.Y, bb.size.Z,
                                                                       piece.volume / 1000))
    print("printed plate: seam at x = %s mm (rows back to front), %g mm wide" % (
        ", ".join("%.1f" % x for x in seam_x()), SEAM_GAP))


if __name__ == "__main__":
    main()
"""Generates the keyboard PCB: placement, nets, outline, mounting holes and every track.

Run with KiCad's own Python (it ships the pcbnew module):
    make pcb            (see Makefile)
Output: build/pcb/lira-routed.kicad_pcb (finish_pcb.py then pours the ground) and interface.json, the positions and the pin
map that the case and the firmware need.

Conventions: KiCad coordinates in mm, y grows towards the user (front). The key area starts at (KX, KY);
the electronics strip is behind it (smaller y). Switches sit on top, every SMD part on the bottom
(single-sided assembly at JLCPCB). Every track is designed, as coordinates in the route_*.py files.
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pcbnew  # noqa: E402

import circuit  # noqa: E402
import layout as L  # noqa: E402
from copper import mm, pt  # noqa: E402
from electronics import BACK, STRIP_DEPTH, add_electronics, route_electronics  # noqa: E402
from paths import BUILD  # noqa: E402
from route_keys import route_matrix  # noqa: E402

U = L.U
KICAD_FP = next(p for p in Path(pcbnew.__file__).resolve().parents if p.name == "Contents") \
    / "SharedSupport" / "footprints"
LIB = ROOT / "lib"

MARGIN = 0.6  # PCB edge beyond the key area (left and right)
FRONT_MARGIN = 2.0  # front: the big stabilizer holes of the bottom row reach 10.2 mm below the key centre
KX, KY = 10.0, BACK + STRIP_DEPTH  # top-left corner of the key area
BOARD_L, BOARD_T = KX - MARGIN, KY - STRIP_DEPTH
BOARD_R, BOARD_B = KX + L.WIDTH * U + MARGIN, KY + L.HEIGHT * U + FRONT_MARGIN
CORNER_R = 1.0

DIODE_OFFSET = (0.0, 5.0)  # diode position relative to the switch center (bottom side)
LEGEND_OFFSET = 3.4  # the key's name and (row, column) on the top silkscreen, in front of the switch's centre hole


def lib_path(lib):
    p = LIB / (lib + ".pretty")
    return str(p if p.exists() else KICAD_FP / (lib + ".pretty"))


class Board:
    def __init__(self, path):
        self.b = pcbnew.NewBoard(str(path))
        self.nets = {}
        self.footprints = []

    def net(self, name):
        if name not in self.nets:
            n = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(n)
            self.nets[name] = n
        return self.nets[name]

    def place(self, lib, name, ref, x, y, rot=0.0, bottom=False, value=None, nets=None, lcsc=None,
              in_bom=True):
        fp = pcbnew.FootprintLoad(lib_path(lib), name)
        if fp is None:
            raise SystemExit("footprint not found: %s:%s" % (lib, name))
        fp.SetReference(ref)
        fp.SetValue(value or name)
        self.b.Add(fp)
        fp.SetPosition(pt(x, y))
        if bottom:
            fp.Flip(pt(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(rot)
        for pad in fp.Pads():
            if nets and pad.GetNumber() in nets:
                pad.SetNet(self.net(nets[pad.GetNumber()]))
        if lcsc:
            fp.SetField("LCSC", lcsc)
            fp.GetField("LCSC").SetVisible(False)
        if not in_bom:
            fp.SetExcludedFromBOM(True)
            fp.SetExcludedFromPosFiles(True)
        fp.Reference().SetVisible(False)
        self.footprints.append(fp)
        return fp

    def edge_line(self, x1, y1, x2, y2):
        s = pcbnew.PCB_SHAPE(self.b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pt(x1, y1))
        s.SetEnd(pt(x2, y2))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        self.b.Add(s)

    def edge_arc(self, cx, cy, r, start_deg):
        """Quarter arc of radius r around (cx, cy) from start_deg, 90 degrees clockwise on screen."""
        a0, a1 = math.radians(start_deg), math.radians(start_deg + 45)
        a2 = math.radians(start_deg + 90)
        s = pcbnew.PCB_SHAPE(self.b)
        s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(pt(cx + r * math.cos(a0), cy + r * math.sin(a0)),
                         pt(cx + r * math.cos(a1), cy + r * math.sin(a1)),
                         pt(cx + r * math.cos(a2), cy + r * math.sin(a2)))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        self.b.Add(s)

    def rounded_rect(self, l, t, r, b, rad):
        self.edge_line(l + rad, t, r - rad, t)
        self.edge_line(r, t + rad, r, b - rad)
        self.edge_line(r - rad, b, l + rad, b)
        self.edge_line(l, b - rad, l, t + rad)
        self.edge_arc(r - rad, t + rad, rad, 270)
        self.edge_arc(r - rad, b - rad, rad, 0)
        self.edge_arc(l + rad, b - rad, rad, 90)
        self.edge_arc(l + rad, t + rad, rad, 180)


def key_center(k):
    return KX + k.cx * U, KY + k.cy * U


def legend(fp, text, x, y):
    """The field "Key", printed on the top side: which switch goes where, and its place in the matrix."""
    fp.SetField("Key", text)
    f = fp.GetField("Key")
    f.SetLayer(pcbnew.F_SilkS)
    f.SetTextSize(pcbnew.VECTOR2I(mm(1.0), mm(1.0)))
    f.SetTextThickness(mm(0.16))
    f.SetPosition(pt(x, y))


def add_keys(B):
    """Switches, diodes and stabilizers; their nets come from circuit.matrix()."""
    parts = {p.ref: p for p in circuit.matrix(L.KEYS)}
    for i, k in enumerate(sorted(L.KEYS, key=lambda k: (k.row, k.col)), start=1):
        x, y = key_center(k)
        size = max(k.w, k.h)
        part = parts["SW%d" % i]
        lib, name = part.footprint.split(":")
        fp = B.place(lib, name, part.ref, x, y, value=part.value, nets=part.nets, lcsc=part.lcsc)
        dx, dy = DIODE_OFFSET
        legend(fp, "%s %s" % (k.label.replace("⌘", "cmd").replace("−", "-"), part.note), x, y + LEGEND_OFFSET)
        d = parts["D%d" % i]
        lib, name = d.footprint.split(":")
        B.place(lib, name, d.ref, x + dx, y + dy, rot=0, bottom=True, value=d.value, nets=d.nets, lcsc=d.lcsc)
        if k.stabilized:
            stab = "Stabilizer_Cherry_MX_%.2fu" % (3.0 if size >= 3 else 2.0)
            B.place("Mounting_Keyboard_Stabilizer", stab, "ST%d" % i, x, y, rot=90 if k.h > k.w else 0,
                    value="stab %gu" % size, in_bom=False)


def all_holes_and_pads(B):
    """(x, y, radius, side) of every pad/hole already on the board; side in {'F','B','*'}."""
    out = []
    for fp in B.footprints:
        for p in fp.Pads():
            pos = p.GetPosition()
            sz = p.GetSize()
            r = max(pcbnew.ToMM(sz.x), pcbnew.ToMM(sz.y)) / 2
            if p.GetAttribute() in (pcbnew.PAD_ATTRIB_NPTH, pcbnew.PAD_ATTRIB_PTH):
                side = "*"
            else:
                side = "B" if p.IsOnLayer(pcbnew.B_Cu) else "F"
            out.append((pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y), r, side))
    return out


def courtyards(B, layer):
    """Axis-aligned boxes of the courtyards on one side (F_CrtYd: switches, B_CrtYd: sockets and SMD parts)."""
    boxes = []
    for fp in B.footprints:
        if fp.GetReference().startswith("H"):
            continue
        bb = fp.GetCourtyard(layer).BBox()
        if bb.GetWidth() > 0:
            boxes.append((pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop()),
                          pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetBottom())))
    return boxes


# Mounting holes (M2, tray mount). Positions in keyboard units relative to the key area, chosen in free spots:
# the numpad gap, the empty bottom corners, between the two spacebars and between keys on row boundaries. Each wished
# spot is moved to the nearest place with room (add_mounting); check_mounting() verifies the clearance for a ⌀5 mm
# standoff + ⌀4 mm screw head.
CORNERS = [(L.MX + L.BLOCKER / 2, 3.5), (L.MX + L.MAIN_W - L.BLOCKER / 2, 3.5)]
MOUNT_U = [
    (L.NUMPAD_W + L.GAP / 2, 1.0), (L.NUMPAD_W + L.GAP / 2, 3.0),  # numpad gap
] + CORNERS + [
    (L.MX + 6.5, 3.5),  # between the spacebars
    (2.0, 2.0),  # numpad, between 5/6 row boundary
    (L.MX + 3.25, 2.0), (L.MX + 9.75, 2.0),  # main block, row boundary 1|2
]
STANDOFF_R = 2.75  # bottom side: printed standoff around a M2 heat-set insert
HEAD_R = 2.0  # top side: M2 screw head, must clear the switch bodies


def box_dist(x, y, boxes):
    best = 99.0
    for (l, t, r, b) in boxes:
        nx, ny = min(max(x, l), r), min(max(y, t), b)
        best = min(best, ((nx - x) ** 2 + (ny - y) ** 2) ** 0.5)
    return best


def clearance(x, y, feats, bottom, top):
    """Margin left around a hole at (x, y): >= 0 means the standoff (bottom) and the screw head (top) fit."""
    pads = min([((fx - x) ** 2 + (fy - y) ** 2) ** 0.5 - r for (fx, fy, r, side) in feats] + [99.0])
    return min(pads - STANDOFF_R, box_dist(x, y, bottom) - STANDOFF_R, box_dist(x, y, top) - HEAD_R)


def add_mounting(B, search=5.5, step=0.25):
    """Each wished position is moved (within `search` mm) to the spot with the most free room."""
    feats, bottom, top = all_holes_and_pads(B), courtyards(B, pcbnew.B_CrtYd), courtyards(B, pcbnew.F_CrtYd)
    holes = []
    for i, (ux, uy) in enumerate(MOUNT_U, start=1):
        x0, y0 = KX + ux * U, KY + uy * U
        n = int(search / step)
        cands = [(x0 + dx * step, y0 + dy * step) for dx in range(-n, n + 1) for dy in range(-n, n + 1)]
        # prefer the wished spot: penalize distance from it a little
        x, y = max(cands, key=lambda c: min(clearance(c[0], c[1], feats, bottom, top), 1.0)
                   - 0.02 * ((c[0] - x0) ** 2 + (c[1] - y0) ** 2) ** 0.5)
        x, y = round(x, 2), round(y, 2)
        B.place("MountingHole", "MountingHole_2.2mm_M2", "H%d" % i, x, y, value="M2", in_bom=False)
        holes.append((x, y))
    return holes


def check_holes_inside(B, min_edge=0.8):
    """Every hole must stay min_edge inside the board outline (DRC does not check plain NPTH holes)."""
    bad = []
    for fp in B.footprints:
        for p in fp.Pads():
            if not p.HasHole():
                continue
            x, y = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
            r = pcbnew.ToMM(p.GetDrillSize().x) / 2
            if min(x - r - BOARD_L, BOARD_R - x - r, y - r - BOARD_T, BOARD_B - y - r) < min_edge:
                bad.append("%s hole at %.1f,%.1f too close to the board edge" % (fp.GetReference(), x, y))
    return bad


def check_mounting(B, holes):
    feats = all_holes_and_pads(B)
    bottom, top = courtyards(B, pcbnew.B_CrtYd), courtyards(B, pcbnew.F_CrtYd)
    bad = []
    for (x, y) in holes:
        c = clearance(x, y, [f for f in feats if (f[0] - x) ** 2 + (f[1] - y) ** 2 > 0.01], bottom, top)
        if c < 0:
            bad.append(((x, y), "short of room by %.2f mm" % -c))
    return bad


# Fiducials for the assembly machine, on the side it populates: bare copper dots far apart and off any straight line
FIDUCIALS = ((16.0, 16.0), (337.4, 16.0), (47.0, 104.0))


def add_fiducials(B):
    for i, (x, y) in enumerate(FIDUCIALS, start=1):
        B.place("Fiducial", "Fiducial_1mm_Mask2mm", "FID%d" % i, x, y, bottom=True, value="fiducial", in_bom=False)


def add_outline(B):
    B.rounded_rect(BOARD_L, BOARD_T, BOARD_R, BOARD_B, CORNER_R)


def keep_clear(B, holes):
    """Rule areas around the mounting holes: no track or via under a standoff (bottom) or a screw head (top); the DRC
    enforces them. The ground pour may stay: it is the only net there."""
    for x, y in holes:
        for layer, r in ((pcbnew.B_Cu, STANDOFF_R), (pcbnew.F_Cu, HEAD_R)):
            z = pcbnew.ZONE(B.b)
            z.SetIsRuleArea(True)
            z.SetZoneName("standoff" if layer == pcbnew.B_Cu else "screw head")
            z.SetDoNotAllowTracks(True)
            z.SetDoNotAllowVias(True)
            z.SetDoNotAllowPads(False)
            z.SetDoNotAllowZoneFills(False)
            z.SetDoNotAllowFootprints(False)
            z.SetLayer(layer)
            o = z.Outline()
            o.NewOutline()
            for i in range(32):
                a = math.pi * i / 16
                o.Append(mm(x + r * math.cos(a)), mm(y + r * math.sin(a)))
            B.b.Add(z)


def setup_rules(B):
    ds = B.b.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    ds.m_TrackMinWidth = mm(0.15)
    ds.m_MinClearance = mm(0.15)
    ds.m_ViasMinSize = mm(0.6)
    ds.m_MinThroughDrill = mm(0.3)
    # gerbers, drill and CPL files use the bottom-left board corner as origin (all coordinates positive)
    ds.SetAuxOrigin(pt(BOARD_L, BOARD_B))


def to_slab(x, y):
    """KiCad mm -> case 'slab frame': origin at the front-left corner of the key area, y towards the back."""
    return round(x - KX, 3), round(KY + L.HEIGHT * U - y, 3)


def write_interface(path, holes, ports):
    """Everything the case and firmware generators need to know about the PCB (positions in slab frame)."""
    l, f = to_slab(BOARD_L, BOARD_B)
    r, b = to_slab(BOARD_R, BOARD_T)
    data = {
        "key_area": [round(L.WIDTH * U, 3), round(L.HEIGHT * U, 3)],
        "pcb": {"left": l, "right": r, "front": f, "back": b, "thickness": 1.6},
        "mount_holes": [to_slab(x, y) for x, y in holes],
        "ports": {},
    }
    for name, v in ports.items():
        if name == "matrix":
            data[name] = v
        elif name == "bolts":
            data["ports"]["bolts"] = [to_slab(x, y) for x, y in v]
        elif name == "window":
            data["ports"]["window"] = {"x0": round(v[0] - KX, 3), "x1": round(v[2] - KX, 3)}
        else:
            x, y = to_slab(*v)
            data["ports"][name] = {"x": x, "y": y}
    path.write_text(json.dumps(data, indent=1))


# Net classes, for whoever opens the board in KiCad (the generated tracks have their own widths): supplies, and the nets
# that start at the RP2040's 0.4 mm-pitch pads. Patterns: KiCad wildcards.
POWER_NETS = ("GND", "VBUS", "AUD_5V", "AMP_5V")
FINE_NETS = ("3V3", "1V1", "XIN", "XOUT", "SWCLK", "SWDIO", "RESET", "RP_DP", "RP_DN", "QSPI_*", "ROW*", "COL*",
             "LED_RED", "VBUS_SENSE", "AUD_EN", "AMP_ON")

# Design rules on top of the project's (JLCPCB's standard 2-layer process allows 0.127 mm track and gap).
DRC_RULES = """(version 1)
(rule "edge-mounted parts (USB-C)"
  (condition "A.Parent.Reference == 'J1'")
  (constraint edge_clearance (min 0mm)))
"""


def patch_project(pro):
    """pcbnew.SaveBoard keeps KiCad's default net classes and limits in the .kicad_pro; write ours so the DRC sees them."""
    d = json.loads(pro.read_text())
    rules = d["board"]["design_settings"]["rules"]
    rules.update(min_track_width=0.2, min_clearance=0.15, min_hole_clearance=0.2, min_copper_edge_clearance=0.3,
                 min_resolved_spokes=1)  # one thermal spoke is enough: every ground pad has a track and a via as well
    ns = d["net_settings"]
    # the DRC's limit is 0.15 mm (the RP2040's pads are 0.2 mm apart, the codec's 0.2)
    default = dict(ns["classes"][0], track_width=0.25, clearance=0.15, via_diameter=0.6, via_drill=0.3)
    power = dict(default, name="Power", track_width=0.5, via_diameter=0.7, via_drill=0.35, priority=0)
    fine = dict(default, name="Fine", track_width=0.2, priority=1)
    ns["classes"] = [default, power, fine]
    ns["netclass_patterns"] = [{"netclass": "Power", "pattern": n} for n in POWER_NETS] + \
        [{"netclass": "Fine", "pattern": n} for n in FINE_NETS]
    pro.write_text(json.dumps(d, indent=2))


def build(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    pcb = out_dir / "lira-routed.kicad_pcb"
    for ext in (".kicad_pro", ".kicad_prl"):  # NewBoard would load the previous run's project (and its rules): the
        pcb.with_suffix(ext).unlink(missing_ok=True)  # same sources must give the same board whatever is in build/
    pcb.with_suffix(".kicad_dru").write_text(DRC_RULES)
    B = Board(pcb)
    setup_rules(B)
    add_outline(B)
    add_keys(B)
    ports = add_electronics(B)
    holes = add_mounting(B)
    for h, why in check_mounting(B, holes):
        raise SystemExit("mounting hole at %.1f, %.1f: %s" % (h[0], h[1], why))
    for why in check_holes_inside(B):
        raise SystemExit(why)
    keep_clear(B, holes)
    add_fiducials(B)
    placed = {fp.GetReference(): fp for fp in B.footprints}
    keys = sorted(L.KEYS, key=lambda k: (k.row, k.col))  # the order of circuit.matrix()
    route_matrix(B, {(k.row, k.col): key_center(k) for k in keys}, [(k.row, k.col) for k in keys])
    route_electronics(B, placed)
    B.b.BuildConnectivity()
    pcbnew.SaveBoard(str(pcb), B.b)
    patch_project(pcb.with_suffix(".kicad_pro"))
    write_interface(out_dir / "interface.json", holes, dict(ports, matrix=circuit.pin_map()))
    print("wrote %s: %d footprints, %d nets, board %.1f x %.1f mm" % (
        pcb.name, len(B.footprints), len(B.nets), BOARD_R - BOARD_L, BOARD_B - BOARD_T))


if __name__ == "__main__":
    build(BUILD / "pcb")
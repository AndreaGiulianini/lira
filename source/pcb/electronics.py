"""Placement of the electronics (everything that is not a key) in the strip behind the top row, on the bottom side.

The connectivity comes from pcb/circuit.py and the tracks from pcb/route_usb.py, route_mcu.py and route_audio.py; this file
decides where each part goes. The parts stand in the order in which the signals pass, so that the tracks between them are
short, on one layer and do not cross: receptacle, ESD array, hub; RP2040 with its flash on the right and its crystal in
front; then the sound card, codec -> amplifier -> jack.

Coordinates are board mm as KiCad shows them: the strip goes from y = 10 (back edge) to y = 32, where the keys begin. On the
bottom side a two-pad part at 0 degrees has pad 1 on the left; 90 puts pad 1 towards the keys, 180 on the right, 270
towards the back edge.
"""
import pcbnew

import circuit
from copper import centre, mm, pt
from route_audio import route_audio
from route_mcu import route_mcu
from route_usb import route_usb

STRIP_DEPTH = 22.0  # mm of PCB behind the top row
BACK = 10.0  # board y of the back edge

X_USB = 110.0  # USB-C receptacle (about 30 % of the width, like the M0110's cord jack)
X_JACK = 243.0  # headset jack
BOLTS_X, BOLTS_Y = (40.0, 185.0, 275.0), 21.0  # M3 case bolts through the strip: the case's boss passes through the hole
BOLT_HOLE = 7.4
JACK_PEG = 1.0  # locating holes of the headset jack (HRO PJ-320D-4A drawing: 1.00 mm for 0.75 mm pegs; KiCad: 1.6)
# 3D models KiCad 10 does not ship for these footprints: the headset jack's is made by case/jack_model.py, the hub
# has the body of the generic 3 x 3 mm QFN-16
MODELS = {"J3": "lib/lira.3dshapes/Jack_3.5mm_PJ-320D-4A.step",
          "U5": "${KICAD10_3DMODEL_DIR}/Package_DFN_QFN.3dshapes/QFN-16-1EP_3x3mm_P0.5mm_EP1.8x1.8mm.step"}

POSITIONS = {
    # --- USB-C on the back edge (it overhangs it by 0.4 mm), its pull-downs and the ESD array right behind it, turned
    # so that both lines run straight through; the TVS under the receptacle's VBUS contact
    "J1": (X_USB, 13.25, 0), "R108": (107.2, 19.0, 180), "R109": (111.68, 19.47, 270), "U4": (109.5, 21.55, 90),
    "D108": (112.6, 22.62, 270),
    # test point and divider on the receptacle's other VBUS contact
    "TP6": (103.35, 19.3, 0), "R8": (105.45, 20.02, 270), "R9": (105.45, 23.05, 270),
    # 3.3 V regulator and the damped bulk capacitors on the VBUS track
    "U3": (118.3, 14.2, 0), "C102": (116.9, 16.85, 0), "C108": (121.15, 16.0, 270), "TP3": (119.3, 18.5, 0),
    "R7": (121.15, 12.875, 270), "C104": (123.65, 13.7, 0), "C143": (123.65, 11.95, 0),
    # hub: upstream pins facing the ESD array, crystal and the two downstream ports on the other sides
    "U5": (118.0, 26.1, 180), "C110": (117.85, 22.475, 90), "C112": (119.7, 22.475, 90), "Y2": (122.6, 24.2, 90),
    # status LED behind the port window in the back wall
    "D103": (101.0, 12.0, 90), "R107": (101.0, 15.2, 270),
    # --- RP2040 turned 180 degrees: pads 43-56 (supplies, USB, QSPI) towards the back edge, 15-28 (crystal, SWD, RUN)
    # towards the keys, the matrix lines on both sides. A capacitor at every supply pin
    "U1": (138.0, 22.5, 180),
    "C8": (133.0, 17.35, 90), "C5": (134.0, 17.35, 90), "C11": (135.0, 17.35, 90), "C12": (136.0, 17.35, 90),
    "C6": (138.0, 17.35, 90), "C103": (131.2, 17.0, 90), "C16": (131.2, 19.35, 180), "C1": (143.5, 19.55, 0),
    "C9": (137.9, 29.6, 270), "C3": (139.35, 29.6, 270),
    "R6": (135.75, 13.55, 90), "R5": (137.3, 13.55, 90),
    # flash, turned so that the six lines reach it without crossing; BOOT button under the case's paperclip hole
    "U2": (145.3, 15.0, 180), "C15": (139.7, 13.15, 180), "R2": (151.96, 15.0, 180), "R3": (151.96, 16.6, 0),
    "SW101": (157.2, 15.5, 0),
    # crystal; RUN's pull-up, debug pads and RESET button in front
    "Y1": (142.6, 29.6, 270), "R1": (140.3, 29.0, 270), "C14": (140.3, 31.0, 270), "C13": (144.85, 28.5, 270),
    "R4": (138.0, 33.4, 180), "TP1": (140.7, 33.6, 0), "TP2": (142.75, 33.6, 0), "TP4": (144.8, 33.6, 0),
    "SW102": (149.6, 30.2, 0),
    # --- sound card: supply switch; codec, digital side on the left, USB in front
    "U8": (176.0, 16.4, 270), "C130": (173.4, 14.6, 180), "R119": (178.3, 13.9, 0), "C114": (173.6, 18.6, 180),
    "R118": (176.6, 19.4, 270),
    "U6": (200.0, 20.0, 0), "C119": (192.9, 18.6, 180), "C118": (192.9, 20.4, 180),
    "R111": (198.7, 26.65, 90), "R110": (200.3, 26.65, 90), "C120": (202.6, 26.9, 270),
    # microphone: bias and coupling on the back edge
    "R114": (206.9, 12.3, 0), "C121": (207.0, 15.45, 90), "C127": (209.45, 14.6, 270), "R115": (212.05, 12.3, 0),
    "C129": (213.2, 17.95, 180), "C141": (213.2, 15.6, 180), "R116": (216.4, 14.6, 270),
    # codec's analog supply and line-out bias, coupling capacitors to the amplifier
    "C140": (207.0, 19.25, 0), "C122": (209.8, 20.95, 0), "C123": (216.0, 20.6, 270), "C126": (218.6, 20.2, 0),
    "C117": (207.4, 23.6, 270), "C142": (209.3, 23.6, 270), "L101": (211.2, 23.6, 90),
    "C115": (205.5, 26.6, 270), "C116": (207.1, 26.6, 270), "L102": (208.7, 26.6, 90), "C113": (213.2, 27.3, 90),
    # headphone amplifier, inputs on the left, charge pump on the right, supply and enable in front
    "U7": (223.5, 20.6, 0), "C133": (223.6, 24.85, 270), "L105": (225.7, 26.6, 90), "R124": (227.4, 26.6, 90),
    "R113": (229.9, 24.6, 180), "C134": (228.3, 22.9, 0), "C136": (227.2, 20.35, 90), "C135": (226.9, 17.6, 0),
    "JP3": (223.4, 15.9, 0), "R112": (223.6, 13.9, 180),
    # headset jack on the back edge (its 2 mm nose overhangs it by 1.8 mm); ferrites, 100 pF and ESD clamps before it
    "L104": (233.4, 15.35, 0), "L103": (233.4, 21.45, 0), "C125": (236.4, 12.8, 90), "D106": (236.4, 16.4, 270),
    "D105": (236.4, 20.4, 90), "C124": (236.4, 24.4, 270), "J3": (X_JACK, 16.55, 270), "D107": (244.2, 24.6, 270),
    "C128": (246.0, 26.4, 270),
}


def add_electronics(B):
    """Places and routes the electronics; returns the positions the case needs (gen_pcb.write_interface)."""
    parts = {p.ref: p for p in circuit.electronics()}
    assert set(parts) == set(POSITIONS), "parts and positions differ: %s" % sorted(set(parts) ^ set(POSITIONS))
    placed = {}
    for ref, part in parts.items():
        lib, name = part.footprint.split(":")
        x, y, rot = POSITIONS[ref]
        placed[ref] = B.place(lib, name, ref, x, y, rot=rot, bottom=True, value=part.value, nets=part.nets,
                              lcsc=part.lcsc, in_bom=part.lcsc is not None)
    set_holes(placed["J3"], JACK_PEG)
    for ref, step in MODELS.items():
        model = pcbnew.FP_3DMODEL()
        model.m_Filename = step
        placed[ref].Models().clear()
        placed[ref].Models().push_back(model)
    for i, x in enumerate(BOLTS_X, start=1):
        set_holes(B.place("MountingHole", "MountingHole_3.2mm_M3", "HB%d" % i, x, BOLTS_Y, value="case bolt",
                          in_bom=False), BOLT_HOLE)
    for ref in ("J1", "J3"):
        trim_silkscreen(placed[ref], BACK + 0.35)
    labels(B, placed)
    return {"usb": (X_USB, BACK), "window": (POSITIONS["D103"][0] - 4.0, BACK, X_USB + 7.0),
            "boot": POSITIONS["SW101"][:2], "jack": (X_JACK, BACK), "bolts": [(x, BOLTS_Y) for x in BOLTS_X]}


def route_electronics(B, placed):
    route_usb(B, placed)
    route_mcu(B, placed)
    route_audio(B, placed)


def set_holes(fp, d):
    """Diameter of a footprint's unplated holes."""
    size = pcbnew.VECTOR2I(mm(d), mm(d))
    for p in fp.Pads():
        if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            p.SetDrillSize(size)
            p.SetSize(size)


def trim_silkscreen(fp, y):
    """The outline of a connector that overhangs the back edge ends just inside the board."""
    for g in [g for g in fp.GraphicalItems() if g.GetLayer() == pcbnew.B_SilkS]:
        a, b = g.GetStart(), g.GetEnd()
        if max(a.y, b.y) < mm(y):
            fp.Remove(g)
        elif min(a.y, b.y) < mm(y):  # only the vertical sides cross the edge
            (g.SetStart if a.y < b.y else g.SetEnd)(pcbnew.VECTOR2I(a.x, mm(y)))


def label(B, text, x, y, size=1.0, angle=0):
    """Bottom silkscreen text (mirrored, so it reads right from below); 1.0 mm is JLCPCB's smallest legible text (line
    0.16 mm, its minimum is 0.153)."""
    s = pcbnew.PCB_TEXT(B.b)
    s.SetText(text)
    s.SetLayer(pcbnew.B_SilkS)
    s.SetMirrored(True)
    s.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    s.SetTextThickness(mm(0.16 if size < 1.2 else 0.2))
    s.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
    s.SetTextAngleDegrees(angle)
    s.SetPosition(pt(x, y))
    B.b.Add(s)


def labels(B, placed):
    """What a builder needs to read on the bottom: the debug pads, the jumper, the LED, the test points, the buttons, the
    headset jack and the board's name. Kept clear of the vias and of the parts' outlines."""
    for ref, text, dx, dy in (("TP1", "D", 0.5, -1.45), ("TP2", "C", 0.0, -1.45), ("TP4", "G", 0.0, -1.45),
                              ("TP3", "3V3", 2.4, 0.6), ("TP6", "VBUS", -3.2, 0.0), ("D103", "CAPS", -3.0, 0.0),
                              ("JP3", "-6dB", 0.0, 1.95), ("SW101", "BOOT", 0.0, 3.6), ("SW102", "RESET", 5.9, 0.0),
                              ("J3", "HEADSET (CTIA)", 10.6, -2.6)):
        x, y = centre(placed[ref])
        label(B, text, x + dx, y + dy)
    label(B, "LIRA  rev C", 72.0, 18.95, 1.5)
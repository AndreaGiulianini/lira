"""The sound card in copper: supply switch, codec, microphone and line inputs, headphone amplifier, jack.

The signal runs from left to right, codec -> amplifier -> jack, on the bottom layer over a whole ground plane (the one
jump of this block is VBUS at the switch, route_usb.sound_card_supply). The microphone's parts are on the back edge, away
from the switched supply and from the amplifier's charge pump, which are at the front; every capacitor has its own via to
the plane; the two line-level channels cross once, one passing between the pads of the other's coupling capacitor.
"""
from copper import Pads, drop, ground, route, track, via
from route_usb import sound_card_supply

W = 0.2
POWER_Y = 29.1  # the switched 5 V runs along the front of the block, with a tap for every ferrite bead


def route_audio(B, placed):
    P = Pads(placed)
    sound_card_supply(B, P, placed)
    switch(B, P, placed)
    codec_left(B, P, placed)
    codec_right(B, P, placed)
    microphone(B, P, placed)
    line(B, P)
    amplifier(B, P, placed)
    jack(B, P, placed)


def switch(B, P, placed):
    g = P("U8", 2)
    drop(B, "GND", *g, g[0], g[1] - 1.11, 0.3)
    ground(B, placed["C130"])
    ground(B, placed["R119"])
    ground(B, placed["C114"])
    qod, r = P("U8", 5), P("R118", 1)
    route(B, "AUD_QOD", [qod, (qod[0], r[1] - (r[0] - qod[0])), r], W, cut=0)
    out, x = P("U8", 6), 175.0
    end = P("L105", 1)
    route(B, "AUD_5V", [out, (x, out[1] + 0.6), (x, POWER_Y), (end[0], POWER_Y), end], 0.6, cut=1.0)
    c, r = P("C114", 1), P("R118", 2)
    track(B, "AUD_5V", *c, x, c[1], 0.5)
    track(B, "AUD_5V", *r, x, r[1], 0.3)
    for ref in ("L102", "L101", "C113"):
        a = P(ref, 1)
        track(B, "AUD_5V", *a, a[0], POWER_Y, 0.5)
    ground(B, placed["C113"])


def codec_left(B, P, placed):
    """Left and front of the codec: its 1.8 V and 3.3 V regulators, the straps, USB; ground pins inwards to vias under
    the body (there is no exposed pad)."""
    u = "U6"
    p7, p8, c118, c119 = P(u, 7), P(u, 8), P("C118", 1), P("C119", 1)
    route(B, "DREG33", [p8, (c119[0] + (p8[1] - c119[1]), p8[1]), c119], W, cut=0)
    route(B, "DREG18", [p7, (c118[0] + (c118[1] - p7[1]), p7[1]), c118], W, cut=0)
    ground(B, placed["C118"])
    ground(B, placed["C119"])
    # PWRSEL and MSEL to the codec's own 3.3 V, under it
    p6, p40 = P(u, 6), P(u, 40)
    x = 197.05
    route(B, "DREG33", [p40, (p40[0], 22.8), (x, 22.8), (x, p8[1]), p8], W, cut=0.4)
    track(B, "DREG33", *p6, x, p6[1], W)
    for pin, (vx, vy) in ((10, (197.5, 18.25)), (12, (197.5, 17.25))):
        px, py = P(u, pin)
        drop(B, "GND", px, py, vx, vy, W)
    px, py = P(u, 20)
    drop(B, "GND", px, py, px, 17.4, W)
    # USB, through the 22 ohm resistors; 3.6 V regulator
    for net, pin, ref in (("CM_DN", 44, "R111"), ("CM_DP", 43, "R110")):
        (px, py), (rx, ry) = P(u, pin), P(ref, 2)
        route(B, net, [(px, py), (px, ry - 0.2 - abs(rx - px)), (rx, ry - 0.2), (rx, ry)], W, cut=0)
    (px, py), (cx, cy) = P(u, 39), P("C120", 1)
    route(B, "AREG36", [(px, py), (px, cy - (cx - px)), (cx, cy)], W, cut=0)
    ground(B, placed["C120"], side=(1.0, 0))


def codec_right(B, P, placed):
    """The analog side: reference and line-out bias, and the supplies with their capacitors at the pins."""
    u = "U6"
    x26, y26 = P(u, 26)
    r = P("R114", 1)
    route(B, "VBIAS", [(x26, y26), (205.4, y26), (205.4, r[1]), r], W, cut=0.4)
    (px, py), c = P(u, 27), P("C121", 1)
    route(B, "VREF", [(px, py), (c[0] - (py - c[1]), py), c], W, cut=0)
    ground(B, placed["C121"], side=(1.2, 0.2))
    (px, py), c = P(u, 31), P("C122", 1)
    route(B, "LOBS", [(px, py), (c[0] - (c[1] - py), py), c], W, cut=0)
    ground(B, placed["C122"], side=(1.25, 0))
    # AVDD 29 and 34: a capacitor each at the pin, tied under the codec, one ferrite bead
    p29, p34, c140, c117 = P(u, 29), P(u, 34), P("C140", 1), P("C117", 1)
    track(B, "AUD_AVDD", *p29, *c140, 0.25)
    x = 202.9
    route(B, "AUD_AVDD", [p29, (x, p29[1]), (x, p34[1]), p34], 0.25, cut=0.3)
    l101 = P("L101", 2)
    route(B, "AUD_AVDD", [p34, (205.25, p34[1]), (205.25 + c117[1] - p34[1], c117[1]), c117, l101], 0.25, cut=0)
    ground(B, placed["C140"], reach=0.85, width=0.3)
    x = (P("C117", 2)[0] + P("C142", 2)[0]) / 2
    y = P("C117", 2)[1]
    route(B, "GND", [P("C117", 2), P("C142", 2)], 0.4)
    via(B, "GND", x, y)
    # DVDD 35
    p35, c115, l102 = P(u, 35), P("C115", 1), P("L102", 2)
    route(B, "AUD_DVDD", [p35, (205.3, p35[1]), (205.3, c115[1]), l102], 0.25, cut=0.3)
    for ref in ("C115", "C116"):
        ground(B, placed[ref], reach=0.88)
    # ground pins 25 and 36 inwards, 33 out to a via between the right channel and AVDD
    px, py = P(u, 25)
    drop(B, "GND", px, py, 202.35, 17.35, W)
    px, py = P(u, 36)
    drop(B, "GND", px, py, 202.5, 22.65, W)
    px, py = P(u, 33)
    drop(B, "GND", px, py, 205.65, py + 0.05, W)


def microphone(B, P, placed):
    """Bias and coupling, along the back edge. The line from the jack passes behind the amplifier's block."""
    r114, c127, r115 = P("R114", 2), P("C127", 1), P("R115", 1)
    route(B, "MICB", [r114, r115], 0.25)
    track(B, "MICB", c127[0], r114[1], *c127, 0.25)
    ground(B, placed["C127"], side=(0, 1.15))
    a, b, r116 = P("C129", 1), P("C141", 1), P("R116", 2)
    track(B, "MICR", *a, *b, 0.25)
    track(B, "MICR", b[0], r116[1], *r116, 0.25)
    (px, py), c, c2 = P("U6", 28), P("C129", 2), P("C141", 2)
    route(B, "MICIN", [(px, py), (205.7, py), (205.85, py - 0.15), (c[0], py - 0.15)], W, cut=0)
    route(B, "MICIN", [(c[0], py - 0.15), c, c2], W, cut=0)
    # from the jack's sleeve, by its clamp, under the jack's body to the back edge and left to the two resistors
    s, d, c128, r116, r115 = P("J3", "S"), P("D107", 1), P("C128", 1), P("R116", 1), P("R115", 2)
    route(B, "MIC", [s, (d[0], s[1]), d], 0.25, cut=0)
    route(B, "MIC", [d, (c128[0], d[1]), c128], 0.25, cut=0.5)
    route(B, "MIC", [(d[0], s[1]), (d[0], 15.3), (241.75, 15.3), (241.75, 10.85), (r115[0], 10.85), r115], 0.25, cut=0.8)
    track(B, "MIC", r116[0], 10.85, *r116, 0.25)
    ground(B, placed["D107"])
    ground(B, placed["C128"])


def line(B, P):
    """Codec -> coupling capacitors -> amplifier; the right channel passes under the left one's capacitor."""
    (px, py), c = P("U6", 30), P("C123", 1)
    route(B, "LOL", [(px, py), (205.1, py), (205.2, 19.85), (c[0], 19.85), c], W, cut=0)
    (px, py), c = P("U6", 32), P("C126", 1)
    y_low, y_mid = 21.95, (P("C123", 1)[1] + P("C123", 2)[1]) / 2
    route(B, "LOR", [(px, py), (205.9, py), (205.9 + y_low - py, y_low), (213.6, y_low), (213.6 + y_low - y_mid, y_mid),
                     (c[0] - (y_mid - c[1]), y_mid), c], W, cut=0)
    a, b = P("C123", 2), P("U7", 1)
    route(B, "AMP_INL", [a, b], W)
    a, b = P("C126", 2), P("U7", 4)
    route(B, "AMP_INR", [a, (a[0] + 0.8, a[1]), (a[0] + 0.8 + a[1] - b[1], b[1]), b], W, cut=0)


def amplifier(B, P, placed):
    u = "U7"
    ax, ay = P(u, 17)
    for pin in (2, 3, 7, 10):  # both + inputs, G1 and the charge pump's ground to the exposed pad
        x, y = P(u, pin)
        track(B, "GND", x, y, ax if abs(x - ax) > abs(y - ay) else x, y if abs(x - ax) > abs(y - ay) else ay, W)
    via(B, "GND", ax, ay)
    x, y = P(u, 15)  # SGND, the outputs' reference, straight to the plane
    route(B, "GND", [(x, y), (x, y + 0.75), (x - 0.15, y + 0.9), (x - 0.15, y + 1.05)], W, cut=0)
    via(B, "GND", x - 0.15, y + 1.05)
    # charge pump
    for net, pin, ref, pad in (("AMP_CPN", 9, "C136", 2), ("AMP_CPP", 11, "C136", 1)):
        (px, py), (cx, cy) = P(u, pin), P(ref, pad)
        route(B, net, [(px, py), (cx - abs(cy - py), py), (cx, cy)], 0.25, cut=0)
    (px, py), (cx, cy) = P(u, 8), P("C135", 1)
    route(B, "AMP_VSS", [(px, py), (px, cy + (cx - px) - 0.3), (cx - 0.3, cy), (cx, cy)], 0.25, cut=0)
    (px, py), (cx, cy) = P(u, 12), P("C134", 1)
    route(B, "AMP_VDDH", [(px, py), (px + 0.5, py), (px + 0.5 + cy - py, cy), (cx, cy)], 0.25, cut=0)
    ground(B, placed["C135"])
    x, y = P("C134", 2)
    x2, y2 = P("R113", 2)
    route(B, "GND", [(x, y), (x2, y2)], 0.3)
    via(B, "GND", x, (y + y2) / 2)
    # supply: ferrite bead, 2.2 uF, pin
    p14, c133, l105 = P(u, 14), P("C133", 1), P("L105", 2)
    route(B, "AMP_5V", [p14, (p14[0], c133[1])], 0.25)
    route(B, "AMP_5V", [(c133[0], 24.3), (l105[0], 24.3), l105], 0.4, cut=0.8)
    ground(B, placed["C133"], side=(1.0, 0.1))
    # gain and enable
    g0, jp, r112 = P(u, 6), P("JP3", 1), P("R112", 2)
    route(B, "AMP_G0", [g0, (g0[0], jp[1] + 1.3), (jp[0], jp[1] + 0.8), jp, r112], W, cut=0)
    drop(B, "GND", *P("JP3", 2), P("JP3", 2)[0] + 1.1, P("JP3", 2)[1], 0.3)
    en, r124, r113, r112 = P(u, 13), P("R124", 2), P("R113", 1), P("R112", 1)
    route(B, "AMP_EN", [en, (en[0], 22.5), (en[0] + 1.25, 23.75), (r124[0], 23.75), r124, (r113[0], r124[1]), r113,
                        (r113[0] + 0.175, r113[1]), (r113[0] + 0.175, r112[1]), r112], W, cut=0.5)
    # outputs, one behind and one in front of the amplifier's parts, to the ferrite beads at the jack
    outr, l104 = P(u, 5), P("L104", 1)
    route(B, "HPR2", [outr, (outr[0], 18.75), (221.6, 17.6), (221.6, 12.9), (231.8, 12.9), (231.8, l104[1]), l104], 0.25, cut=0.8)
    outl, l103 = P(u, 16), P("L103", 1)
    y = (P("R124", 1)[1] + P("R124", 2)[1]) / 2
    route(B, "HPL2", [outl, (outl[0], 22.5), (222.35, 22.9), (222.35, y), (231.8, y), (231.8, l103[1]), l103], 0.25, cut=0.8)


def jack(B, P, placed):
    """Each output from its ferrite bead through the 100 pF and the ESD clamp to the contact."""
    for net, bead, clamp, cap, pin in (("HP_R", "L104", "D106", "C125", "R1"), ("HP_L", "L103", "D105", "C124", "T")):
        b, d, c, j = P(bead, 2), P(clamp, 1), P(cap, 1), P("J3", pin)
        route(B, net, [b, d, (j[0] - 1.4 - abs(j[1] - d[1]), d[1]), (j[0] - 1.4, j[1]), j], 0.3, cut=0)
        route(B, net, [d, c], 0.3)
    (x, y6), (_, y5) = P("D106", 2), P("D105", 2)
    route(B, "GND", [(x, y6), (x, y5)], 0.4)
    via(B, "GND", x, (y6 + y5) / 2)
    ground(B, placed["C125"], side=(1.0, 0))
    ground(B, placed["C124"])
    x, y = P("J3", "R2")
    for dy in (-0.4, 0.4):
        drop(B, "GND", x, y + dy, x - 1.75, y + dy, 0.4)

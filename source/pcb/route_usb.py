"""The USB side of the strip in copper: receptacle, protection, 3.3 V regulator, hub, and the two pairs that leave it.

  * The high-speed pair (480 Mbit/s, receptacle -> ESD array -> hub) stays on the bottom layer, without a via: 0.3 mm
    tracks 0.2 mm apart, the ground pour 0.2 mm beside them (finish_pcb.py) and the top ground plane under them: ~96 ohm
    (2D field solver, 1.6 mm FR-4). The doubled contacts of the receptacle are joined behind the pads (D-) and in front of
    them (D+); both lines run straight through the ESD array, so its clamps have no stub.
  * The two full-speed pairs (12 Mbit/s: hub port 3 -> RP2040, port 4 -> codec) have the same shape and stay on the bottom
    layer too: they leave the hub in the order in which they arrive, so nothing crosses them there; what has to pass them
    (3.3 V, the sound card's VBUS) does it on the top layer, at a right angle.
  * VBUS: receptacle -> TVS -> regulator, bulk capacitor and, along the back edge, the sound card's switch.
"""
from copper import PAIR, POWER_VIA, Pads, drop, ground, jump, pair, route, track, via


def route_usb(B, placed):
    P = Pads(placed)
    high_speed(B, P)
    vbus(B, P, placed)
    regulator(B, P, placed)
    hub(B, P, placed)
    to_codec(B, P)
    to_mcu(B, P)


def high_speed(B, P):
    dn_b, dp_a, dn_a, dp_b = (P("J1", n) for n in ("B7", "A6", "A7", "B6"))
    assert dn_b[0] < dp_a[0] < dn_a[0] < dp_b[0], "unexpected USB-C pad order"
    dn4, dn3, dp6, dp1 = (P("U4", n) for n in (4, 3, 6, 1))
    dn11, dp12 = P("U5", 11), P("U5", 12)
    w = PAIR[0]
    route(B, "USB_DN", [dn_a, (dn_a[0], 16.2), (dn_b[0], 16.2), dn_b], w, cut=0.25)
    route(B, "USB_DP", [dp_b, (dp_b[0], 18.45), (dp_a[0], 18.45)], w, cut=0.25)
    route(B, "USB_DN", [dn_b, (dn_b[0], 18.95), (dn4[0], 19.65), dn4, dn3, (dn3[0], 24.0), (109.25, 24.7),
                        (109.25, 25.057), (110.043, dn11[1]), dn11], w, cut=0)
    route(B, "USB_DP", [dp_a, (dp_a[0], 18.45), (dp_a[0], 18.95), (dp6[0], 19.65), dp6, dp1, (dp1[0], 24.0),
                        (109.75, 24.7), (109.75, 24.85), (110.25, dp12[1]), dp12], w, cut=0)
    # the receptacle's ground contacts to the shell's legs beside them
    for contact, dx in (("A12", -1.07), ("A1", 1.07)):
        x, y = P("J1", contact)
        dx = abs(dx) if x > P("U4", 2)[0] else -abs(dx)
        route(B, "GND", [(x, y), (x, y - 0.4), (x + dx, y - 0.92)], 0.4, cut=0)
    # the ESD array's ground, between the lines; the configuration channels' pull-downs
    g = P("U4", 2)
    drop(B, "GND", *g, g[0], 23.75, 0.4)
    cc1, r1, cc2, r2 = P("J1", "A5"), P("R108", 1), P("J1", "B5"), P("R109", 1)
    route(B, "CC1", [cc1, (cc1[0], 18.3), (cc1[0] - r1[1] + 18.3, r1[1]), r1], 0.2, cut=0)
    route(B, "CC2", [cc2, (cc2[0], 18.6), r2], 0.2, cut=0)


def vbus(B, P, placed):
    left, right = sorted((P("J1", "A4"), P("J1", "A9")))
    k = P("D108", 1)
    # the receptacle's two VBUS contacts, joined between its pegs, where its underside is plastic (the metal shell, which
    # is ground, begins at y = 15.43); the left one feeds the divider and the test point
    route(B, "VBUS", [(left[0] + 0.24, 17.0), (left[0] + 0.24, 15.7), (right[0] - 0.24, 15.7), (right[0] - 0.24, 17.0)],
          0.25, cut=0.3)
    r8, tp6 = P("R8", 1), P("TP6", 1)
    route(B, "VBUS", [left, (left[0], 18.35), (r8[0], 18.35), r8], 0.25, cut=0.3)
    track(B, "VBUS", *r8, tp6[0], r8[1], 0.25)
    # the right one: the TVS first, then up to the back edge
    route(B, "VBUS", [right, (right[0], k[1])], 0.5)
    route(B, "VBUS", [(right[0], k[1]), (115.9, k[1]), (115.9, 10.7), (174.9, 10.7)], 0.6, cut=1.0)
    a = P("D108", 2)
    for dy in (-0.35, 0.35):
        drop(B, "GND", *a, a[0] + 1.15, a[1] + dy, 0.5)
    # the ESD array's supply pin, between the pair's lines
    v5 = P("U4", 5)
    x, y = v5[0], v5[1] + 1.05
    track(B, "VBUS", *v5, x, y, 0.3)
    jump(B, "VBUS", [(x, y), (110.6, y), (111.4, y + 0.8)], 0.3, cut=0)
    route(B, "VBUS", [(111.4, y + 0.8), (right[0], y - 0.25)], 0.3, cut=0)
    # damped bulk: 1 ohm, then the two capacitors one above the other; their ground vias are under the larger one's body
    r7, c1, c2 = P("R7", 1), P("C143", 1), P("C143", 2)
    track(B, "VBUS", r7[0], 10.7, *r7, 0.5)
    damp, g = P("C104", 1), P("C104", 2)
    track(B, "VBUS_DAMP", *P("R7", 2), *damp, 0.5)
    track(B, "VBUS_DAMP", *c1, c1[0], damp[1], 0.5)
    track(B, "GND", *c2, c2[0], g[1], 0.5)
    for dy in (-0.35, 0.35):
        drop(B, "GND", *g, g[0] - 0.8, g[1] + dy, 0.4)
    # divider for the firmware
    track(B, "VBUS_SENSE", *P("R8", 2), *P("R9", 1), 0.2)
    ground(B, placed["R9"])
    ground(B, placed["R108"], side=(0, 0.95), width=0.25)
    ground(B, placed["R109"], side=(-0.35, 0.95), width=0.25)


def regulator(B, P, placed):
    vin, en, out = P("U3", 1), P("U3", 3), P("U3", 5)
    for x, y in (vin, en):
        track(B, "VBUS", 115.9, y, x, y, 0.5)
    g = P("U3", 2)
    drop(B, "GND", *g, g[0] + 1.14, g[1], 0.4)
    c = P("C102", 1)
    track(B, "VBUS", 115.9, c[1], *c, 0.5)
    ground(B, placed["C102"], side=(0.7, 0.75))
    ground(B, placed["C108"])
    # 3.3 V: through the output capacitor to the RP2040 (the first jump, under both full-speed pairs), and down to the hub
    route(B, "3V3", [(out[0], 15.3), (124.3, 15.3)], 0.5)
    jump(B, "3V3", [(124.3, 15.3), (128.9, 15.3)], 0.5)
    route(B, "3V3", [(119.3, 15.3), (119.3, 19.4), (118.775, 19.925), (118.775, P("C110", 1)[1])], 0.3, cut=0)


def hub(B, P, placed):
    c110, c112 = P("C110", 1), P("C112", 1)
    track(B, "3V3", *c110, *c112, 0.4)
    for pin in (15, 16):
        x, y = P("U5", pin)
        track(B, "3V3", x, c110[1], x, y, 0.25)
    for ref in ("C110", "C112"):
        ground(B, placed[ref])
    via(B, "GND", *P("U5", 17))  # the exposed pad, its only ground: a via between the four paste windows
    # crystal (no load capacitors: they are inside the hub); its two ground pads share a via under its body
    xo, xi, p1, p3 = P("U5", 1), P("U5", 2), P("Y2", 1), P("Y2", 3)
    route(B, "HUB_XI", [xi, (p1[0] - 0.35, xi[1]), p1], 0.25, cut=0)
    route(B, "HUB_XO", [xo, (120.65, xo[1]), (120.65, 21.9), (p3[0], 21.9), p3], 0.25, cut=0.5)
    crystal_ground(B, P, "Y2")


def crystal_ground(B, P, ref):
    (x2, y2), (x4, y4) = P(ref, 2), P(ref, 4)
    x, y = (x2 + x4) / 2, (y2 + y4) / 2
    route(B, "GND", [(x2, y2), (x, y), (x4, y4)], 0.3, cut=0)
    via(B, "GND", x, y)


def to_codec(B, P):
    """Port 4 to the codec: up beside the RP2040's pair, along the back edge, down past the case bolt."""
    x, y3 = P("U5", 3)
    y = y3 + PAIR[1] / 2
    dn, dp = pair(B, "AUD_DN", "AUD_DP", [(x, y), (125.75, y), (125.75, 11.7), (189.75, 11.7), (189.75, 28.2), (198.0, 28.2)])
    r_dn, r_dp = P("R111", 1), P("R110", 1)
    route(B, "AUD_DN", [dn[-1], (r_dn[0] - (dn[-1][1] - r_dn[1]), dn[-1][1]), r_dn], PAIR[0], cut=0)
    route(B, "AUD_DP", [dp[-1], (r_dp[0] - 0.9, dp[-1][1]), (r_dp[0], dp[-1][1] - 0.9), r_dp], PAIR[0], cut=0)


def to_mcu(B, P):
    """Port 3 to the RP2040's 27 ohm resistors. The hub gives D- on the left, the RP2040 wants D+ on the left: D+ passes
    between the two pads of the D- resistor."""
    x5, y5 = P("U5", 5)
    x = x5 - PAIR[1] / 2
    dn, dp = pair(B, "MCU_DN", "MCU_DP", [(x, y5), (x, 29.15), (127.65, 29.15), (127.65, 13.15), (134.5, 13.15)])
    r6, r5 = P("R6", 2), P("R5", 2)
    mid = (r6[1] + P("R6", 1)[1]) / 2
    route(B, "MCU_DN", [dn[-1], (134.9, dn[-1][1]), (134.9 + dn[-1][1] - r6[1], r6[1]), r6], PAIR[0], cut=0)
    route(B, "MCU_DP", [dp[-1], (dp[-1][0] + mid - dp[-1][1], mid), (r5[0] - (mid - r5[1]), mid), r5], PAIR[0], cut=0)


def sound_card_supply(B, P, placed):
    """VBUS from the back edge to the sound card's switch: a jump under the codec's pair and AUD_EN."""
    c, u = P("C130", 1), P("U8", 1)
    jump(B, "VBUS", [(174.9, 10.7), (174.9, 14.0)], 0.6, size=POWER_VIA)
    route(B, "VBUS", [(174.9, 14.0), c], 0.5, cut=0)
    route(B, "VBUS", [(174.9, 14.0), (u[0], 14.45), u], 0.4, cut=0)
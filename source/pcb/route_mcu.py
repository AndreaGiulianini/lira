"""The RP2040's corner in copper: supplies and decoupling, QSPI flash, crystal, USB resistors, debug pads, and the fan-out
of the matrix lines.

Everything here is on the bottom layer. The top layer under the RP2040, its flash and its crystal is ground, crossed by
two short 3.3 V jumps only (behind the package under the USB lines, in front of it under the SWD lines). After Raspberry
Pi's "Hardware design with RP2040": the capacitors stand at the supply pins, 1 to 4.4 mm of copper away (pins 10, 33 and
50 share a neighbour's, 5 to 7 mm), each with its own via to the ground plane; the core's 1.1 V runs in a ring under the
package, between the pins and the exposed pad.
"""
import pcbnew

import circuit
from copper import Pads, cut_corners, drop, ground, jump, mm, pt, route, track, via
from route_keys import TRUNK_X, TRUNK_Y, WIDTH
from route_usb import crystal_ground

W = 0.2  # tracks at the RP2040's pads (0.4 mm pitch, pads 0.2 mm wide)
EP_VIAS = ((1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0))
# solder paste on the exposed pad in five windows (a centre square and four arms between the vias), 0.2 mm clear of every
# via's copper ring, so that the open vias do not drain the paste: 46 % of the pad (KiCad's four windows: 65 %)
EP_PASTE = (((0.0, 0.0), (1.1, 1.1)), ((0.0, 1.1), (1.0, 0.8)), ((0.0, -1.1), (1.0, 0.8)),
            ((1.1, 0.0), (0.8, 1.0)), ((-1.1, 0.0), (0.8, 1.0)))
RING_1V1, RING_3V3 = 2.3, 2.7  # under the package, from its centre (exposed pad to 1.6 mm, pins from 3.0 mm)


def route_mcu(B, placed):
    P = Pads(placed)
    exposed_pad(B, P, placed["U1"])
    supplies(B, P, placed)
    under_package(B, P)
    flash(B, P, placed)
    usb(B, P)
    crystal(B, P, placed)
    debug(B, P, placed)
    fan_left(B, P)
    fan_right(B, P)


def exposed_pad(B, P, u1):
    cx, cy = P("U1", 57)
    for dx, dy in EP_VIAS:
        via(B, "GND", cx + dx, cy + dy)
    windows = [p for p in u1.Pads() if p.GetNumber() == "" and not p.IsOnCopperLayer()]
    layers = windows[0].GetLayerSet()
    for p in windows:
        u1.Remove(p)
    for (dx, dy), (w, h) in EP_PASTE:
        pad = pcbnew.PAD(u1)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        pad.SetShape(pcbnew.PAD_SHAPE_ROUNDRECT)
        pad.SetRoundRectRadiusRatio(0.15)
        pad.SetLayerSet(layers)
        pad.SetSize(pcbnew.VECTOR2I(mm(w), mm(h)))
        u1.Add(pad)
        pad.SetPosition(pt(cx + dx, cy + dy))


def supplies(B, P, placed):
    """Behind the package: 3.3 V arrives from the regulator (route_usb.py) at x = 128.9 and feeds a bus along the pins
    (C103 bulk, C8 ADC_AVDD, C5 IOVDD 42, C11 VREG_VIN); C12 is VREG_VOUT's; a jump under the two USB lines takes the rail
    to USB_VDD / IOVDD 49 (C6), the flash and, round the flash, IOVDD 1 (C1)."""
    y_in, y_bus = 15.3, 18.4
    route(B, "3V3", [(128.9, y_in), (134.6, y_in)], 0.5)
    pin = {n: P("U1", n) for n in (42, 43, 44, 45, 48, 49)}
    route(B, "3V3", [(129.2, y_in), (129.2, y_bus), (pin[43][0], y_bus)], 0.3)
    track(B, "3V3", pin[43][0], y_bus, pin[44][0], y_bus, W)
    for ref in ("C103", "C8", "C5", "C11"):
        x, y = P(ref, 1)
        track(B, "3V3", x, y, x, y_bus, 0.4)
    for n in (43, 44):
        track(B, "3V3", *pin[n], pin[n][0], y_bus, W)
    x5 = P("C5", 1)[0]
    route(B, "3V3", [pin[42], (x5, pin[42][1]), (x5, y_bus)], W, cut=0.3)
    x, y = P("C12", 1)
    route(B, "1V1", [pin[45], (pin[45][0], y + pin[45][0] - x), (x, y)], W, cut=0)
    # USB_VDD and IOVDD 49 share C6, as in the design guide
    x6, y6 = P("C6", 1)
    x_v = 138.0
    jump(B, "3V3", [(134.6, y_in), (x_v, y_in)], 0.4)
    route(B, "3V3", [pin[48], (pin[48][0], y_in + x_v - pin[48][0]), (x_v, y_in)], W, cut=0)
    route(B, "3V3", [pin[49], (pin[49][0], y6 + x6 - pin[49][0]), (x6, y6)], W, cut=0)
    track(B, "3V3", pin[48][0], y_bus, pin[49][0], y_bus, W)
    ground(B, placed["C103"], side=(-1.1, 0))
    for ref in ("C8", "C5", "C11", "C12"):
        ground(B, placed[ref], reach=0.85, width=0.3)
    ground(B, placed["C6"], reach=0.75, width=0.3)
    # the flash's supply, and on round its right side to its /CS pull-up and to IOVDD 1
    c15, vcc = P("C15", 1), P("U2", 8)
    route(B, "3V3", [(x_v, y_in), (138.1, y_in - 0.1), (138.1, 13.85), (c15[0], 13.85), c15], 0.25, cut=0.3)
    track(B, "3V3", *c15, vcc[0], c15[1], 0.3)
    c1, p1, r2 = P("C1", 1), P("U1", 1), P("R2", 1)
    x_down = (P("R2", 1)[0] + P("R2", 2)[0]) / 2
    route(B, "3V3", [c15, (c15[0], 12.45), (x_down, 12.45), (x_down, 18.85), (c1[0], 18.85), c1], W)
    track(B, "3V3", x_down, r2[1], *r2, W)
    route(B, "3V3", [c1, (c1[0] - (p1[1] - c1[1]), p1[1]), p1], W, cut=0)
    ground(B, placed["C15"], side=(-0.72, -0.4), width=0.3)
    ground(B, placed["C1"], reach=0.87, width=0.3)
    # in front: IOVDD 22 and DVDD 23, one capacitor each
    p22, p23, c3, c9 = P("U1", 22), P("U1", 23), P("C3", 1), P("C9", 1)
    route(B, "3V3", [p22, (p22[0], 28.5), (c3[0], 28.5), c3], W, cut=0.3)
    route(B, "1V1", [p23, (p23[0], c9[1] - (c9[0] - p23[0])), c9], W, cut=0)
    ground(B, placed["C9"], reach=0.87, width=0.3)
    ground(B, placed["C3"], side=(0.15, 0.97), width=0.3)
    ground(B, placed["C16"])  # the divider's 1 nF, on the sense line (fan_left)


def under_package(B, P):
    cx, cy = P("U1", 57)
    # 1.1 V: from the regulator's output (45) to both core supply pins (50 behind, 23 in front, round the left side)
    p45, p50, p23 = (P("U1", n) for n in (45, 50, 23))
    r = RING_1V1
    route(B, "1V1", [p45, (p45[0], cy - r), (p50[0], cy - r), p50], W, cut=0.2)
    route(B, "1V1", [(p45[0], cy - r), (cx - r, cy - r), (cx - r, cy + r), (p23[0], cy + r), p23], W, cut=0.3)
    # 3.3 V: the I/O supply pins in the middle of the fan-out are tied to those at its ends
    r = RING_3V3
    for a, b in ((1, 10), (42, 33)):
        (xa, ya), (_, yb) = P("U1", a), P("U1", b)
        x = cx + (r if xa > cx else -r)
        route(B, "3V3", [(xa, ya), (x, ya), (x, yb), (xa, yb)], W, cut=0.2)
    p22, p10 = P("U1", 22), P("U1", 10)
    route(B, "3V3", [p22, (p22[0], cy + RING_1V1), (cx + r, cy + RING_1V1), (cx + r, p10[1])], W, cut=0.3)
    # TESTEN, grounded, out to a via of its own
    x, y = P("U1", 19)
    route(B, "GND", [(x, y), (x, y + 0.5), (x + 0.2, y + 0.7), (x + 0.2, y + 0.96)], W, cut=0)
    via(B, "GND", x + 0.2, y + 0.96)


def flash(B, P, placed):
    """Six lines, nested so that none crosses another: the inner three into the flash's left column, the outer three
    under its front edge and up into its right column."""
    left = (("QSPI_SD3", 51, 7), ("QSPI_SCLK", 52, 6), ("QSPI_SD0", 53, 5))
    for net, pin, pad in left:
        (x, y), (fx, fy) = P("U1", pin), P("U2", pad)
        route(B, net, [(x, y), (x, fy), (fx, fy)], W, cut=0.5)
    right = (("QSPI_SD2", 54, 3, 17.55, 150.05), ("QSPI_SD1", 55, 2, 17.95, 150.45), ("QSPI_SS", 56, 1, 18.35, 150.9))
    for net, pin, pad, y_run, x_up in right:
        (x, y), (fx, fy) = P("U1", pin), P("U2", pad)
        route(B, net, [(x, y), (x, y_run), (x_up, y_run), (x_up, fy), (fx, fy)], W, cut=0.4)
    for ref, pad in (("R2", 2), ("R3", 1)):  # /CS: pull-up and BOOT resistor, on the line
        x, y = P(ref, pad)
        track(B, "QSPI_SS", 150.9, y, x, y, W)
    (x, y), (bx, by) = P("R3", 2), P("SW101", 1)
    route(B, "BOOT", [(x, y), (bx - (by - y), y), (bx, by)], 0.25, cut=0)
    drop(B, "GND", *P("U2", 4), P("U2", 4)[0] - 1.5, P("U2", 4)[1], 0.4)  # under the flash
    ground(B, placed["SW101"], side=(0, 1.0))


def usb(B, P):
    (x46, y46), (x47, y47) = P("U1", 46), P("U1", 47)
    r6, r5 = P("R6", 1), P("R5", 1)
    route(B, "RP_DN", [(x46, y46), (x46, r6[1] + x46 - r6[0]), r6], W, cut=0)
    route(B, "RP_DP", [(x47, y47), (x47, r5[1] + r5[0] - x47), r5], W, cut=0)


def crystal(B, P, placed):
    """XIN and XOUT leave side by side and turn right together: XIN to the crystal and its 15 pF, XOUT into the 1k."""
    xin, xout, p1, p3 = P("U1", 20), P("U1", 21), P("Y1", 1), P("Y1", 3)
    c13, c14, r1a, r1b = P("C13", 1), P("C14", 1), P("R1", 1), P("R1", 2)
    route(B, "XIN", [xin, (xin[0], 27.5), (c13[0], 27.5), c13], W, cut=0.3)
    track(B, "XIN", p1[0], 27.5, *p1, W)
    route(B, "XOUT", [xout, (xout[0], 27.95), (r1a[0], 27.95), r1a], W, cut=0.3)
    route(B, "XOUT_X", [r1b, c14, (c14[0] + p3[1] - c14[1], p3[1]), p3], W, cut=0)
    crystal_ground(B, P, "Y1")
    ground(B, placed["C13"], reach=0.87, width=0.3)
    g3, g14 = P("C3", 2), P("C14", 2)  # C14 shares C3's via
    track(B, "GND", *g14, g3[0] + 0.15, g3[1] + 0.97, 0.3)


def debug(B, P, placed):
    """RUN to its pull-up and on to the RESET button; the SWD lines, inside that loop, to their pads."""
    clk, dio, run = P("U1", 24), P("U1", 25), P("U1", 26)
    t_dio, t_clk, t_gnd = P("TP1", 1), P("TP2", 1), P("TP4", 1)
    for net, (x, y), (tx, ty), lane in (("SWCLK", clk, t_clk, 32.1), ("SWDIO", dio, t_dio, 32.5)):
        route(B, net, [(x, y), (x, lane), (tx - (ty - lane), lane), (tx, ty)], W, cut=0.4)
    r4, sw = P("R4", 2), P("SW102", 1)
    route(B, "RESET", [run, (run[0], r4[1]), r4, (r4[0], 34.4), (sw[0], 34.4), sw], W, cut=0.4)
    drop(B, "GND", *t_gnd, t_gnd[0] + 1.15, t_gnd[1], 0.4)
    ground(B, placed["SW102"], side=(0, 1.0))
    # R4's 3.3 V: from C3, between the two capacitors and under the SWD lines
    x, r = (P("C9", 1)[0] + P("C3", 1)[0]) / 2, P("R4", 1)
    track(B, "3V3", x, 28.5, x, 31.3, 0.25)
    x_v = r[0] + 0.78
    jump(B, "3V3", [(x, 31.3), (x_v, 31.3 + x_v - x), (x_v, r[1])], 0.3, cut=0)
    track(B, "3V3", x_v, r[1], *r, 0.3)


def fan_left(B, P):
    """Rows, columns 0-5, the status LED and the VBUS divider's line: out of the left side and straight down; the rows
    go on into the key field as a bundle (route_keys.trunk), the others turn left one after the other."""
    for r, pad in enumerate(circuit.ROW_PADS):
        x, y = P("U1", pad)
        route(B, "ROW%d" % r, [(x, y), (TRUNK_X[r], y), (TRUNK_X[r], TRUNK_Y)], W, cut=0.5)
    lines = [("VBUS_SENSE", 41, 129.0, 31.0), ("LED_RED", circuit.LED_PAD, 129.4, 31.5)] + \
        [("COL%d" % c, circuit.COL_PADS[c], 129.8 + 0.4 * c, 32.0 + 0.5 * c) for c in range(6)]
    ends = {"VBUS_SENSE": [(104.2, 31.0), (104.2, 21.5), (P("R9", 1)[0], 21.5)],
            "LED_RED": [(99.4, 31.5), (99.4, P("D103", 2)[1]), P("D103", 2)]}
    for net, pad, xv, y_lane in lines:
        x, y = P("U1", pad)
        if net.startswith("COL"):
            sw = min((P(ref, 1) for ref, fp in P.placed.items() if ref.startswith("SW") and
                      fp.FindPadByNumber("1").GetNetname() == net), key=lambda p: p[1])
            end, width = [(sw[0], y_lane), sw], WIDTH
        else:
            end, width = ends[net], W
        head = cut_corners([(x, y), (xv, y), (xv, y_lane), (xv - 3.0, y_lane)], 0.5)
        route(B, net, head, W, cut=0)
        route(B, net, [head[-1]] + end, width, cut=1.0)
    c16 = P("C16", 1)
    track(B, "VBUS_SENSE", *c16, c16[0], P("U1", 41)[1], W)
    # column 6, alone in front
    x, y = P("U1", circuit.COL_PADS[6])
    sw = min((P(ref, 1) for ref, fp in P.placed.items() if ref.startswith("SW") and
              fp.FindPadByNumber("1").GetNetname() == "COL6"), key=lambda p: p[1])
    route(B, "COL6", [(x, y), (x, 35.0), (sw[0], 35.0 + sw[0] - x), sw], W, cut=0)
    # status LED: its resistor behind it
    track(B, "LED_RED_K", *P("D103", 1), *P("R107", 1), 0.25)
    ground(B, P.placed["R107"])


def fan_right(B, P):
    """Columns 7-16 and the amplifier's enable: out of the right side, down at 45 degrees past the RESET button, then
    along the strip, each to the column it serves. The sound card's enable goes up on its own."""
    pads = [("COL%d" % (7 + i), pad) for i, pad in enumerate(circuit.COL_PADS[7:])] + [("AMP_ON", 3)]
    for k, (net, pad) in enumerate(pads):
        x, y = P("U1", pad)
        d = 126.5 + 0.64 * k  # x - y of the diagonal
        if net == "AMP_ON":
            end = P("R124", 1)
        else:
            end = min((P(ref, 1) for ref, fp in P.placed.items() if ref.startswith("SW") and
                       fp.FindPadByNumber("1").GetNetname() == net), key=lambda p: p[1])
        width = W if net == "AMP_ON" else WIDTH
        if k == 0:
            route(B, net, [(x, y), (y + d, y), (end[0], end[0] - d)], W, cut=0)
            route(B, net, [(end[0], end[0] - d), end], width)
        else:
            lane = 35.0 - 0.5 * k
            route(B, net, [(x, y), (y + d, y), (lane + d, lane)], W, cut=0)
            route(B, net, [(lane + d, lane), (end[0], lane), end], width, cut=1.0)
    x, y = P("U1", 2)
    on, r = P("U8", 3), P("R119", 1)
    route(B, "AUD_EN", [(x, y), (168.0, y), (168.0, 13.0), (on[0], 13.0), on], W, cut=1.0)
    track(B, "AUD_EN", on[0], r[1], *r, W)
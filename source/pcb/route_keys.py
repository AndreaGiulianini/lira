"""The key matrix in copper: columns on the bottom layer, rows on the top layer.

  * A column runs straight down through the socket pads of its keys (pad 1 is 7.085 mm left of the key's centre) and
    changes to the next row's position in the free band between two rows of keys, with 45 degree corners.
  * A row is one straight line on the top layer, over the diodes' cathodes, with a via beside each of them.
  * Each key's switch goes to its diode with one short track on the bottom layer.
  * The four rows reach the RP2040 as a bundle on the bottom layer between columns 5 and 6 (trunk()).
Nothing passes under the M2 standoffs (2.75 mm around the holes H1-H8) nor near the sockets' and stabilizers' holes.
"""
from copper import route, track, via

WIDTH = 0.25  # matrix lines: 0.25 mm, 0.2 mm only at the RP2040's pads (a keyboard PCB flexes: not thinner than needed)
PAD1 = (-7.085, -2.54)  # column pad of the socket, from the key's centre
PAD2 = (5.842, -5.08)  # the other pad
DIODE_Y = 5.0  # the diode's row of pads, from the key's centre (gen_pcb.DIODE_OFFSET)
K_VIA = -2.85  # the row's via, left of the cathode
SD_X = 6.6  # the switch-diode track, right of the socket's mounting holes
JOG = 9.4  # where a column changes position: the middle of the free band under a row of keys

# Row 2 (y = 84.6) meets a mounting hole of the enter key's socket, at (79.2, 84.1): it passes in front of it and sends a
# branch to the enter key's diode, 9.5 mm further to the front, right of the switch.
ENTER_HOLE = (79.217, 84.07)


def columns(B, keys):
    """keys: {(row, col): (x, y)} centres. Every column from its topmost pad to its last one."""
    # exceptions to "jog in the middle of the band": (column, row above) -> the points between the two pads
    x = {rc: c[0] + PAD1[0] for rc, c in keys.items()}
    special = {
        # H7 (157.6, 69.4): column 7 passes right of it and crosses to the left in front of it
        (7, 1): lambda a, b: [(a, 62.6), (a + 0.75, 63.35), (a + 0.75, 72.4), (b, 72.4)],
        # H8 (281.5, 70.6): column 14 comes down right of it
        (14, 1): lambda a, b: [(a, 70.0), (b + 0.75, 70.0), (b + 0.75, 74.2), (b, 74.95)],
        # H6 (48.1, 70.1): column 2 gives way
        (2, 1): lambda a, b: [(a, 65.6), (a + 0.65, 66.25), (a + 0.65, 73.4), (b, 74.05)],
        # stabilizer holes of the bottom row at y = 91.7: the bottom row's columns cross behind them
        (0, 2): lambda a, b: [(a, 87.4), (b, 87.4)],
        (6, 2): lambda a, b: [(a, 87.4), (b, 87.4)],
        # column 6 runs beside the rows' bundle (trunk) and turns before it or after it, so that they do not cross
        (6, 0): lambda a, b: [(a, 49.2), (b, 49.2)],
        (6, 1): lambda a, b: [(a, 71.4), (b, 71.4)],
        # a hole of the enter key's stabilizer at (69.7, 77.2)
        (3, 1): lambda a, b: [(a, 73.2), (a - 2.1, 75.3), (a - 2.1, 79.1), (b, 81.2)],
        (8, 2): lambda a, b: [(a, 87.4), (b, 87.4)],
        (11, 2): lambda a, b: [(a, 87.4), (b, 87.4)],
        # column 15 has no key in row 1: it passes between the keys of columns 14 and 16
        (15, 0): lambda a, b: [(a, 50.9), (309.4, 50.9), (309.4, 70.0), (b, 70.0)],
    }
    for col in sorted({c for _, c in keys}):
        rows = sorted(r for r, c in keys if c == col)
        for r0, r1 in zip(rows, rows[1:]):
            a, b, cut = x[r0, col], x[r1, col], 1.0
            y0, y1 = keys[r0, col][1] + PAD1[1], keys[r1, col][1] + PAD1[1]
            if (col, r0) in special:
                mid = special[col, r0](a, b)
            elif abs(a - b) < 1e-3:
                mid = []
            else:
                y = keys[r0, col][1] + JOG
                mid = [(a, y), (b, y)]
                if abs(a - b) < 3:
                    cut = abs(a - b) / 2  # a small step is a single diagonal
            route(B, "COL%d" % col, [(a, y0)] + mid + [(b, y1)], WIDTH, cut=cut)


def rows(B, keys, enter):
    """The row lines on the top layer, from their first to their last cathode; `enter`: matrix position of the 2u
    vertical key, whose diode is not on the line."""
    for r in sorted({r for r, _ in keys}):
        net = "ROW%d" % r
        line = sorted((x, y) for (kr, kc), (x, y) in keys.items() if kr == r and (kr, kc) != enter)
        y = line[0][1] + DIODE_Y
        x0, x1 = line[0][0] + K_VIA, line[-1][0] + K_VIA
        for x, _ in line:
            cathode(B, net, x, y)
        if r == enter[0]:
            ex, ey = keys[enter]
            hx, hy = ENTER_HOLE
            # below the hole, and from there down to the enter key's diode
            y_low, x_down = hy + 2.35, ex + 3.3
            route(B, net, [(x0, y), (hx - 3.0, y), (hx - 3.0 + y_low - y, y_low), (hx + 3.0 - (y_low - y), y_low),
                           (hx + 3.0, y), (x1, y)], WIDTH, "F", cut=0)
            route(B, net, [(x_down, y_low), (x_down, ey + DIODE_Y), (ex + K_VIA, ey + DIODE_Y)], WIDTH, "F", cut=1.0)
            cathode(B, net, ex, ey + DIODE_Y)
        else:
            track(B, net, x0, y, x1, y, WIDTH, "F")


def cathode(B, net, x, y):
    """The via at a diode's cathode; x: the key's centre."""
    via(B, net, x + K_VIA, y)
    track(B, net, x + K_VIA, y, x - 1.65, y, 0.4)


def switches(B, keys, order):
    """Socket pad 2 -> diode anode, one per key. order: matrix positions in the order of the nets SD1, SD2, ..."""
    for i, rc in enumerate(order, start=1):
        x, y = keys[rc]
        route(B, "SD%d" % i, [(x + PAD2[0], y + PAD2[1]), (x + SD_X, y + PAD2[1] + 0.76), (x + SD_X, y + DIODE_Y),
                              (x + 1.65, y + DIODE_Y)], WIDTH, cut=1.0)


# the rows' bundle on the bottom layer: x of rows 0-3 as it comes from the RP2040 (route_mcu.py)
TRUNK_X = (132.3, 132.8, 133.3, 133.8)
TRUNK_Y = 35.6


def trunk(B, keys):
    """From the electronics strip down between columns 5 and 6: each row leaves the bundle at its own line. Between rows
    0 and 1 the bundle moves right with the columns, between rows 1 and 2 back to the left, and row 3 on to the gap
    left of the space bar's key; inner tracks turn first, so nothing crosses."""
    y = [keys[r, 5 if (r, 5) in keys else 6][1] + DIODE_Y for r in range(4)]
    x0, x1, x2, x3 = TRUNK_X

    def leave(net, x, yr):  # a little to the left before the via, clear of the next row's track
        via(B, net, x - 0.5, yr)
        return [(x, yr - 2.0), (x - 0.5, yr - 1.5), (x - 0.5, yr)]

    route(B, "ROW0", [(x0, TRUNK_Y)] + leave("ROW0", x0, y[0]), WIDTH, cut=0)
    r1, r2, r3 = 137.1, 137.6, 138.1  # beside row 1's keys
    route(B, "ROW1", [(x1, TRUNK_Y), (x1, 50.8), (r1, 50.8)] + leave("ROW1", r1, y[1]), WIDTH, cut=1.0)
    l2, l3 = 127.6, 128.1  # beside row 2's keys
    route(B, "ROW2", [(x2, TRUNK_Y), (x2, 50.3), (r2, 50.3), (r2, 70.2), (l2, 70.2)] + leave("ROW2", l2, y[2]), WIDTH, cut=1.0)
    route(B, "ROW3", [(x3, TRUNK_Y), (x3, 49.8), (r3, 49.8), (r3, 70.7), (l3, 70.7), (l3, 88.4), (138.4, 88.4),
                      (138.4, y[3])], WIDTH, cut=1.0)
    via(B, "ROW3", 138.4, y[3])


def route_matrix(B, centres, order):
    """centres: {(row, col): (x, y)}; order: matrix positions in circuit.matrix() order (SW1, SW2, ...)."""
    columns(B, centres)
    rows(B, centres, enter=(2, 3))
    switches(B, centres, order)
    trunk(B, centres)
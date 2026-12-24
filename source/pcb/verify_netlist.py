"""Proves that the three descriptions of the circuit agree, pin by pin:

    circuit.py (the intended connectivity)  ==  the PCB (what pcbnew will send to JLCPCB)  ==  the schematic

that the parts have room to be soldered, and writes build/netlist.json, the netlist the independent checks read.

    $KPY pcb/verify_netlist.py        (exit code 1 on any difference, or if two parts are too close)
"""
import itertools
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import pcbnew  # noqa: E402

import circuit  # noqa: E402
import layout as L  # noqa: E402
from layout_metrics import measure  # noqa: E402
from paths import BUILD  # noqa: E402

PCB_ONLY_PREFIX = ("H", "ST", "FID")  # mounting holes, stabilizers, fiducials: no electrical meaning
MIN_GAP = 0.3  # mm between the pads of two parts (JLCPCB recommends 0.18 between chips, 0.2 from a SOT to a chip)


def circuit_pins(parts):
    return {(p.ref, num): net for p in parts for num, (name, net) in p.pins.items()}


def pcb_pins(board):
    """{(ref, pad): net or None} of every pad of every footprint on the board (duplicate pad numbers collapse)."""
    out = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref.startswith(PCB_ONLY_PREFIX):
            continue
        for p in fp.Pads():
            num = p.GetNumber()
            if not num:
                continue  # unnumbered mechanical pads
            net = p.GetNetname() or None
            key = (ref, num)
            if key in out and out[key] != net:
                print("PCB: pad %s.%s has two nets (%s, %s)" % (ref, num, out[key], net))
            out[key] = net
    return out


def schematic_pins(net_file):
    """{(ref, pin): net or None} from the netlist exported by kicad-cli (nets are named by the global labels)."""
    import kicad_sym
    tree = kicad_sym.parse(kicad_sym.tokenize(net_file.read_text(encoding="utf-8", errors="replace")))[0]
    nets = next(n for n in tree if isinstance(n, list) and n and n[0] == "nets")
    out = {}
    for net in nets[1:]:
        name = next(x[1] for x in net if isinstance(x, list) and x[0] == "name")
        value = None if name.startswith("unconnected-") else name
        for node in net:
            if isinstance(node, list) and node and node[0] == "node":
                ref = next(x[1] for x in node if isinstance(x, list) and x[0] == "ref")
                pin = next(x[1] for x in node if isinstance(x, list) and x[0] == "pin")
                if not ref.startswith("#"):
                    out[(ref, pin)] = value
    return out


def compare(what, expected, actual, allow_missing_in_actual=()):
    errors = []
    for key, net in sorted(expected.items()):
        if key not in actual:
            if key[0].startswith(allow_missing_in_actual) or net is None:
                continue  # mechanical pads (no net) need not exist in the schematic symbol
            errors.append("%s: %s.%s (%s) missing" % (what, key[0], key[1], net))
        elif actual[key] != net:
            errors.append("%s: %s.%s is on %s, circuit says %s" % (what, key[0], key[1], actual[key], net))
    for key, net in sorted(actual.items()):
        if key not in expected and net:
            errors.append("%s: %s.%s on %s is not in the circuit" % (what, key[0], key[1], net))
    return errors


def spacing(board):
    """(errors, (gap, part, part) of the closest two): pads of different parts closer than MIN_GAP, or under another part.

    KiCad's DRC misses some of these: it accepts overlapping pads that are on the same net, and the push buttons'
    courtyard (LCSC's footprint) is drawn around the body, without the pads.
    """
    errors, closest = [], (math.inf, "", "")
    for copper, yard in ((pcbnew.F_Cu, pcbnew.F_CrtYd), (pcbnew.B_Cu, pcbnew.B_CrtYd)):
        placed = []
        for fp in board.GetFootprints():
            pads = [p for p in fp.Pads() if p.IsOnLayer(copper)]
            if pads:
                box = pads[0].GetBoundingBox()
                for p in pads:
                    box.Merge(p.GetBoundingBox())
                box.Inflate(pcbnew.FromMM(1))
                placed.append((fp.GetReference(), box, [p.GetEffectiveShape(copper) for p in pads],
                               [p.GetEffectiveShape(copper) for p in pads if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD],
                               fp.GetCourtyard(yard)))
        placed.sort(key=lambda part: part[0])  # KiCad's own order changes from one build to the next
        for (a, box_a, pads_a, smd_a, yard_a), (b, box_b, pads_b, smd_b, yard_b) in itertools.combinations(placed, 2):
            if not box_a.Intersects(box_b):
                continue
            gap = min(pcbnew.ToMM(p.GetClearance(q)) for p in pads_a for q in pads_b)
            closest = min(closest, (gap, a, b))
            if gap < MIN_GAP:
                errors.append("spacing: the pads of %s and %s are %.2f mm apart" % (a, b, gap))
            for part, smd, other, area in ((a, smd_a, b, yard_b), (b, smd_b, a, yard_a)):
                if area.OutlineCount() and any(area.Collide(p, 0) for p in smd):
                    errors.append("spacing: a pad of %s is under %s" % (part, other))
    return errors, closest


def main():
    parts = circuit.electronics() + circuit.matrix(L.KEYS)
    expected = circuit_pins(parts)
    board = pcbnew.LoadBoard(str(BUILD / "pcb/lira.kicad_pcb"))
    errors = compare("PCB", expected, pcb_pins(board))
    net_file = BUILD / "sch/netlist.net"
    if net_file.exists():
        sch = schematic_pins(net_file)
        # a net that is only a label name in the schematic but unconnected on a single pin shows as unconnected
        errors += compare("schematic", expected, sch)
    else:
        errors.append("schematic netlist %s not found" % net_file)
    data = circuit.to_json(parts, {"design": "Lira", "matrix": circuit.pin_map(), "notes": circuit.NOTES + circuit.AUDIO_NOTES,
                                   # the copper paths the checks judge (G01)
                                   "layout": measure(board, circuit.LAYOUT_PAIRS)})
    (BUILD / "netlist.json").write_text(json.dumps(data, indent=1))
    tight, closest = spacing(board)
    for e in errors + tight:
        print(e)
    n_pins = sum(1 for v in expected.values() if v)
    print("%d parts, %d connected pins, %d nets — %s" % (
        len(parts), n_pins, len(data["nets"]), "PCB and schematic match the circuit" if not errors
        else "%d DIFFERENCES" % len(errors)))
    print("room for assembly: %s" % ("%d PLACES TOO TIGHT" % len(tight) if tight else
                                     "at least %.2f mm between the pads of two parts (%s and %s)" % closest))
    sys.exit(1 if errors or tight else 0)


if __name__ == "__main__":
    main()
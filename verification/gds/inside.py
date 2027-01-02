#!/usr/bin/env python3
"""The part of read_gds.py that needs KLayout. It runs inside the LibreLane image.

Written by Claude (docs/ai-use.md); README.md in this folder explains it.

    inside.py shapes  GDS OTHER...               are the shapes of the files the same?
    inside.py macros  GDS MACRO.gds...           is each macro in the chip the one of the kit?
    inside.py cells   GDS                        the cells placed in the chip, and its labels
    inside.py compare LAYOUT.cir NETLIST.cir     are the two the same circuit?
    inside.py plant   FAULT GDS OUT              a copy of the GDS with one fault

The result goes to standard output as the last line, in JSON.
"""
import collections
import json
import random
import sys

import klayout.db as kdb

SUPPLIES = ("VPWR", "VGND")
ACTIVE, GATE, METAL1, VIA2, METAL3, NWELL = (1, 0), (5, 0), (8, 0), (29, 0), (30, 0), (31, 0)      # layers of the process
METAL4, METAL4_LABELS, METAL2_LABELS = (50, 0), (50, 25), (10, 25)


def read(path):
    layout = kdb.Layout()
    layout.read(path)
    return layout


def same_shapes(a, cell_a, b, cell_b):
    """Exclusive or of two cells with all that is in them, layer by layer. -> [what differs], number of layers"""
    layers = sorted({(i.layer, i.datatype) for side in (a, b) for i in side.layer_infos()})
    work = kdb.TilingProcessor()
    work.threads, work.dbu = 4, a.dbu
    work.tile_size(200, 200)
    left = {}
    for k in layers:
        for side, layout, cell in (("a", a, cell_a), ("b", b, cell_b)):
            work.input(f"{side}{k[0]}_{k[1]}", layout, cell.cell_index(), layout.layer(*k))
        left[k] = kdb.Region()
        work.output(f"o{k[0]}_{k[1]}", left[k])
        work.queue(f"_output(o{k[0]}_{k[1]}, a{k[0]}_{k[1]} ^ b{k[0]}_{k[1]})")
    work.execute("compare")
    found = [] if a.dbu == b.dbu else [f"the units differ: {a.dbu} and {b.dbu} um"]
    for k, region in left.items():
        if not region.is_empty():
            region.merge()
            box = region.bbox().to_dtype(a.dbu)
            found.append(f"layer {k[0]}/{k[1]}: {region.count()} places, within {box} um")
    return found, len(layers)


def labels(layout):
    """The labels in the top cell itself: {(layer, text, x, y)}"""
    infos = {i: layout.get_info(i) for i in layout.layer_indexes()}
    return {(f"{info.layer}/{info.datatype}", s.text.string, s.text.x, s.text.y)
            for i, info in infos.items() for s in layout.top_cell().shapes(i).each() if s.is_text()}


def all_labels(layout, cell):
    """The labels in a cell and in all that is in it: {(layer, text, x, y)}"""
    found = set()
    for i in layout.layer_indexes():
        info, places = layout.get_info(i), cell.begin_shapes_rec(i)
        places.shape_flags = kdb.Shapes.STexts
        for place in places.each():
            text = place.shape().text.transformed(place.trans())
            found.add((f"{info.layer}/{info.datatype}", text.string, text.x, text.y))
    return found


def shapes(path, *others):
    a, out = read(path), {}
    for other in others:
        b = read(other)
        differ, layers = same_shapes(a, a.top_cell(), b, b.top_cell())
        mine, theirs = labels(a), labels(b)
        if {t[:2] for t in mine} != {t[:2] for t in theirs}:
            differ.append("the labels have other texts")
        elif not (mine <= theirs or theirs <= mine):
            differ.append("the labels are in other places")
        out[other] = {"differ": differ, "layers": layers, "labels": [len(mine), len(theirs)]}
    return out


def macros(path, *kit):
    a, out = read(path), {}
    for file in kit:
        b = read(file)
        name = b.top_cell().name
        mine = a.cell(name)
        if mine is None:
            out[name] = ["the chip has no such cell"]
            continue
        out[name] = same_shapes(a, mine, b, b.top_cell())[0]
        others = all_labels(a, mine) ^ all_labels(b, b.top_cell())          # step 5 names the macro's pins by them
        if others:
            out[name].append(f"{len(others)} labels differ, such as {sorted(others)[0]}")
    return out


def cells(path):
    layout = read(path)
    count = collections.Counter()
    for inst in layout.top_cell().each_inst():
        count[inst.cell.name] += inst.size()
    return {"cells": count, "labels": sorted({t[1] for t in labels(layout)}), "top": layout.top_cell().name}


class Log(kdb.GenericNetlistCompareLogger):
    """Keeps what KLayout's comparer says. Every kind of difference that it can report ends up in `differ`."""

    def __init__(self):
        super().__init__()
        self.differ, self.matched = [], []
        self.here = ""

    def begin_circuit(self, a, b):
        self.here = a.name

    def end_circuit(self, a, b, matching, msg):
        (self.matched if matching else self.differ).append(a.name if matching else f"{a.name} does not match. {msg}".strip())

    def say(self, kind, a, b, msg=""):
        name = lambda x: "nothing" if x is None else x.expanded_name() if hasattr(x, "expanded_name") else \
            x.name() if callable(x.name) else x.name                                    # noqa: E731
        self.differ.append(f"{self.here}: {kind} {name(a)} of the GDS, {name(b)} of the netlist. {msg}".strip())

    def match_pins(self, a, b):
        if a and b and a.name().upper() != b.name().upper():
            self.say("pin", a, b, "They sit at the same place in the circuit.")

    def net_mismatch(self, a, b, msg=""):
        self.say("net", a, b, msg)

    def device_mismatch(self, a, b, msg=""):
        self.say("device", a, b, msg)

    def match_devices_with_different_parameters(self, a, b):
        self.say("size of device", a, b)

    def match_devices_with_different_device_classes(self, a, b):
        self.say("kind of device", a, b)

    def pin_mismatch(self, a, b, msg=""):
        self.say("pin", a, b, msg)

    def subcircuit_mismatch(self, a, b, msg=""):
        self.say("cell", a, b, msg)

    def circuit_mismatch(self, a, b, msg=""):
        self.say("circuit", a, b, msg)

    def circuit_skipped(self, a, b, msg=""):
        self.say("skipped circuit", a, b, msg)

    def device_class_mismatch(self, a, b, msg=""):
        self.say("device class", a, b, msg)


def compare(layout, netlist):
    """Both are SPICE: the cells with their transistors, the macros as empty boxes, and the chip, which comes last."""
    sides, pins, names = [], [], []
    for file in (layout, netlist):
        n = kdb.Netlist()
        n.read(file, kdb.NetlistSpiceReader())
        top = next(c for c in n.each_circuit_top_down())
        used = {s.circuit_ref().name for s in top.each_subcircuit()}
        for name in [c.name for c in n.each_circuit() if c.name not in used and c.name != top.name]:
            n.remove(n.circuit_by_name(name))                   # of the kit's library, not in this chip
        for c in n.each_circuit():
            if c.name != top.name and not any(True for _ in c.each_device()):
                c.dont_purge = True                             # a box: a macro, or a cell without transistors
        n.simplify()
        pins.append({c.name: sorted(p.name() for p in c.each_pin()) for c in n.each_circuit() if c.dont_purge})
        sides.append(n)
        names.append(top.name)
    log, comparer = Log(), kdb.NetlistComparer()
    comparer.max_depth, comparer.max_branch_complexity = 50, 500
    same = comparer.compare(*sides, log)
    for box in sorted(set(pins[0]) | set(pins[1])):
        if pins[0].get(box) != pins[1].get(box):
            log.differ.append(f"the box {box} has other pins: "
                              f"{sorted(set(pins[0].get(box, [])) ^ set(pins[1].get(box, [])))[:6]}")
    chip = names[0]
    if chip not in log.matched and not log.differ:
        log.differ.append(f"{chip} was not compared")
    if not same and not log.differ:
        log.differ.append("KLayout says that the two differ, and not where")
    return {"differ": log.differ, "matched": log.matched}


# ---- planted faults
def wires(layout, layer):
    """The metal of one layer in the top cell and its vias, as separate polygons. The cells' own metal is not in it."""
    top, found = layout.top_cell(), kdb.Region(layout.top_cell().shapes(layout.layer(*layer)))
    for inst in top.each_inst():
        if inst.cell.name.startswith("VIA_"):
            found += kdb.Region(inst.cell.begin_shapes_rec(layout.layer(*layer))).transformed(inst.cplx_trans)
    return found.merged()


def a_missing_via(layout, rnd):
    vias = [i for i in layout.top_cell().each_inst() if i.cell.name.startswith("VIA_Via2_")]
    inst = rnd.choice(vias)
    where = inst.dbbox(layout.layer(*VIA2)).center()
    inst.delete()
    return f"the via between Metal2 and Metal3 of a signal at {where} um is gone"


def a_short(layout, rnd):
    """A piece of Metal3 from one wire to the next one beside it. Should both belong to one net, which the GDS does not say,
    nothing is wrong afterwards and the fault counts as missed; then --seed takes another place."""
    metal = wires(layout, METAL3)
    signal = kdb.Region([p for p in metal.each() if min(p.bbox().width(), p.bbox().height()) < 1000])
    # where two wires run side by side for 0.4 um or more, with 0.6 um or less between them
    gaps = signal.isolated_check(600, False, kdb.Region.Projection, None, 400, None)
    boxes = sorted({(b.left, b.bottom, b.right, b.top) for b in (pair.polygon(0).bbox() for pair in gaps.each())})
    for left, bottom, right, top in rnd.sample(boxes, len(boxes)):
        if right - left < top - bottom:                         # across the gap, and 0.02 um into both wires
            piece = kdb.Box(left - 20, bottom + 100, right + 20, bottom + 300)
        else:
            piece = kdb.Box(left + 100, bottom - 20, left + 300, top + 20)
        if metal.interacting(kdb.Region(piece)).count() == 2:
            layout.top_cell().shapes(layout.layer(*METAL3)).insert(piece)
            return f"a piece of Metal3 joins two wires at {piece.to_dtype(layout.dbu)} um"
    sys.exit("no two wires side by side")


def swapped_labels(layout, rnd):
    found = [s for i in layout.layer_indexes() for s in layout.top_cell().shapes(i).each()
             if s.is_text() and s.text.string not in (*SUPPLIES, "ena")]
    a, b = rnd.sample(sorted(found, key=lambda s: s.text.string), 2)
    x, y = a.text.string, b.text.string
    a.text_string, b.text_string = y, x
    return f"the labels {x} and {y} have changed places"


def a_missing_transistor(layout, rnd):
    """In the cell itself, so in every place where it stands. All pins and wires stay: one of the two transistors that
    pull the output of a NAND gate up has no silicon under its gate."""
    cell = next(c for c in layout.each_cell() if c.name.endswith("_nand2_1"))
    here = lambda layer: kdb.Region(cell.begin_shapes_rec(layout.layer(*layer)))        # noqa: E731
    channel = rnd.choice(sorted((here(ACTIVE) & here(GATE) & here(NWELL)).merged().each(), key=lambda p: p.bbox().left))
    silicon = here(ACTIVE) - kdb.Region(channel)
    cell.shapes(layout.layer(*ACTIVE)).clear()
    cell.shapes(layout.layer(*ACTIVE)).insert(silicon)
    return f"{cell.name} has lost the transistor at {channel.bbox().to_dtype(layout.dbu)} um"


def a_hole_in_a_macro(layout, rnd):
    """One piece of Metal1 less. Much of the metal is drawn twice, so it has to be a piece that leaves a hole."""
    name = rnd.choice(sorted(c.name for c in layout.each_cell() if c.name.startswith("RM_") and c.name.endswith("_bist")))
    layer = layout.layer(*METAL1)
    metal = lambda: kdb.Region(layout.cell(name).begin_shapes_rec(layer)).merged()      # noqa: E731
    before = metal()
    inner = sorted((c for c in map(layout.cell, layout.cell(name).called_cells()) if c.shapes(layer).size()), key=lambda c: c.name)
    while True:
        cell = rnd.choice(inner)
        shape = rnd.choice(list(cell.shapes(layer).each()))
        box = shape.bbox().to_dtype(layout.dbu)
        shape.delete()
        if not (before ^ metal()).is_empty():
            return f"a piece of Metal1 inside {name} is gone, {box} um in its cell {cell.name}"


def no_supply_for_the_bits(layout, rnd):
    """The power wires over the pins VDDARRAY! of all memory macros are gone."""
    top, layer, gaps = layout.top_cell(), layout.layer(*METAL4), kdb.Region()
    for inst in top.each_inst():
        for s in inst.cell.shapes(layout.layer(*METAL4_LABELS)).each() if inst.cell.name.startswith("RM_") else ():
            if s.is_text() and s.text.string == "VDDARRAY!":
                x, box = (inst.trans * kdb.Point(s.text.x, s.text.y)).x, inst.bbox()
                gaps.insert(kdb.Box(x - 1600, box.bottom - 1000, x + 1600, box.top + 1000))
    metal = kdb.Region(top.shapes(layer))
    wide = kdb.Region([p for p in metal.merged().each() if min(p.bbox().width(), p.bbox().height()) >= 1000])     # no signal
    cut = (wide & gaps).merged()
    for s in [s for s in top.shapes(layer).each() if not s.is_text()]:
        s.delete()
    top.shapes(layer).insert(metal - cut)
    return f"{cut.count()} pieces of Metal4 over the pins VDDARRAY! of the macros are gone"


def crossed_labels_in_a_macro(layout, rnd):
    name = rnd.choice(sorted(c.name for c in layout.each_cell() if c.name.startswith("RM_") and c.name.endswith("_bist")))
    found = {s.text.string: s for s in layout.cell(name).shapes(layout.layer(*METAL2_LABELS)).each() if s.is_text()}
    a, b = found["A_ADDR<0>"], found["A_ADDR<1>"]
    a.text_string, b.text_string = "A_ADDR<1>", "A_ADDR<0>"
    return f"the labels A_ADDR<0> and A_ADDR<1> inside {name} have changed places"


FAULTS = {"via": a_missing_via, "short": a_short, "transistor": a_missing_transistor, "labels": swapped_labels,
          "supply": no_supply_for_the_bits, "macro": a_hole_in_a_macro, "macro_labels": crossed_labels_in_a_macro}


def plant(fault, path, out, seed="1"):
    layout = read(path)
    said = FAULTS[fault](layout, random.Random(f"{seed} {fault}"))
    layout.write(out)
    return said


if __name__ == "__main__":
    print(json.dumps({"shapes": shapes, "macros": macros, "cells": cells, "compare": compare, "plant": plant}[sys.argv[1]](*sys.argv[2:])))

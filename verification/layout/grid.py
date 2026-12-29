"""The OpenROAD half of power.py. Written by Claude; see README.md in this folder.

Run by power.py inside the LibreLane image, as
    openroad -exit -no_splash -python grid.py
with the environment naming the step and the files:

    LAYOUT_STEP=list    write the macros of the layout with the rectangles that their
                        views block, on the layers that carry the power grid
    LAYOUT_STEP=check   ask OpenROAD whether every shape of each power net is connected;
                        with LAYOUT_OPEN set, first open the blocked rectangles listed
                        in that file (strips.py found no metal of the macro in them)
"""
import json
import os

import odb
from openroad import Design, Tech

step = os.environ["LAYOUT_STEP"]
tech = Tech()                           # kept in a name: OpenROAD crashes if it is collected
design = Design(tech)
design.evalTclString(f"read_db {os.environ['LAYOUT_DB']}")
block = design.getBlock()
db = block.getDb() if hasattr(block, "getDb") else block.getDataBase()
power = [n for n in block.getNets() if n.getSigType() in ("POWER", "GROUND") and n.isSpecial()]


def is_macro(master):
    return master.getType().startswith("BLOCK")


def grid_layers():
    """The layers on which the power nets have wires."""
    names = set()
    for net in power:
        for wire in net.getSWires():
            for box in wire.getWires():
                if not box.isVia():
                    names.add(box.getTechLayer().getName())
    return sorted(names)


def macros():
    return sorted({i.getMaster().getName(): i.getMaster() for i in block.getInsts() if is_macro(i.getMaster())}.items())


def blocked(master, layers):
    return [(b.getTechLayer().getName(), b.xMin(), b.yMin(), b.xMax(), b.yMax())
            for b in master.getObstructions() if b.getTechLayer().getName() in layers]


def opened_copy(master, lib, drop):
    """The same macro view without the rectangles in drop. Only this session sees it."""
    new = odb.dbMaster_create(lib, master.getName() + "_opened")
    new.setType(master.getType())
    new.setWidth(master.getWidth())
    new.setHeight(master.getHeight())
    new.setOrigin(*master.getOrigin())
    if master.getSymmetryX():
        new.setSymmetryX()
    if master.getSymmetryY():
        new.setSymmetryY()
    for term in master.getMTerms():
        t = odb.dbMTerm_create(new, term.getName(), term.getIoType(), term.getSigType())
        for pin in term.getMPins():
            p = odb.dbMPin_create(t)
            for b in pin.getGeometry():
                odb.dbBox_create(p, b.getTechLayer(), b.xMin(), b.yMin(), b.xMax(), b.yMax())
    left_out = 0
    for b in master.getObstructions():
        r = (b.getTechLayer().getName(), b.xMin(), b.yMin(), b.xMax(), b.yMax())
        if r in drop:
            left_out += 1
        else:
            odb.dbBox_create(new, b.getTechLayer(), *r[1:])
    new.setFrozen()
    if master.staCell() is not None:
        new.staSetCell(master.staCell())
    assert left_out == len(drop), (master.getName(), left_out, len(drop))
    return new


def stripes(net):
    """(special wire, box) for each piece of wire of the net on the highest layer of the grid."""
    top = grid_layers()[-1]
    return [(w, b) for w in net.getSWires() for b in w.getWires()
            if not b.isVia() and b.getTechLayer().getName() == top]


def supply_pins():
    """For each supply pin of each macro: how many of its shapes a wire of its own net touches
    on the same layer, how many a wire of another power net touches, and how many it has.

    OpenROAD's check does not do this: with every supply wire over a macro taken away it still
    said that all shapes are connected (faults.py, fault "macro").
    """
    wires = {}
    for net in power:
        for wire in net.getSWires():
            for b in wire.getWires():
                if not b.isVia():
                    wires.setdefault((net.getName(), b.getTechLayer().getName()), []).append(
                        (b.xMin(), b.yMin(), b.xMax(), b.yMax()))
    rows = []
    for inst in block.getInsts():
        if not is_macro(inst.getMaster()):
            continue
        move = inst.getTransform()
        for iterm in inst.getITerms():
            if iterm.getSigType() not in ("POWER", "GROUND"):
                continue
            net = iterm.getNet().getName() if iterm.getNet() else None
            own = other = shapes = 0
            for pin in iterm.getMTerm().getMPins():
                for b in pin.getGeometry():
                    p, q = odb.Point(b.xMin(), b.yMin()), odb.Point(b.xMax(), b.yMax())
                    move.apply(p)
                    move.apply(q)
                    x0, x1, y0, y1 = min(p.x(), q.x()), max(p.x(), q.x()), min(p.y(), q.y()), max(p.y(), q.y())
                    layer = b.getTechLayer().getName()

                    def touched(name):
                        return any(a < x1 and x0 < c and e < y1 and y0 < f for a, e, c, f in wires.get((name, layer), []))
                    shapes += 1
                    own += net is not None and touched(net)
                    other += any(touched(n.getName()) for n in power if n.getName() != net)
            rows.append({"instance": inst.getName(), "macro": inst.getMaster().getName().removesuffix("_opened"),
                         "pin": iterm.getMTerm().getName(), "net": net, "own": own, "other": other, "shapes": shapes})
    return rows


def touches(a, b):
    return a.xMin() < b.xMax() and b.xMin() < a.xMax() and a.yMin() < b.yMax() and b.yMin() < a.yMax()


def fault_rail():
    """The longest standard-cell rail of the first power net loses every via, so nothing feeds its cells."""
    net = power[0]
    lowest = grid_layers()[0]
    rails = [(w, b) for w in net.getSWires() for b in w.getWires() if not b.isVia() and b.getTechLayer().getName() == lowest]
    wire, rail = max(rails, key=lambda r: r[1].xMax() - r[1].xMin())
    gone = 0
    for b in list(wire.getWires()):
        if b.isVia() and touches(b, rail):
            odb.dbSBox_destroy(b)
            gone += 1
    if not gone:
        raise SystemExit("the rail has no via to take away")
    um = block.getDbUnitsPerMicron()
    return f"the rail of {net.getName()} at y = {rail.yMin() / um:.2f} um lost its {gone} vias"


def fault_macro():
    """Every wire and via of the first power net over one macro is taken away, so the macro has no supply."""
    net = power[0]
    inst = next(i for i in block.getInsts() if is_macro(i.getMaster()))
    box = inst.getBBox()
    gone = 0
    for wire in net.getSWires():
        for b in list(wire.getWires()):
            if touches(b, box):
                odb.dbSBox_destroy(b)
                gone += 1
    if not gone:
        raise SystemExit("found no wire over the macro")
    return f"{gone} wires and vias of {net.getName()} over {inst.getName()} taken away"


def fault_crossed():
    """A piece of wire of the second power net is laid across a supply pin of the first net on a macro."""
    net, wrong = power[0], power[1]
    um = block.getDbUnitsPerMicron()
    for inst in block.getInsts():
        if not is_macro(inst.getMaster()):
            continue
        for iterm in inst.getITerms():
            if iterm.getNet() is None or iterm.getNet().getName() != net.getName():
                continue
            b = next(g for pin in iterm.getMTerm().getMPins() for g in pin.getGeometry())
            p, q = odb.Point(b.xMin(), b.yMin()), odb.Point(b.xMax(), b.yMax())
            move = inst.getTransform()
            move.apply(p)
            move.apply(q)
            x, y = min(p.x(), q.x()), (p.y() + q.y()) // 2
            odb.dbSBox_create(wrong.getSWires()[0], b.getTechLayer(), x, y, x + um, y + um, "STRIPE")
            return (f"a piece of {wrong.getName()} of 1 by 1 um on pin {iterm.getMTerm().getName()} "
                    f"({net.getName()}) of {inst.getName()}")
    raise SystemExit("found no supply pin on a macro")


FAULTS = {"rail": fault_rail, "macro": fault_macro, "crossed": fault_crossed}

if step == "list":
    layers = grid_layers()
    json.dump({"dbu_per_micron": block.getDbUnitsPerMicron(), "grid_layers": layers,
               "nets": [n.getName() for n in power],
               "macros": {name: blocked(m, layers) for name, m in macros()},
               "instances": sum(1 for i in block.getInsts() if is_macro(i.getMaster())),
               "boxes": [(i.getName(), i.getBBox().xMin(), i.getBBox().yMin(), i.getBBox().xMax(), i.getBBox().yMax())
                         for i in block.getInsts() if is_macro(i.getMaster())]},
              open(os.environ["LAYOUT_OUT"], "w"))

elif step == "check":
    result = {"opened": {}, "nets": {}, "found": {}}
    if os.environ.get("LAYOUT_OPEN"):
        empty = json.load(open(os.environ["LAYOUT_OPEN"]))
        lib = odb.dbLib_create(db, "opened", db.getTech(), "/")
        copies = {}
        for inst in list(block.getInsts()):
            m = inst.getMaster()
            drop = {tuple(r) for r in empty.get(m.getName(), [])}
            if not is_macro(m) or not drop:
                continue
            if m.getName() not in copies:
                copies[m.getName()] = opened_copy(m, lib, drop)
                result["opened"][m.getName()] = len(drop)
            assert inst.swapMaster(copies[m.getName()]), inst.getName()
    if os.environ.get("LAYOUT_FAULT"):                  # a planted fault, for faults.py
        result["fault"] = FAULTS[os.environ["LAYOUT_FAULT"]]()
    for net in power:
        report = f"{os.environ['LAYOUT_OUT']}.{net.getName()}.rpt"
        # check_power_grid ends with an error (PSM-0069) when a shape is not connected or is
        # shorted; evalTclString does not pass that on, so Tcl's catch tells the outcome
        failed = design.evalTclString(f"catch {{check_power_grid -net {net.getName()} -error_file {report}}}")
        if failed not in ("0", "1"):
            raise SystemExit(f"cannot read the outcome of check_power_grid: {failed!r}")
        result["nets"][net.getName()] = failed == "0"
        found = open(report).read().count("violation type") if os.path.exists(report) else 0
        result["found"][net.getName()] = found
        if failed == "0" and found:
            raise SystemExit(f"{net.getName()}: the check passed, but its report has {found} entries")
    result["pins"] = supply_pins()
    json.dump(result, open(os.environ["LAYOUT_OUT"], "w"))

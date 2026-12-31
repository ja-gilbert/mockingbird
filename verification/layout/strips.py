"""The KLayout half of power.py. Written by Claude; see README.md in this folder.

    python3 strips.py LIST.json LAYOUT.gds OUT.json

LIST.json is what grid.py wrote in its step "list": for each macro of the layout, the
rectangles that its view blocks on the layers of the power grid. For each rectangle
this script looks into the macro's own cell in the final GDS and measures the metal
of that layer inside the rectangle. OUT.json gets the rectangles with none. Those are
the ones that power.py opens: where the macro has no metal, a power stripe that runs
over the macro stays one piece of metal, whatever the view says.
"""
import json
import sys

import klayout.db as kdb

# Stream numbers of the drawing layers, libs.tech/klayout/tech/sg13cmos5l.map in the process kit.
STREAM = {"Metal1": (8, 0), "Metal2": (10, 0), "Metal3": (30, 0), "Metal4": (50, 0), "TopMetal1": (126, 0)}

listed, gds, out = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
layout = kdb.Layout()
layout.read(gds)
per_dbu = 1 / (listed["dbu_per_micron"] * layout.dbu)       # database units of the GDS in one of OpenROAD's
empty, seen = {}, {}
for name, rects in listed["macros"].items():
    cell = layout.cell(name)
    if cell is None:
        sys.exit(f"the GDS has no cell {name}")
    metal = {}
    empty[name] = []
    for layer, x0, y0, x1, y1 in rects:
        if layer not in STREAM:
            sys.exit(f"no stream number known for layer {layer}")
        if layer not in metal:
            index = layout.find_layer(*STREAM[layer])
            metal[layer] = kdb.Region(cell.begin_shapes_rec(index)).merged() if index is not None else kdb.Region()
        box = kdb.Region(kdb.Box(round(x0 * per_dbu), round(y0 * per_dbu), round(x1 * per_dbu), round(y1 * per_dbu)))
        if (box & metal[layer]).is_empty():
            empty[name].append([layer, x0, y0, x1, y1])
    seen[name] = {layer: region.count() for layer, region in metal.items()}
    if any(count == 0 for count in seen[name].values()):       # a cell without any metal: the wrong layer numbers
        sys.exit(f"{name} has no shapes at all on {[l for l, c in seen[name].items() if c == 0]} in the GDS")
json.dump(empty, open(out, "w"))
for name, rects in listed["macros"].items():
    print(f"{name}: {len(rects)} blocked rectangles on {listed['grid_layers']}, {len(empty[name])} of them without metal in the GDS")

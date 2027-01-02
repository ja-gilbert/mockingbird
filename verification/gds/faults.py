#!/usr/bin/env python3
"""Does read_gds.py notice a fault in the GDS? Written by Claude (docs/ai-use.md); see README.md in this folder.

    python verification/gds/faults.py --run RUN           # or --folder FOLDER, and --src, as for read_gds.py
    python verification/gds/faults.py --run RUN --only via,short --seed 2

Each fault is made in a copy of the GDS and the steps 2 to 6 are asked again. The run's files stay as they are.
Every fault has to be noticed by the steps that are named here for it, and not only by step 2, which has an unharmed
second file to compare with. About five minutes a fault.
"""
import collections
import sys
import tempfile
from pathlib import Path

import read_gds

FAULTS = {
    "via": ("circuit", "proof"),
    "short": ("circuit", "proof"),
    "transistor": ("circuit",),     # inside a cell: the proof takes a cell for what its name says
    "labels": ("circuit", "proof"),
    "supply": ("circuit",),         # the proof takes every cell as powered
    "macro": ("macros",),           # the circuit of the macros is not compared, only their shapes and labels
    "macro_labels": ("macros",),
}


def noticed(check, fault, seed):
    """-> what was planted, {step: what it says, or None}"""
    gds = f"{fault}.gds"
    said = check.klayout("plant", fault, "chip.gds", gds, seed)
    netlist, kinds = check.cells, collections.Counter(kind for kind, _ in check.cells.values())
    found = {"shapes": check.klayout("shapes", gds, "magic.gds")["magic.gds"]["differ"],
             "macros": check.macros(gds),
             "cells": check.count(gds, kinds)}
    if not fault.startswith("macro"):       # IHP's rules take minutes, and step 5 leaves the inside of a macro out
        if fault == "supply":               # OpenROAD does not name a pin that hangs on nothing, so the netlist is silent
            check.cells = {name: (kind, {p: n for p, n in pins.items() if p != "VDDARRAY!"}) for name, (kind, pins) in netlist.items()}
        result = check.circuit(gds, fault)
        check.cells = netlist
        reason = check.proof(result, fault, lambda line: None)
        # Yosys gives its reason after a list of warnings
        found |= {"circuit": result["differ"], "proof": [reason[max(reason.rfind("Warning: "), 0):]] if reason else []}
    return said, {step: differ[0] if differ else None for step, differ in found.items()}


def main():
    ap = read_gds.arguments(__doc__)
    ap.add_argument("--only", default=",".join(FAULTS), help="some of the faults, with commas between")
    ap.add_argument("--seed", default="1", help="another seed plants them in another place")
    a = ap.parse_args()
    missed, chosen = [], a.only.split(",")
    with tempfile.TemporaryDirectory(prefix="read_gds-", ignore_cleanup_errors=True) as tmp:
        work = (a.keep or Path(tmp)).resolve()
        work.mkdir(parents=True, exist_ok=True)
        work.chmod(0o777)
        check = read_gds.start(a, work)
        wrong = check.files()       # the unharmed files, which also puts them in place
        if wrong:
            sys.exit("the unharmed files fail, so the faults below say nothing")
        for fault in chosen:
            said, found = noticed(check, fault, a.seed)
            print(f"{fault}: {said}")
            for step, what in found.items():
                print(f"    {step:8} {'notices it: ' + ' '.join(what.split())[:170] if what else 'does not see it'}")
            gone = [step for step in FAULTS[fault] if not found[step]]
            if gone:
                print(f"    MISSED by {', '.join(gone)}")
                missed.append(fault)
            sys.stdout.flush()
    print(f"{len(chosen) - len(missed)} of {len(chosen)} faults noticed")
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()

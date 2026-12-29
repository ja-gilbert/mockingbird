#!/usr/bin/env python3
"""Does power.py notice a power grid that is broken? Two planted faults.

Written by Claude; see README.md in this folder.

    python verification/layout/faults.py --run RUN           # or --folder FOLDER, as for power.py

Each fault is made in OpenROAD's memory only, after the rectangles without metal are opened,
so the file of the layout is never changed. A fault counts as noticed when the check, which
passes without it, says that a power net is not connected.
"""
import argparse
import pathlib
import sys
import tempfile

import power

FAULTS = {
    "rail": "the longest standard-cell rail of one power net loses all its vias",
    "macro": "every wire and via of one power net over one macro is taken away",
    "crossed": "a piece of wire of the other power net lies across a supply pin of a macro",
}

# Tried and NOT noticed by anything here, so the README says so: a piece of wire that touches
# nothing at all (it carries no current and feeds nothing).


NEEDS_MACRO = ("macro", "crossed")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", help="a run of gds.yaml, the last number in its address")
    source.add_argument("--folder", type=pathlib.Path, help="the artifact GDS_logs unpacked, or runs/wokwi of a local run")
    parser.add_argument("--image")
    args = parser.parse_args()
    missed, tried = [], 0
    with tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()) as tmp:
        tmp = pathlib.Path(tmp)
        tmp.chmod(0o777)
        folder = args.folder
        if args.run:
            folder = tmp / "run"
            folder.mkdir()
            power.fetch(args.run, folder)
        macros = None
        for name in (None, *FAULTS):
            if name in NEEDS_MACRO and not macros:
                print(f"{name}: left out, this layout has no macro")
                continue
            work = tmp / f"work-{name}"
            work.mkdir()
            work.chmod(0o777)
            _, opened, facts = power.check(folder.resolve(), work, args.image, fault=name, quiet=True)
            grid, pins = all(opened.values()), power.pins_good(facts["pins"])
            good = grid and pins
            if name is None:
                macros = facts["macros"]
                print(f"nothing planted: {'passes' if good else 'FAILS, so the faults below say nothing'}")
                if not good:
                    sys.exit(1)
                continue
            tried += 1
            by = [w for w, ok in (("OpenROAD's check of the grid", grid), ("the count of the macros' supply pins", pins)) if not ok]
            print(f"{name}: {FAULTS[name]}\n    planted: {facts['fault']}\n    "
                  f"{'noticed by ' + ' and by '.join(by) if by else 'NOT NOTICED'}")
            if good:
                missed.append(name)
    print(f"{tried - len(missed)} of {tried} planted faults noticed")
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Does prove.py notice a fault in a netlist? Written by Claude (docs/ai-use.md).

    python verification/netlist/faults.py --submission FOLDER            52 faults, about 35 s each on one core
    python verification/netlist/faults.py --submission FOLDER --count 100 --seed 2 --jobs 4

Each fault is one random edit to a copy of the netlist, of the kinds listed in
KINDS, and the proof has to fail. If it passes, the edit changed nothing that
the chip does, for example in a gate that is there twice, or the proof has a
hole: look at the edit. src/ stays as it is.
"""
import argparse
import json
import random
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import prove

CELL = re.compile(r"^ *(sg13cmos5l_)(\w+) (\\\S+ |\w+) \((.*?)\);", re.M | re.S)
PIN = re.compile(r"\.(\w+)\((\\\S+ |[^()\s]+)\)")
OUT = {"X", "Y", "Q", "L_HI"}
# cells with the same pins and another function
OTHER = {"nand2_1": "nor2_1", "and2_1": "or2_1", "nand3_1": "nor3_1", "nand4_1": "nor4_1", "xor2_1": "xnor2_1", "a21oi_1": "o21ai_1",
         "and3_1": "or3_1"}
OTHER |= {b: a for a, b in OTHER.items()}


class Netlist:
    def __init__(self, text):
        self.text = text
        self.cells = [(m, m[2], dict(PIN.findall(m[4]))) for m in CELL.finditer(text)
                      if not re.match("fill|decap|antenna", m[2])]
        self.nets = [net for _, kind, pins in self.cells for p, net in pins.items() if p in OUT and not kind.startswith("tiehi")]
        self.reads = {}         # {net: the cells that have it at an input}, without the flip-flops
        for c in self.cells:
            for p, net in c[2].items():
                if p not in OUT and not c[1].startswith("dfrbpq"):
                    self.reads.setdefault(net, []).append(c)

    def behind(self, cell):
        """The nets that depend on a cell without a flip-flop between. A net from here would make a loop."""
        nets, todo = set(), [net for p, net in cell[2].items() if p in OUT]
        while todo:
            net = todo.pop()
            if net not in nets:
                nets.add(net)
                todo += [n for _, _, pins in self.reads.get(net, ()) for p, n in pins.items() if p in OUT]
        return nets

    def edit(self, changes):
        """changes: [(cell, the text of its new version)]"""
        out, at = [], 0
        for cell, new in sorted(changes, key=lambda c: c[0].start()):
            out += [self.text[at:cell.start()], new]
            at = cell.end()
        return "".join(out) + self.text[at:]


def connect(cell, **pins):
    """The text of a cell with some of its pins on other nets."""
    return PIN.sub(lambda m: f".{m[1]}({pins.get(m[1], m[2])})", cell[0])


def another_cell(n, r):
    cell, kind, _ = r.choice([c for c in n.cells if c[1] in OTHER])
    return [(cell, cell[0].replace(cell[2], OTHER[kind], 1))], f"{cell[3].strip()}: {kind} becomes {OTHER[kind]}"


def another_net(n, r):
    cell, kind, pins = chosen = r.choice([c for c in n.cells if not c[1].startswith(("tiehi", "dfrbpq"))])
    pin, loop = r.choice(sorted(set(pins) - OUT)), n.behind(chosen)
    net = r.choice([x for x in n.nets if x not in loop])
    return [(cell, connect(cell, **{pin: net}))], f"{cell[3].strip()} ({kind}): input {pin} on net {net.strip()}"


def swapped_inputs(n, r):
    cell, kind, pins = r.choice([c for c in n.cells if c[1].startswith("mux")])
    a, b = r.sample([p for p in sorted(pins) if p[0] == "A"], 2)
    return [(cell, connect(cell, **{a: pins[b], b: pins[a]}))], f"{cell[3].strip()} ({kind}): inputs {a} and {b} swapped"


def swapped_flip_flops(n, r):
    (a, _, x), (b, _, y) = r.sample([c for c in n.cells if c[1].startswith("dfrbpq")], 2)
    return [(a, connect(a, D=y["D"])), (b, connect(b, D=x["D"]))], f"{x['Q'].strip()} and {y['Q'].strip()} take each other's value"


def another_clock(n, r):
    cell, _, pins = r.choice([c for c in n.cells if c[1].startswith("dfrbpq")])
    net = r.choice(n.nets)
    return [(cell, connect(cell, CLK=net))], f"{pins['Q'].strip()} is clocked by net {net.strip()}"


def a_reset(n, r):
    cell, _, pins = r.choice([c for c in n.cells if c[1].startswith("dfrbpq")])
    net = r.choice(n.nets)
    return [(cell, connect(cell, RESET_B=net))], f"{pins['Q'].strip()} is cleared by net {net.strip()}"


def driver(n, r):
    """A cell without a flip-flop, its output pin and the net on it."""
    cell, kind, pins = r.choice([c for c in n.cells if not c[1].startswith(("tiehi", "dfrbpq"))])
    out = next(p for p in pins if p in OUT)
    return cell, out, pins[out], f"{cell[3].strip()} ({kind})"


def a_floating_input(n, r):
    """For one level at that input, the new gate changes nothing."""
    (cell, out, net, name), gate = driver(n, r), r.choice(("and2_1", "or2_1", "xor2_1"))
    new = f"\n  sg13cmos5l_{gate} planted_ (.A(planted_net), .B(floating_net), .X({net}));"
    return [(cell, connect(cell, **{out: "planted_net"}) + new)], f"behind {name}: a new {gate} with input B connected to nothing"


def a_second_driver(n, r):
    (cell, _, net, name), (other, out, _, second) = driver(n, r), driver(n, r)
    new = connect(other, **{out: net}).replace(other[3], "planted_ ", 1)
    return [(cell, f"{cell[0]}\n{new}")], f"a copy of {second} drives the output of {name} too"


def a_missing_cell(n, r):
    cell, _, net, name = driver(n, r)
    return [(cell, "")], f"{name} is gone: net {net.strip()} has no driver"


KINDS = (another_cell, another_net, another_cell, another_net, swapped_inputs, swapped_flip_flops, another_cell, another_net,
         another_clock, a_reset, a_floating_input, a_second_driver, a_missing_cell)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--submission", type=Path, required=True, help="folder with the unpacked artifact tt_submission")
    ap.add_argument("--src", type=Path, default=prove.REPO / "src")
    ap.add_argument("--count", type=int, default=52)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    file = next(a.submission.rglob(f"tt_submission/{prove.TOP}.v"))
    pdk = json.loads((file.parent / "pdk.json").read_text())["PDK_VERSION"]
    n = Netlist(file.read_text())
    with tempfile.TemporaryDirectory(prefix="netlist-faults-") as tmp, ThreadPoolExecutor(a.jobs) as pool:
        rtl = prove.rtl_graph(a.src, Path(tmp))

        def run(k):
            t, folder = time.time(), Path(tmp) / str(k)
            folder.mkdir()
            changes, what = KINDS[k % len(KINDS)](n, random.Random(f"{a.seed} {k}"))
            (folder / "netlist.v").write_text(n.edit(changes))
            try:
                prove.prove(rtl, prove.netlist_graph(folder / "netlist.v", pdk, folder), folder, say=lambda line: None)
                said = None
            except prove.NotProven as reason:
                said = str(reason)
            for f in folder.iterdir():
                f.unlink()
            return k, what, said, time.time() - t
        noticed = 0
        for k, what, said, secs in pool.map(run, range(a.count)):
            noticed += said is not None
            print(f"{k:3d} {'noticed' if said else 'PASSES '} {secs:4.0f} s  {what}  | {' '.join((said or '').split())[:110]}", flush=True)
    print(f"{noticed} of {a.count} faults noticed")
    return 0 if noticed == a.count else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Does prove.py notice a fault in a netlist? Written by Claude (docs/ai-use.md).

    python verification/netlist/faults.py --submission FOLDER            four rounds of all kinds, half a minute each on one core
    python verification/netlist/faults.py --submission FOLDER --count 100 --seed 2 --jobs 4

Each fault is one random edit to a copy of the netlist, of the kinds listed in
KINDS, in MACRO_KINDS if the chip has macros, and in RECODED_KINDS if the
netlist keeps a register of src/ in another code. The proof has to fail. If it
passes, the edit changed nothing that the chip does, for example in a gate that
is there twice, or the proof has a hole: look at the edit. src/ stays as it is.

Two things come first. The netlist as it is has to be proven, or a proof that
fails would say nothing about a fault. And for a register in another code the
proof is given wrong codes, each of which has to fail on the good netlist.
"""
import argparse
import copy
import itertools
import json
import random
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import prove

CELL = re.compile(r"^ *(sg13cmos5l_)(\w+) (\\\S+ |\w+) \((.*?)\);", re.M | re.S)
PIN = re.compile(r"\.(\w+)\((\\\S+ |[^()\s]+)\)")
OUT = {"X", "Y", "Q", "L_HI", "L_LO"}
# an instance of a macro: any cell that is not one of the library's
MACRO = re.compile(r"^ *(?!sg13cmos5l_)(\w+) (\\\S+ |\w+) \((\s*\..*?)\);", re.M | re.S)
BUS = re.compile(r"\.(\w+)\((\{.*?\}|[^(){}]*)\)", re.S)
# cells with the same pins and another function
OTHER = {"nand2_1": "nor2_1", "and2_1": "or2_1", "nand3_1": "nor3_1", "nand4_1": "nor4_1", "xor2_1": "xnor2_1", "a21oi_1": "o21ai_1",
         "and3_1": "or3_1"}
OTHER |= {b: a for a, b in OTHER.items()}


class Macro:
    """One instance of a black box. pins: {pin: its nets, the highest bit first}. outputs: the names of its output pins."""

    def __init__(self, m, outputs):
        self.m, self.kind, self.name = m, m[1], m[2].strip()
        self.pins = {p: [x.strip() for x in nets.strip("{}").split(",")] for p, nets in BUS.findall(m[3])}
        self.outs = sorted(set(self.pins) & outputs)
        self.ins = sorted(set(self.pins) - outputs)

    def connect(self, **pins):
        """The text of the instance with some of its pins on other nets."""
        def pin(m):
            nets = [x + " " if x.startswith("\\") else x for x in pins.get(m[1], self.pins[m[1]])]
            return f".{m[1]}({nets[0] if len(nets) == 1 else '{' + ', '.join(nets) + '}'})"
        a, b = self.m.start(3) - self.m.start(), self.m.end(3) - self.m.start()
        return self.m[0][:a] + BUS.sub(pin, self.m[3]) + self.m[0][b:]


class Netlist:
    def __init__(self, text, outputs=frozenset()):
        """outputs: the names of the output pins of the macros."""
        self.text = text
        self.cells = [(m, m[2], dict(PIN.findall(m[4]))) for m in CELL.finditer(text)
                      if not re.match("fill|decap|antenna", m[2])]
        self.macros = [Macro(m, outputs) for m in MACRO.finditer(text)]
        self.recoded = []       # for each register in another code: its flip-flops
        self.nets = [net for _, kind, pins in self.cells for p, net in pins.items() if p in OUT and not kind.startswith("tie")]
        self.nets += [net + " " if net.startswith("\\") else net for m in self.macros for p in m.outs for net in m.pins[p]]
        self.driver = {net.strip(): c for c in self.cells for p, net in c[2].items() if p in OUT}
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

    def fixed(self, net):
        """Is this net a constant, also through buffers?"""
        cell = self.driver.get(net.strip())
        while cell and re.match("buf|dlygate|clkbuf", cell[1]):
            cell = self.driver.get(cell[2]["A"].strip())
        return bool(cell) and cell[1].startswith("tie")

    def edit(self, changes):
        """changes: [(cell, the text of its new version)]"""
        out, at = [], 0
        for cell, new in sorted(((getattr(c, "m", c), new) for c, new in changes), key=lambda c: c[0].start()):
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
    cell, kind, pins = chosen = r.choice([c for c in n.cells if not c[1].startswith(("tie", "dfrbpq"))])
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
    cell, kind, pins = r.choice([c for c in n.cells if not c[1].startswith(("tie", "dfrbpq"))])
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


def bit(nets, k):
    """The name of bit k of a pin, bit 0 last."""
    return f"[{len(nets) - 1 - k}]" if len(nets) > 1 else ""


def macro_input(n, r):
    m = r.choice(n.macros)
    pin = r.choice(m.ins)
    nets, k = list(m.pins[pin]), r.randrange(len(m.pins[pin]))
    net = r.choice([x.strip() for x in n.nets if x.strip() != nets[k]])
    what = f"{m.name}: input {pin}{bit(nets, k)} on net {net}"
    nets[k] = net
    return [(m, m.connect(**{pin: nets}))], what


def macro_bits_swapped(n, r):
    """Two bits of the address or of the data that goes in. Not of a pin with the same constant on every bit."""
    m = r.choice(n.macros)
    pin = r.choice([p for p in m.ins if len(m.pins[p]) > 1 and not any(n.fixed(x) for x in m.pins[p])])
    nets = list(m.pins[pin])
    a, b = r.sample(range(len(nets)), 2)
    what = f"{m.name}: inputs {pin}{bit(nets, a)} and {pin}{bit(nets, b)} swapped"
    nets[a], nets[b] = nets[b], nets[a]
    return [(m, m.connect(**{pin: nets}))], what


def macro_outputs_swapped(n, r):
    """Two bits that one macro puts out, or the same bit of two macros."""
    m = r.choice(n.macros)
    pin = r.choice(m.outs)
    nets, a = list(m.pins[pin]), r.randrange(len(m.pins[pin]))
    others = [o for o in n.macros if o is not m and o.kind == m.kind]
    if others and r.random() < 0.5:
        o = r.choice(others)
        theirs = list(o.pins[pin])
        what = f"{m.name} and {o.name}: outputs {pin}{bit(nets, a)} swapped"
        nets[a], theirs[a] = theirs[a], nets[a]
        return [(m, m.connect(**{pin: nets})), (o, o.connect(**{pin: theirs}))], what
    b = r.choice([k for k in range(len(nets)) if k != a])
    what = f"{m.name}: outputs {pin}{bit(nets, a)} and {pin}{bit(nets, b)} swapped"
    nets[a], nets[b] = nets[b], nets[a]
    return [(m, m.connect(**{pin: nets}))], what


def macro_clock(n, r):
    m = r.choice(n.macros)
    pin = r.choice([p for p in m.ins if p.endswith("CLK")])
    net = r.choice([x.strip() for x in n.nets if x.strip() != m.pins[pin][0]])
    return [(m, m.connect(**{pin: [net]}))], f"{m.name}: clock pin {pin} on net {net}"


def states(n, r, many):
    """Some flip-flops of one register in another code."""
    return r.sample(r.choice(n.recoded), many)


def states_swapped(n, r):
    """The chip goes to one state where src/ goes to the other, and back."""
    (a, _, x), (b, _, y) = states(n, r, 2)
    return [(a, connect(a, D=y["D"])), (b, connect(b, D=x["D"]))], f"{x['Q'].strip()} and {y['Q'].strip()}, two states of one register, swapped"


def state_read_as_another(n, r):
    """One gate takes one state for another."""
    (_, _, x), (_, _, y) = states(n, r, 2)
    cell, kind, pins = r.choice(n.reads[x["Q"]])
    pin = next(p for p, net in sorted(pins.items()) if net == x["Q"] and p not in OUT)
    return [(cell, connect(cell, **{pin: y["Q"]}))], f"{cell[3].strip()} ({kind}): reads state {y['Q'].strip()} for {x['Q'].strip()}"


def state_stuck(n, r):
    """The flip-flop of one state always takes the same value, or the gates behind it always read the same."""
    (cell, _, pins), = states(n, r, 1)
    level, (pin, tie) = r.choice((0, 1)), r.choice((("D", ""), ("Q", "\n  sg13cmos5l_{} planted_ (.{}({}));")))
    if pin == "D":
        return [(cell, connect(cell, D=f"1'b{level}"))], f"{pins['Q'].strip()}, a state, always takes {level}"
    tie = tie.format(*(("tielo", "L_LO"), ("tiehi", "L_HI"))[level], pins["Q"])
    return [(cell, connect(cell, Q="planted_net") + tie)], f"{pins['Q'].strip()}, a state, always reads {level}"


def two_states_at_once(n, r):
    """One state turns on the flip-flop of another too."""
    (cell, _, x), (_, _, y) = states(n, r, 2)
    new = f"\n  sg13cmos5l_or2_1 planted_ (.A({x['D']}), .B({y['D']}), .X(planted_net));"
    return [(cell, connect(cell, D="planted_net") + new)], f"{x['Q'].strip()} is 1 in the state of {y['Q'].strip()} too"


RECODED_KINDS = (states_swapped, state_read_as_another, state_stuck, two_states_at_once)
MACRO_KINDS = (macro_input, macro_bits_swapped, macro_outputs_swapped, macro_clock)
KINDS = (another_cell, another_net, another_cell, another_net, swapped_inputs, swapped_flip_flops, another_cell, another_net,
         another_clock, a_reset, a_floating_input, a_second_driver, a_missing_cell)


def wrong_codes(found):
    """Copies of what prove.recoded() and prove.follow() found, each with one mistake. -> [(codes, what)]"""
    out = []
    for c in found:
        bad = [({a: c.code[b], b: c.code[a]}, f"the codes of {a} and {b} swapped") for a, b in itertools.combinations(sorted(c.code), 2)]
        bad += [({s: code ^ 1 << i}, f"bit {i} of the code of {s} inverted") for s, code in sorted(c.code.items()) for i in range(len(c.flops))]
        for change, what in bad:
            wrong = copy.copy(c)
            wrong.code = c.code | change
            out.append(([wrong if x is c else x for x in found], f"{c.name}: {what}"))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--submission", type=Path, required=True, help="folder with the unpacked artifact tt_submission")
    ap.add_argument("--src", type=Path, default=prove.REPO / "src")
    ap.add_argument("--count", type=int, help="how many faults (default: four rounds of all kinds)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    file = next(a.submission.rglob(f"tt_submission/{prove.TOP}.v"))
    pdk = json.loads((file.parent / "pdk.json").read_text())["PDK_VERSION"]
    outputs = {pin for f in prove.black_boxes(a.src)[0]
               for pin in re.findall(r"\boutput\s+(?:wire\s+)?(?:\[[^\]]*\]\s*)?(\w+)", f.read_text())}
    n = Netlist(file.read_text(), outputs)
    with tempfile.TemporaryDirectory(prefix="netlist-faults-") as tmp, ThreadPoolExecutor(a.jobs) as pool:
        rtl = prove.rtl_graph(a.src, Path(tmp))

        def reason(name, text=None, codes=None):
            """Why a netlist is not proven, or None. text: the netlist, if it is not the good one."""
            folder = Path(tmp) / name
            folder.mkdir()
            try:
                if text:
                    (folder / "netlist.v").write_text(text)
                net = prove.netlist_graph(folder / "netlist.v", pdk, folder, a.src) if text else good
                prove.prove(rtl, net, folder, say=lambda line: None, codes=codes)
            except prove.NotProven as why:
                return " ".join(str(why).split())
            finally:
                shutil.rmtree(folder)

        good = prove.netlist_graph(file, pdk, Path(tmp), a.src)
        if why := reason("good"):
            sys.exit(f"the netlist as it is is NOT proven, so a fault in it cannot show anything. {why}")
        print("the netlist as it is is proven", flush=True)
        codes = prove.match(rtl, good)[0]
        flops = {pins["Q"].strip().lstrip("\\"): (cell, kind, pins) for cell, kind, pins in n.cells if kind.startswith("dfrbpq")}
        n.recoded = [[next(flops[x] for x in good.names[k] if x in flops) for k in c.flops] for c in codes]
        kinds = KINDS + (MACRO_KINDS if n.macros else ()) + (RECODED_KINDS if n.recoded else ())

        def fault(k):
            t = time.time()
            changes, what = kinds[k % len(kinds)](n, random.Random(f"{a.seed} {k}"))
            return what, reason(f"fault{k}", text=n.edit(changes)), time.time() - t

        def code(k):
            t = time.time()
            return wrong[k][1], reason(f"code{k}", codes=wrong[k][0]), time.time() - t
        wrong, all_noticed = wrong_codes(codes), True
        for name, job, count in (("wrong codes", code, len(wrong)), ("faults", fault, 4 * len(kinds) if a.count is None else a.count)):
            noticed = 0
            for k, (what, said, secs) in enumerate(pool.map(job, range(count))):
                noticed += said is not None
                print(f"{k:3d} {'noticed' if said else 'PASSES '} {secs:4.0f} s  {what}  | {(said or '')[:110]}", flush=True)
            if count:
                print(f"{noticed} of {count} {name} noticed", flush=True)
            all_noticed &= noticed == count
    return 0 if all_noticed else 1


if __name__ == "__main__":
    sys.exit(main())

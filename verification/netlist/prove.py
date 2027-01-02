#!/usr/bin/env python3
"""Proof that the netlist of a hardening run is src/ in gates.
Written by Claude (docs/ai-use.md). README.md beside this file explains it.

    python verification/netlist/prove.py --run 52049223986       # a run of gds.yaml, fetched with gh
    python verification/netlist/prove.py --submission FOLDER     # its artifact tt_submission, already unpacked

Needs yosys, which brings the solver ABC. Exit code 0 means that it is proven.

Both sides are flip-flops with logic between them. Yosys turns the logic of
each into AND gates and inverters. Each flip-flop of the netlist is paired
with a register of src/, by its name, and ABC proves two things:
  step   if every pair holds the same value, then all outputs are the same and
         every pair holds the same value after the next clock edge, for any
         values and any inputs.
  reset  one clock with rst_n low gives both sides of a pair the same value,
         whatever they held before. (Program memory and FIFO bytes have no
         reset. They are left out here: whatever a flip-flop of them holds is
         a value that its register can hold too.)
So from the first reset on the two do the same, at every clock and for ever.

Synthesis may keep a register in another code. Yosys does so with one that it
takes for a state machine: two bits with four states become four flip-flops, of
which one is 1. Such flip-flops have no register of their own in src/. Their
partner is a function of the register, for example "tx_eop holds 2", and the two
proofs are the same with that function in the place of a register. Which state
has which code is found by following both sides from their reset. It is a guess
like the names: a wrong one makes the proof fail, and none can make it pass
for a netlist that does something else than src/.

A macro, such as the memory of 256 words, is a black box on both sides: a
module that src/ only declares. It is taken out of both. What it puts out
becomes an input with the same name on both sides, and each of its input pins
becomes an output, so the step proves that the netlist puts the same value on
every pin of every macro as src/ does, the clock pin among them. In the reset
clock the two sides get outputs of their own from their macros.
"""
import argparse
import copy
import functools
import itertools
import json
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TOP = "tt_um_ja_gilbert_mockingbird"
PDK = "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{}/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/{}"
# The one kind of flip-flop. Yosys cannot read the table of its primitive, so its function is written out here.
FLIP_FLOP = "module {} (output reg Q, input CLK, D, RESET_B);\n" \
            "  always @(posedge CLK or negedge RESET_B) if (!RESET_B) Q <= 1'b0; else Q <= D;\nendmodule"
# `check` fails if a net has no driver, or two, and if gates make a loop.
NETLIST = """read_verilog {files}
hierarchy -check -top {top}
proc
flatten
{macros}check -assert
opt_expr
opt_dff
simplemap t:$dff
"""
RTL = """read_verilog {files}
hierarchy -check -top {top}
proc
flatten
opt_clean
{macros}memory_map
opt_clean
techmap
"""
# A black box of src/ leaves the design: its pins become pins of the chip, named instance.pin.
BLACK_BOX = re.compile(r"\(\*\s*blackbox\s*\*\)\s*module\s+(\w+)")
MACRO = "select -assert-min 1 t:{name}\nexpose -evert t:{name}\nselect -assert-none t:{name}\n"
# dfflegalize fails if a flip-flop still has a reset of its own, the select if one has another clock than the input clk.
# A bit that the RTL leaves undefined becomes an input of its own, so the proof is for any value of it.
GRAPH = """dfflegalize -cell $_DFF_P_ x
opt_clean
select -assert-none t:$_DFF_P_ w:clk %co1:+$_DFF_P_[C] %d
setundef -anyseq
opt_expr
aigmap
opt_clean
write_aiger -ascii -symbols {out}
"""


class NotProven(Exception):
    """With the reason."""


# ---- the files of a hardening run
def fetch(run, folder):
    """Download the artifact tt_submission of one run of gds.yaml and unpack it."""
    def gh(path, out=subprocess.PIPE):
        return subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/actions/{path}"], cwd=REPO, stdout=out, check=True).stdout
    number = next((a["id"] for a in json.loads(gh(f"runs/{run}/artifacts"))["artifacts"]
                   if a["name"] == "tt_submission" and not a["expired"]), None)
    if number is None:
        sys.exit(f"run {run} has no artifact tt_submission: is it a finished run of gds.yaml, less than 90 days old?")
    with open(folder / "tt_submission.zip", "w+b") as f:
        gh(f"artifacts/{number}/zip", f)
        zipfile.ZipFile(f).extractall(folder)
    return folder


def models(commit, folder):
    """The PDK's Verilog models of its cells and of the primitives in them, at the commit the chip was hardened with."""
    texts = []
    for name in ("sg13cmos5l_stdcell.v", "sg13cmos5l_udp.v"):
        file = folder / f"{commit[:12]}-{name}"
        if not file.exists():
            with urllib.request.urlopen(PDK.format(commit, name)) as page:
                file.write_bytes(page.read())
        texts.append(re.sub(r"//[^\n]*|\bspecify\b.*?\bendspecify\b", "", file.read_text(), flags=re.S))     # no delays
    return texts


def table(primitive):
    """A primitive that is a table of 0, 1, x and ?, as a module with the same function. x at an input is left out."""
    name, ports, rows = re.match(r"primitive\s+(\w+)\s*\((.*?)\).*?\btable\b(.*?)\bendtable", primitive, re.S).groups()
    out, *ins = [p.strip() for p in ports.split(",")]
    rows = [(left.split(), right.strip()) for left, right in (r.split(":") for r in rows.split(";") if r.strip())]
    for values in itertools.product("01", repeat=len(ins)):         # every input has one output, 0 or 1
        if len({y for row, y in rows if all(a in ("?", v) for a, v in zip(row, values))} & {"0", "1"}) != 1:
            raise SystemExit(f"{name}: the table has no single output for {values}")
    ones = [" & ".join(p if a == "1" else "~" + p for a, p in zip(row, ins) if a != "?")
            for row, y in rows if y == "1" and "x" not in row]
    return f"module {name} (output {out}, input {', '.join(ins)});\n  assign {out} = {' | '.join(f'({t})' for t in ones)};\nendmodule"


def cells(netlist, library, primitives):
    """The models of the cells that a netlist uses, in Verilog that Yosys reads."""
    module = {m[1]: m[0] for m in re.finditer(r"\bmodule\s+(\w+).*?\bendmodule", library, re.S)}
    primitive = {m[1]: m[0] for m in re.finditer(r"\bprimitive\s+(\w+).*?\bendprimitive", primitives, re.S)}
    out, needed = [], set()
    for name in sorted(set(re.findall(r"^\s*(sg13cmos5l_\w+)\s", netlist, re.M))):
        if re.fullmatch(r"sg13cmos5l_dfrbpq_\d", name):
            out.append(FLIP_FLOP.format(name))
        else:
            needed |= set(re.findall(r"\b(ihp_\w+)\s*\(", module[name]))
            out.append(re.sub(r"\b(ihp_\w+)\s*\(", r"\1 primitive_ (", module[name]))      # Yosys wants a name there
    return "\n".join(out + [table(primitive[p]) for p in sorted(needed)]) + "\n"


# ---- the logic of one side
class Graph:
    """AND gates and inverters, read from a file in ASCII AIGER. A literal is twice the number of an input, a
    register or a gate, plus 1 if inverted; 0 is the constant 0."""

    def __init__(self, path):
        with open(path) as f:
            top, i, r, o, a = map(int, next(f).split()[1:])
            line = lambda: tuple(map(int, next(f).split()))                             # noqa: E731
            ins, regs = [line()[0] for _ in range(i)], [line()[:2] for _ in range(r)]
            outs, self.gates = [line()[0] for _ in range(o)], [line() for _ in range(a)]
            names = {k: v for k, *v in (x.split() for x in itertools.takewhile(lambda x: x.strip() != "c", f))}
        self.unused = 2 * top + 2                                      # the first literal that nothing has yet
        self.undefined = [lit for k, lit in enumerate(ins) if f"i{k}" not in names]
        self.ins = {names[f"i{k}"][0]: lit for k, lit in enumerate(ins) if f"i{k}" in names}
        self.outs = {names[f"o{k}"][0]: lit for k, lit in enumerate(outs)}
        self.regs, self.next = [now for now, _ in regs], [after for _, after in regs]
        self.names = [names.get(f"l{k}", []) for k in range(r)]        # a register has all names of its signal

    def run(self, values, only=None):
        """values: {literal of an input or a register: an integer, one bit for each of many runs side by side}.
        -> the same for any literal. only: the gates to work out."""
        v = {0: 0, **values}
        get = lambda lit: v[lit] if lit % 2 == 0 else ~v[lit - 1]                       # noqa: E731
        for out, a, b in only or self.gates:
            v[out] = get(a) & get(b)
        return get

    def behind(self, *lits):
        """The gates that these signals depend on, in order."""
        gate, need, todo = {g[0]: g for g in self.gates}, set(), [lit & ~1 for lit in lits]
        while todo:
            g = gate.get(todo.pop())
            if g and g[0] not in need:
                need.add(g[0])
                todo += [g[1] & ~1, g[2] & ~1]
        return [gate[n] for n in sorted(need)]

    def write(self, path, inputs, values, results):
        """The logic as a file for ABC. values: {literal of an input or a register: the name of one of the inputs, or
        0}. results: [literal of an output of the file]."""
        w = lambda lit: f"n{lit >> 1}"                                                  # noqa: E731
        with open(path, "w") as f:
            print(".model m\n.inputs", *inputs, "\n.outputs", *(f"o{k}" for k in range(len(results))), "\n.names n0", file=f)
            for lit, name in values.items():
                print(f".names {w(lit)}" if name == 0 else f".names {name} {w(lit)}\n1 1", file=f)
            for out, a, b in self.gates:
                print(f".names {w(a)} {w(b)} {w(out)}\n{1 - a % 2}{1 - b % 2} 1", file=f)
            for k, lit in enumerate(results):
                print(f".names {w(lit)} o{k}\n{1 - lit % 2} 1", file=f)
            print(".end", file=f)


def black_boxes(src):
    """The files of src/ that declare a black box, and the names of these modules."""
    found = {f: BLACK_BOX.findall(f.read_text()) for f in sorted(src.resolve().glob("*.v"))}
    return [f for f, names in found.items() if names], [n for names in found.values() for n in names]


def graph(name, script, files, folder, boxes=()):
    """The logic of one side, by Yosys. boxes: the names of the modules that are black boxes."""
    commands, out = folder / f"{name}.ys", folder / f"{name}.aag"
    commands.write_text((script + GRAPH).format(files=" ".join(map(str, files)), top=TOP, out=out,
                                                macros="".join(MACRO.format(name=b) for b in boxes)))
    p = subprocess.run(["yosys", "-q", str(commands)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode:
        raise NotProven(f"yosys, {name}: {p.stdout.strip()[-600:] or f'stopped with {p.returncode}'}")
    return Graph(out)


def rtl_graph(src, folder):
    return graph("rtl", RTL, sorted(src.resolve().glob("*.v")), folder, black_boxes(src)[1])


def netlist_graph(netlist, commit, folder, src):
    """netlist: the file. commit: the PDK's. src: the folder with the RTL, for its declarations of black boxes."""
    (folder / "cells.v").write_text(cells(netlist.read_text(), *models(commit, folder)))
    declared, boxes = black_boxes(src)
    g = graph("netlist", NETLIST, [folder / "cells.v", *declared, netlist.resolve()], folder, boxes)
    if g.undefined:
        raise NotProven(f"{len(g.undefined)} signals of the netlist have no defined level")
    return g


# ---- registers that the netlist keeps in another code
@dataclass
class Recoded:
    """A register of src/ whose states have other numbers in the netlist."""
    name: str
    bits: list      # the numbers of its bits among the registers of src/, bit 0 first
    flops: list     # the numbers of its flip-flops in the netlist, bit 0 of the other code first
    code: dict      # {state in src/: what the flip-flops hold}

    def __str__(self):
        codes = ", ".join(f"{s:0{len(self.bits)}b} is {c:0{len(self.flops)}b}" for s, c in sorted(self.code.items()))
        return f"{self.name} has {len(self.bits)} bits in src/ and {len(self.flops)} flip-flops in another code: {codes}"

    def learn(self, ours, theirs, runs):
        """ours, theirs: what the bits and the flip-flops hold after a clock, in many runs side by side. The first run
        that ends in a state shows the code of that state."""
        while runs:
            s, c = (sum(1 << i for i, x in enumerate(after) if x & runs & -runs) for after in (ours, theirs))
            self.code.setdefault(s, c)
            same = runs
            for i, x in enumerate(ours):
                same &= x if s >> i & 1 else ~x
            runs &= ~same

    def gates(self, bits, unused):
        """AND gates that make the other code. bits: literals that hold the register of src/. unused: the first literal
        that is free. -> [gate], [a literal for each flip-flop], the first literal that is free then"""
        gates = []

        def both(a, b):
            gates.append((unused + 2 * len(gates), a, b))
            return gates[-1][0]
        in_state = {s: functools.reduce(both, [lit if s >> i & 1 else lit ^ 1 for i, lit in enumerate(bits)]) for s in self.code}
        # a flip-flop is 1 unless the register is in none of the states with a 1 there. The literal 1 is the constant 1
        ones = [[in_state[s] for s, c in self.code.items() if c >> k & 1] for k in range(len(self.flops))]
        outs = [functools.reduce(both, [lit ^ 1 for lit in states], 1) ^ 1 for states in ones]
        return gates, outs, unused + 2 * len(gates)


def recoded(rtl, net, rnd, lost, width=4096, rounds=64):
    """The registers of src/ that the netlist keeps in another code. lost: the flip-flops for which pair() found no
    register. At least one of them has the name of a bit that the register of src/ does not have. Each comes with the
    code of its reset state: what the flip-flops hold after a clock with rst_n low, whatever all registers held before."""
    def vectors(names):
        found = {}          # {name of a vector: {number of a bit: number of its register}}
        for k, every in enumerate(names):
            for m in filter(None, (re.fullmatch(r"(.+)\[(\d+)\]", n) for n in every)):
                found.setdefault(m[1], {})[int(m[2])] = k
        return found
    some, ones, out, taken = lambda: rnd.getrandbits(width), (1 << width) - 1, [], set()                 # noqa: E731
    number, ours, theirs = {n: r for r, names in enumerate(rtl.names) for n in names}, vectors(rtl.names), vectors(net.names)
    nameless = {k for k, names in enumerate(net.names) if number.keys().isdisjoint(names)}
    vector = []
    for name in sorted(ours.keys() & theirs.keys()):
        bits = [r for _, r in sorted(ours[name].items())]
        # not a flip-flop that has the name of another register too: that one only drives a wire with this name
        flops = {bit: k for bit, k in sorted(theirs[name].items()) if all(number.get(n, bits[0]) in bits for n in net.names[k])}
        new = {k for bit, k in flops.items() if bit not in ours[name] and k in lost}
        # synthesis leaves a register alone that has one bit or is the pins of the chip
        if new and len(bits) > 1 and not any(n.startswith(f"{name}[") for n in rtl.outs):
            vector.append((-len(new), sum(len(rtl.names[r]) for r in bits), name, bits, flops, new))
    # A flip-flop can also drive a bit of a wire that has registers as other bits. The register is the vector with the most
    # flip-flops that are new, and then the one with the fewest other names
    for *_, name, bits, flops, new in sorted(vector):
        if new - taken:
            out.append(Recoded(name, bits, [k for k in flops.values() if k not in taken], {}))
            taken |= set(out[-1].flops)
    out.sort(key=lambda c: c.name)

    # Copies of these flip-flops belong to the code too. To find them, all start as equal. Those that hold the same
    # before a clock and not after it part, until nothing parts any more
    kind = dict.fromkeys([k for c in out for k in c.flops] + sorted(nameless), 0)
    logic = net.behind(*(net.next[k] for k in kind))
    for _ in range(rounds if out else 0):
        held = {i: some() for i in set(kind.values())}
        get = net.run({lit: some() for lit in [*net.ins.values(), *net.regs]} | {net.regs[k]: held[i] for k, i in kind.items()}, logic)
        numbers = {}
        kind = {k: numbers.setdefault((i, get(net.next[k]) & ones), len(numbers)) for k, i in kind.items()}
    for c in out:
        c.flops += [k for k in sorted(nameless - taken) if kind[k] in {kind[f] for f in c.flops}]
        after = []
        for side, regs in ((rtl, c.bits), (net, c.flops)):
            get = side.run({lit: some() for lit in side.undefined + side.regs} | {lit: 0 if n == "rst_n" else some() for n, lit in side.ins.items()})
            after.append([get(side.next[k]) & ones for k in regs])
        if any(x not in (0, ones) for x in after[0] + after[1]):
            raise NotProven(f"{c.name} is in another code in the netlist, and has no reset value there or in src/")
        c.learn(*after, ones)
    return out


def contents(rtl, net, rnd, codes, pairs, width):
    """Random inputs and registers, many runs side by side, the same on both sides. A register in another code is in each
    run in any one of the states whose code is known. A flip-flop whose register is not known holds 0. -> the values for Graph.run() of
    src/ and of the netlist, [what each register of src/ holds]"""
    some, named = lambda: rnd.getrandbits(width), set(pairs)                            # noqa: E731
    ins, held = {n: some() for n in rtl.ins}, [some() if r in named else 0 for r in range(len(rtl.regs))]
    undefined, coded = {x: some() for x in rtl.undefined}, {}
    for c in codes:
        states = rnd.choices(sorted(c.code), k=width)
        for i, r in enumerate(c.bits):
            held[r] = int("".join(str(s >> i & 1) for s in states), 2)
        coded |= {net.regs[k]: int("".join(str(c.code[s] >> i & 1) for s in states), 2) for i, k in enumerate(c.flops)}
    return ({lit: ins[n] for n, lit in rtl.ins.items()} | undefined | dict(zip(rtl.regs, held)),
            {lit: ins[n] for n, lit in net.ins.items()} | {lit: 0 if r is None else held[r] for lit, r in zip(net.regs, pairs)} | coded,
            held)


def follow(rtl, net, rnd, codes, pairs, width=4096, rounds=64):
    """Find the codes of the other states: where src/ goes in a clock from a state whose code is known, the flip-flops of
    the netlist go too. All of them are a guess that the proof has to confirm."""
    logic = [side.behind(*(side.next[k] for k in regs)) for side, regs in
             ((rtl, [r for c in codes for r in c.bits]), (net, [k for c in codes for k in c.flops]))]
    for _ in range(rounds):
        if all(len(c.code) == 1 << len(c.bits) for c in codes):
            return
        ours, theirs, _ = contents(rtl, net, rnd, codes, pairs, width)
        a, b = rtl.run(ours, logic[0]), net.run(theirs, logic[1])
        for c in codes:
            c.learn([a(rtl.next[r]) for r in c.bits], [b(net.next[k]) for k in c.flops], (1 << width) - 1)
    raise NotProven("a register is in another code in the netlist, and src/ was not seen to enter all of its states. "
                    + ". ".join(map(str, codes)))


def with_codes(rtl, codes):
    """src/ with one more register for each flip-flop that is a part of another code. It is a function of the register of
    src/, in this clock and in the next, and has no value of its own. -> the graph, {flip-flop: its register}"""
    rtl, partner = copy.copy(rtl), {}
    rtl.regs, rtl.next, rtl.names, rtl.gates = ([*x] for x in (rtl.regs, rtl.next, rtl.names, rtl.gates))
    for c in codes:
        partner |= {k: len(rtl.regs) + i for i, k in enumerate(c.flops)}
        for now_or_next in (rtl.regs, rtl.next):
            gates, outs, rtl.unused = c.gates([now_or_next[r] for r in c.bits], rtl.unused)
            rtl.gates += gates
            now_or_next += outs
        rtl.names += [[f"{c.name} in the code of the netlist, bit {i}"] for i in range(len(c.flops))]
    return rtl, partner


def from_codes(net, codes):
    """The netlist with its flip-flops of another code driven by gates from the register of src/, in place of a value of
    their own. -> the graph, {literal of a new input: the register of src/ that it is}"""
    net, before, state = copy.copy(net), [], {}
    for c in codes:
        bits = [net.unused + 2 * i for i in range(len(c.bits))]
        state |= dict(zip(bits, c.bits))
        gates, outs, net.unused = c.gates(bits, net.unused + 2 * len(bits))
        before += gates + [(net.regs[k], lit, lit) for k, lit in zip(c.flops, outs)]
    net.gates = before + net.gates
    return net, state


# ---- the proof
def pair(rtl, net, rnd, codes, width=4096, rounds=64):
    """The register of src/ for each flip-flop of the netlist. Most have its name. A flip-flop without one is a copy
    that synthesis made, or the flip-flop of a register whose name the netlist does not keep: its register is the one
    that behaves the same on random contents. Many registers only hold their value in most clocks and so look alike,
    which is why this goes on with new contents until one register is left. All of this is a guess that the proof
    has to confirm. -> [register, or None for a flip-flop of another code], [the flip-flops without a name],
    [those among them that behave like no register, which have None too]"""
    number, coded = {n: k for k, names in enumerate(rtl.names) for n in names}, {k for c in codes for k in c.flops}
    pairs = [None if k in coded else next((number[n] for n in names if n in number), None) for k, names in enumerate(net.names)]
    copies = [k for k, r in enumerate(pairs) if r is None and k not in coded]
    others = sorted(set(range(len(rtl.regs))) - {r for c in codes for r in c.bits})
    named, alike = set(pairs), {k: others for k in copies}
    gates = {k: net.behind(net.next[k]) for k in copies}
    ones = (1 << width) - 1
    for _ in range(rounds if copies else 0):
        ours, theirs, held = contents(rtl, net, rnd, codes, pairs, width)
        get = rtl.run(ours)
        after = [get(lit) for lit in rtl.next]
        for k in copies:
            if len(alike[k]) > 1:
                # each of the runs side by side has one bit in the flip-flop: what follows a 0 there, and what a 1
                zero, one = (net.run({**theirs, net.regs[k]: v}, gates[k])(net.next[k]) for v in (0, ones))
                alike[k] = [r for r in alike[k] if ((zero & ~held[r]) | (one & held[r])) & ones == after[r] & ones]
        if all(len(a) < 2 for a in alike.values()):
            break
    for k in copies:
        # still more than one: rather a register that has no flip-flop yet
        pairs[k] = next((r for r in alike[k] if r not in named), alike[k][0] if alike[k] else None)
    return pairs, copies, [k for k in copies if pairs[k] is None]


def match(rtl, net, codes=None):
    """What is the same on the two sides. codes: in place of those that are found. -> codes, pairs, copies"""
    found = codes or []
    pairs, copies, lost = pair(rtl, net, random.Random(1), found)
    if lost and codes is None:              # only now: where every flip-flop has a register there is no other code
        found = recoded(rtl, net, random.Random(4), lost)
        if found:           # with the reset states alone most flip-flops find their register, and with these come the other states
            follow(rtl, net, random.Random(5), found, pair(rtl, net, random.Random(1), found)[0])
            pairs, copies, lost = pair(rtl, net, random.Random(1), found)
    if lost:
        raise NotProven(f"no register of src/ behaves like the flip-flop {' '.join(net.names[lost[0]])}")
    return found, pairs, copies


def compare(what, a, b, inputs, names, folder):
    """a, b: (graph, values, results) for Graph.write(), src/ and the netlist. names: of the results. ABC proves that the
    results are the same for all inputs. Before that, 256 random inputs find most differences at once."""
    rnd, ones, got = random.Random(3), (1 << 256) - 1, []
    bits = {0: 0} | {n: rnd.getrandbits(256) for n in inputs}
    for side, values, results in (a, b):
        get = side.run({lit: bits[v] for lit, v in values.items()})
        got.append([get(lit) & ones for lit in results])
    wrong = [n for n, x, y in zip(names, *got, strict=True) if x != y]
    if wrong:
        raise NotProven(f"{what}: {len(wrong)} of {len(names)} differ, such as {wrong[0]}")
    files = [folder / f"{what}-{side}.blif" for side in ("rtl", "netlist")]
    for file, (side, values, results) in zip(files, (a, b)):
        side.write(file, inputs, values, results)
    p = subprocess.run(["yosys-abc", "-c", f"cec {files[0]} {files[1]}"], capture_output=True, text=True)
    if "Networks are equivalent" not in p.stdout:
        raise NotProven(f"{what}: " + "  ".join(p.stdout.strip().splitlines()[-3:])[:300])


def prove(rtl, net, folder, say=print, codes=None):
    """The two graphs are the same machine, or NotProven. codes: in place of those that are found, for faults.py."""
    if set(rtl.ins) != set(net.ins) or set(rtl.outs) != set(net.outs):
        other = sorted(set(rtl.ins) ^ set(net.ins) | set(rtl.outs) ^ set(net.outs))
        raise NotProven(f"the two have other pins or other macros, such as {other[0]}")
    name = lambda r: min(rtl.names[r], key=len)                                         # noqa: E731
    # a pin of a macro is named instance.pin, and no pin of the chip has a dot in its name
    read, driven = [n for n in sorted(rtl.ins) if "." in n], [n for n in sorted(rtl.outs) if "." in n]
    if read or driven:
        macros = sorted({n.rsplit(".", 1)[0] for n in read + driven})
        say(f"{len(macros)} macros are black boxes on both sides ({', '.join(macros)}): the {len(driven)} signals at their "
            f"input pins are proven as outputs, their {len(read)} output signals are inputs")
    codes, pairs, copies = match(rtl, net, codes)
    # registers without a flip-flop: always 0, which is proven too
    zero = sorted(set(range(len(rtl.regs))) - set(pairs) - {r for c in codes for r in c.bits})
    say(f"{len(net.regs)} flip-flops, all on the clock input: {len(net.regs) - len(copies) - pairs.count(None)} have the name of a register "
        f"of src/, {len(copies)} have none and behave like one ({', '.join(name(pairs[k]) for k in copies) or 'none'})")
    for c in codes:
        say(str(c))
    say(f"{len(zero)} registers of src/ have no flip-flop, because they are always 0: {', '.join(map(name, zero)) or 'none'}")
    say(f"logic: {len(rtl.gates)} AND gates in src/, {len(net.gates)} in the netlist")
    real = len(rtl.regs)                    # the registers from this number on are functions of the others
    rtl, partner = with_codes(rtl, codes)
    pairs = [partner.get(k, r) for k, r in enumerate(pairs)]
    regs, flops = [f"r{r}" for r in range(real)], [f"f{k}" for k in range(len(net.regs))]
    any_value = {lit: f"x{k}" for k, lit in enumerate(rtl.undefined)}
    apart = {n: f"{n}_of_the_netlist" for n in read}            # in the reset clock a macro of the netlist may put out something else
    inputs = [*rtl.ins, *regs, *flops, *any_value.values(), *apart.values()]

    # step: a pair holds one value, and a flip-flop in another code what its code gives for the register of src/.
    # The results: all outputs, and what each flip-flop takes at the clock edge
    t, outs = time.time(), sorted(rtl.outs)
    coded, state = from_codes(net, codes)
    compare("step", (rtl, {lit: n for n, lit in rtl.ins.items()} | any_value
                     | {lit: 0 if r in zero else regs[r] for r, lit in enumerate(rtl.regs[:real])},
                     [rtl.outs[n] for n in outs] + [rtl.next[r] for r in pairs + zero]),
            (coded, {lit: n for n, lit in net.ins.items()} | {lit: regs[r] for lit, r in state.items()}
                    | {lit: regs[r] for lit, r in zip(net.regs, pairs) if r < real},
             [net.outs[n] for n in outs] + net.next + [0] * len(zero)), inputs, outs + [name(r) for r in pairs + zero], folder)
    say(f"proven  step   {len(outs)} outputs and {len(pairs)} flip-flops are the same after any clock edge ({time.time() - t:.0f} s)")

    # reset: the two sides hold anything, so a result that is the same on both is a fixed value
    t, rnd, ones = time.time(), random.Random(2), (1 << 256) - 1
    there = {lit: 0 if n == "rst_n" else n for n, lit in rtl.ins.items()} | any_value | dict(zip(rtl.regs[:real], regs))
    get = rtl.run({lit: 0 if n == 0 else rnd.getrandbits(256) for lit, n in there.items()})
    fixed = [r in zero or get(rtl.next[r]) & ones in (0, ones) for r in range(len(rtl.regs))]       # a guess, to be proven
    chosen, free = [k for k, r in enumerate(pairs) if fixed[r]], [r for r in pairs if not fixed[r]]
    if len(free) != len(set(free)):
        raise NotProven("reset: two flip-flops of one register have no reset value")
    if any(r >= real for r in free):            # they could wake up with something that is no code of any state
        raise NotProven(f"reset: {name(next(r for r in free if r >= real))} has no reset value")
    compare("reset", (rtl, there, [rtl.next[r] for r in [pairs[k] for k in chosen] + zero]),
            (net, {lit: 0 if n == "rst_n" else apart.get(n, n) for n, lit in net.ins.items()} | dict(zip(net.regs, flops)),
             [net.next[k] for k in chosen] + [0] * len(zero)), inputs, [name(r) for r in [pairs[k] for k in chosen] + zero], folder)
    kinds = sorted({re.sub(r"\d+", "*", name(r)) for r in free})
    say(f"proven  reset  {len(chosen)} flip-flops get their reset value, whatever they held; {len(free)} have none: "
        f"{', '.join(kinds)} ({time.time() - t:.0f} s)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", type=int, help="number of a finished run of gds.yaml; gh fetches its files")
    source.add_argument("--submission", type=Path, help="folder with the unpacked artifact tt_submission of such a run")
    ap.add_argument("--src", type=Path, default=REPO / "src", help="folder with the RTL (default: src/ of this repository)")
    ap.add_argument("--keep", type=Path, help="folder for the files in between (default: a temporary one)")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="netlist-proof-") as tmp:
        folder = (a.keep or Path(tmp)).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        netlist = next((fetch(a.run, folder) if a.run else a.submission).rglob(f"tt_submission/{TOP}.v"))
        chip, pdk = (json.loads((netlist.parent / f"{n}.json").read_text()) for n in ("commit_id", "pdk"))
        print(f"netlist of commit {chip['commit'][:7]}, {chip['workflow_url']}", flush=True)
        try:
            with ThreadPoolExecutor() as pool:
                both = pool.submit(rtl_graph, a.src, folder), pool.submit(netlist_graph, netlist, pdk["PDK_VERSION"], folder, a.src)
            prove(*(side.result() for side in both), folder)
        except NotProven as reason:
            sys.exit(f"NOT proven. {reason}")
    print("the netlist is src/ in gates")


if __name__ == "__main__":
    main()

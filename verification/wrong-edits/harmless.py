#!/usr/bin/env python3
"""Proof that a host cannot see a wrong edit. Written by Claude (docs/ai-use.md).

    python verification/wrong-edits/harmless.py P0028 H0098                 # these edits, about 25 s each
    python verification/wrong-edits/harmless.py --result "proven harmless"  # those that results.csv says are proven

For edits that no test catches and that run_edits.py --equal cannot settle,
because the edited chip is not the same circuit as src/. Most of them change
a reset value or drop it. The proof takes src/ and the edited chip, on the
same pins, and has two parts:

  start  Whatever the two held before, after a reset of any length and 8 more
         clocks they hold the same, and from the first clock edge with rst_n
         low all their pins are the same. The host keeps CS high and SCK low
         all that time, as docs/isa-v1.md asks.
  step   If they hold the same, all pins are the same, and they hold the same
         after any clock with rst_n high, whatever the host does.

So the two differ at no pin from the first reset on, for ever. "The same"
leaves out what a frame sets before it uses it: bits of the shift register
that it has not filled yet, and until its 8th bit the engine number, the four
accept flags and the low bits of the reply, and the engine of a read-back
while no word is on its way. The proof carries four more facts along: the bit
counter of a frame stops at 24, the reply is loaded (`latch`) only when 8 bits
have come, a command is given only when 24 have, and a word that is on its way
from a memory comes from the engine that the frame named.

The program memories, engine 0's copy and the bytes in the FIFOs have no
reset. Both chips are taken to wake up with the same in them, and no later
reset makes them differ: its first clock edge leaves the same in both (step),
and the others write nothing (start).

The memory macros are not in src/, so both chips are cut open there: what a
macro puts out is an input, and its pins are outputs that have to be the same
like those of the chip. seen() says when a macro looks at a pin. Two macros
with the same words that get the same pins put out the same words.

An edited chip that can read or write past the end of an array is not proven:
Yosys's circuit does not show it, see outside() in run_edits.py. Needs yosys,
which brings the solver ABC.
"""
import argparse
import csv
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from functools import cache
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "netlist"))
import prove as netlist             # noqa: E402  from Verilog to AND gates
from run_edits import EDITS, READ, REPO, SRC, outside          # noqa: E402

FRAME = re.compile(r"host\.(cnt|sck_d|latch|cmd_valid|sh_in|sh_out|eng|accept_push|accept_pop|accept_put|accept_get)\b")     # for unused()
# opt_dff opens a latch that never shuts. -mem2reg has made the registers already, so there is no memory to map.
SCRIPT = netlist.RTL.replace("read_verilog", READ).replace("memory_map", "opt_expr -fine\nopt_dff t:$dlatch")
MEMORY = re.compile(r"\.(ff_mem|m\d+)\[")               # the registers without a reset: engine 0's program copy and FIFO bytes
REST = {"rst_n": 1, "ui_in[5]": 1, "ui_in[6]": 0}       # CS and SCK are inputs 5 and 6


class Logic:
    """AND gates over unknown bits. A signal is an even number, or that plus 1 if inverted; 0 and 1 are constants.
    The same two signals always give the same gate, so equal numbers are equal functions."""

    def __init__(self):
        self.gates, self.last = {}, 0

    def unknown(self):
        self.last += 2
        return self.last

    def both(self, a, b):
        a, b = min(a, b), max(a, b)
        if a == 0 or a == b ^ 1:
            return 0
        if a == 1 or a == b:
            return b
        if (a, b) not in self.gates:
            self.gates[a, b] = self.unknown()
        return self.gates[a, b]

    def either(self, *signals):
        out = 1
        for s in signals:
            out = self.both(out, s ^ 1)
        return out ^ 1

    def choose(self, s, a, b):
        return self.either(self.both(s, a), self.both(s ^ 1, b))

    def equal(self, signals, number):
        return self.either(*(s ^ number >> k & 1 for k, s in enumerate(signals))) ^ 1

    def chip(self, g, pins, held):
        """One clock of a chip. pins: {name: signal}, a dict that makes up what it lacks. held: what its registers hold,
        [signal]. -> the output pins {name: signal}, and what the registers hold after the clock"""
        v = {0: 0} | {lit: pins[n] for n, lit in g.ins.items()} | dict(zip(g.regs, held))
        v |= {lit: pins[id(g), lit] for lit in g.undefined}                             # whatever synthesis makes of it
        get = lambda lit: v[lit & ~1] ^ (lit & 1)                                       # noqa: E731
        for out, a, b in g.gates:
            v[out] = self.both(get(a), get(b))
        return {n: get(lit) for n, lit in g.outs.items()}, [get(lit) for lit in g.next]

    def differ(self, claims, folder):
        """claims: [(name, signal, signal)]. -> the names of those that are not the same function."""
        claims = list({c[1:]: c for c in claims if c[1] != c[2]}.values())
        inputs = {out: ab for ab, out in self.gates.items()}
        need, todo = set(), [s & ~1 for _, a, b in claims for s in (a, b)]
        while todo:
            s = todo.pop()
            if s and s not in need:
                need.add(s)
                todo += [x & ~1 for x in inputs.get(s, ())]
        order, rnd, ones, v = sorted(need), random.Random(1), (1 << 256) - 1, {0: 0}    # first 256 random cases
        get = lambda s: v[s & ~1] ^ (ones if s & 1 else 0)                              # noqa: E731
        for s in order:
            v[s] = get(inputs[s][0]) & get(inputs[s][1]) if s in inputs else rnd.getrandbits(256)
        wrong = [n for n, a, b in claims if get(a) != get(b)]
        if wrong or not claims:
            return wrong
        for side in (1, 2):                                                             # then ABC, for all cases
            with open(folder / f"{side}.blif", "w") as f:
                print(".model m\n.inputs", *(f"n{s}" for s in order if s not in inputs), file=f)
                print(".outputs", *(f"o{k}" for k in range(len(claims))), "\n.names n0", file=f)
                for s in order:
                    if s in inputs:
                        a, b = inputs[s]
                        print(f".names n{a & ~1} n{b & ~1} n{s}\n{1 - a % 2}{1 - b % 2} 1", file=f)
                for k, c in enumerate(claims):
                    print(f".names n{c[side] & ~1} o{k}\n{1 - c[side] % 2} 1", file=f)
                print(".end", file=f)
        p = subprocess.run(["yosys-abc", "-c", f"cec {folder}/1.blif {folder}/2.blif"], capture_output=True, text=True)
        return [] if "Networks are equivalent" in p.stdout else ["ABC: " + " ".join(p.stdout.split())[-100:]]


def counts(h, at):
    """[the signal that says: n bits of this frame have come] for n from 0 to 31. at: {name of a register: signal}"""
    return [h.equal([at[f"host.cnt[{k}]"] for k in range(5)], n) for n in range(32)]


def broken(h, at):
    """[(name, a signal that is 0 in every state that comes after a reset)]"""
    n = counts(h, at)
    other = h.either(*(h.choose(at[f"peek_engine[{k}]"], at[f"host.eng[{k}]"] ^ 1, at[f"host.eng[{k}]"]) for k in range(2)))
    return [("a 25th bit in a frame", h.either(*n[25:])), ("a reply loaded before or after 8 bits", h.both(at["host.latch"], n[8] ^ 1)),
            ("a command before or after 24 bits", h.both(at["host.cmd_valid"], n[24] ^ 1)),
            ("a word read back from another engine than the frame's", h.both(at["peek_pending"], other))]


def unused(h, name, at):
    """The signal that says: this frame sets this register before it uses it."""
    reg, bit = re.fullmatch(r"(.*?)(?:\[(\d+)\])?", name).groups()
    if reg == "peek_engine":
        return at["peek_pending"] ^ 1
    if reg not in ("host.sh_in", "host.sh_out", "host.eng", "host.accept_push", "host.accept_pop", "host.accept_put",
                   "host.accept_get"):
        return 0
    bit, command, latch = int(bit or 0), at["host.cmd_valid"], at["host.latch"]
    count = counts(h, at)
    early = h.either(*count[:8])                                    # before the 8th bit
    if reg == "host.sh_in":                                         # bit k is filled once more than k bits have come
        return h.either(command, *count[bit + 1:]) ^ 1
    if reg == "host.eng":
        return h.both(early, h.either(latch, command, at["peek_pending"]) ^ 1)
    if reg == "host.sh_out":        # the lowest bit of the reload moves up at each SCK fall, and the status overwrites it
        moved = h.either(count[bit], h.choose(at["host.sck_d"], count[bit + 1], count[bit - 1] if bit else 0))
        return h.both(h.either(early, latch), moved) if bit < 9 else 0
    return h.both(h.either(early, latch), command ^ 1)


def graph(src, folder):
    return netlist.graph("rtl", SCRIPT, sorted(src.glob("*.v")), folder, netlist.black_boxes(src)[1])


def seen(h, out):
    """The output pins, with the pins of each memory macro as the macro takes them: IHP's model (test/sram_model) looks
    at its self-test pins only while A_BIST_EN is 1, at the address only in a read or a write, and at the data and the
    mask only in a write."""
    def taken(name, signal):
        macro, dot, pin = name.rpartition(".")
        if not dot:
            return signal
        pins, pin = (lambda p: out[f"{macro}.{p}"]), pin.split("[")[0]
        if pin.startswith("A_BIST_") and pin != "A_BIST_EN":
            return h.both(signal, pins("A_BIST_EN"))
        if pin in ("A_DIN", "A_BM"):
            signal = h.both(signal, pins("A_WEN"))
        if pin in ("A_DIN", "A_BM", "A_ADDR"):
            signal = h.both(signal, h.both(pins("A_MEN"), h.either(pins("A_WEN"), pins("A_REN"))))
        return signal if pin == "A_BIST_EN" else h.both(signal, pins("A_BIST_EN") ^ 1)
    return {n: taken(n, s) for n, s in out.items()}


def prove(gold, edited, folder):
    """-> what differs, an empty list if a host cannot see the edit"""
    number = {n: k for k, names in enumerate(edited.names) for n in names}
    partner = [next((number[n] for n in names if n in number), None) for names in gold.names]
    names = [next((n for n in ns if FRAME.match(n)), min(ns, key=len)) for ns in gold.names]
    if any(MEMORY.search(n) for n, p in zip(names, partner) if p is None):
        return ["the edited chip lacks a bit of the memory"]
    memory = [(k, partner[k], n) for k, n in enumerate(names) if MEMORY.search(n)]
    more = sorted(set(range(len(edited.regs))) - set(partner))          # registers that only the edited chip has
    # A register that only src/ has, because the edited chip never looks at it, holds what it likes: nothing is claimed of it.
    both = lambda a: [x for x in zip(names, a, partner) if x[2] is not None]            # noqa: E731

    # start
    h = Logic()
    a, b = [h.unknown() for _ in gold.regs], [h.unknown() for _ in edited.regs]
    # What a macro puts out was read at the clock edge before. Up to clock 1 that edge can lie before the reset or be
    # its first, when the two still had their own address, so each has words of its own there.
    own = lambda: {n: h.unknown() for n in edited.ins if "." in n}                      # noqa: E731
    pins = defaultdict(h.unknown, REST | {"rst_n": 0})
    a, b = h.chip(gold, pins, a)[1], h.chip(edited, pins | own(), b)[1]
    for k, p, _ in memory:                  # what one holds there, the other can
        a[k] = b[p] = h.unknown()
    fresh = {k: b[k] for k in more if b[k] in (0, 1)}       # their reset values

    def same(a, b):
        """The claims that the two hold the same, and those of broken()."""
        at, claims = dict(zip(names, a)), [("a new register", b[k], value) for k, value in fresh.items()]
        claims += [(n, s, 0) for n, s in broken(h, at)]
        for n, s, p in both(a):
            used = unused(h, n, at) ^ 1
            claims.append((n, h.both(s, used), h.both(b[p], used)))
        return claims

    claims = []
    for clock in range(9):                  # clock 0 stands for any clock of the reset after its first edge: its pins count
        pins = defaultdict(h.unknown, REST | {"rst_n": min(clock, 1)})
        (out, a2), (out2, b2) = h.chip(gold, pins, a), h.chip(edited, defaultdict(h.unknown, pins | own()) if clock < 2 else pins, b)
        out, out2 = seen(h, out), seen(h, out2)
        claims += [(f"{n} in clock {clock}", out[n], out2[n]) for n in out]
        if clock:
            a, b = a2, b2
        else:
            claims += [(n, *was_is) for k, p, n in memory for was_is in ((a[k], a2[k]), (b[p], b2[p]))]
    if wrong := h.differ(claims + same(a, b), folder):
        return [n + " after a reset" for n in wrong]

    # step
    h = Logic()
    a, b = [h.unknown() for _ in gold.regs], [h.unknown() for _ in edited.regs]
    at = dict(zip(names, a))
    for n, s, p in both(a):
        b[p] = h.choose(unused(h, n, at), b[p], s)
    for k, value in fresh.items():
        b[k] = value
    given, claims, pins = h.either(*(s for _, s in broken(h, at))) ^ 1, [], defaultdict(h.unknown)
    for rst_n in (0, 1):                    # 0: the first edge of a later reset
        pins["rst_n"] = rst_n
        (out, a2), (out2, b2) = h.chip(gold, pins, a), h.chip(edited, pins, b)
        out, out2 = seen(h, out), seen(h, out2)
        claims += [(n, out[n], out2[n]) for n in out]
        claims += same(a2, b2) if rst_n else [(f"{n} at the start of a reset", a2[k], b2[p]) for k, p, n in memory]
    return h.differ([(n, h.both(given, x), h.both(given, y)) for n, x, y in claims], folder)


@cache
def original():
    """src/ as it is, once for each process"""
    with tempfile.TemporaryDirectory(prefix="harmless-") as tmp:
        return graph(REPO / "src", Path(tmp))


def check(i):
    """-> (id, what differs) for one edit"""
    e = EDITS[i]
    with tempfile.TemporaryDirectory(prefix="harmless-") as tmp:
        folder, src = Path(tmp), Path(tmp) / "src"
        src.mkdir()
        for f in SRC:
            shutil.copyfile(REPO / "src" / f, src / f)
        text = (src / e["file"]).read_text()
        (src / e["file"]).write_text(text[:e["start"]] + e["new"] + text[e["end"]:])
        try:
            wrong = outside([src / f for f in SRC])
            return i, [wrong] if wrong else prove(original(), graph(src, folder), folder)
        except netlist.NotProven as reason:
            return i, [" ".join(str(reason).split())[:160]]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="ids from edits.json")
    ap.add_argument("--result", help="the edits whose result in results.csv starts with this text")
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    ids = list(a.ids)
    if a.result:
        with open(HERE / "results.csv", newline="") as f:
            ids += [r["id"] for r in csv.DictReader(f) if r["result"].startswith(a.result)]
    if not ids or set(ids) - set(EDITS):
        sys.exit(f"unknown ids: {sorted(set(ids) - set(EDITS))}" if ids else "no edit named: give ids or --result")
    proven = 0
    with Pool(a.jobs) as pool:
        for i, wrong in pool.imap(check, ids):
            proven += not wrong
            said = f"not proven: {len(wrong)} differ, such as {wrong[0]}" if wrong else "proven: a host cannot see it"
            print(f"{i:6s} src/{EDITS[i]['file']}:{EDITS[i]['line']:<4d} {said}", flush=True)
    print(f"{proven} of {len(ids)} proven")
    return 0


if __name__ == "__main__":
    sys.exit(main())
